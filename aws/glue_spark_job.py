"""
AWS Glue (Spark) job: RAW (S3 text/VCF/JSON) -> CONFORMED (S3 Parquet, partitioned).

Same logic as pipeline/parse_*.py, written in Spark so it scales from 70 files to
70 million. Upload pipeline/parse_ae.py + parse_vcf.py as a zip and pass it via
--extra-py-files so the regex/coding logic is shared, not copy-pasted.

Job parameters:
    --BUCKET          your lab bucket, e.g. clinlab-demo-20261017
    --RUN_DATE        partition value, e.g. 2026-10-17
    --extra-py-files  s3://<bucket>/code/pipeline.zip

NOTE: written for Glue 4.0/5.0 (Spark 3.x, Python 3). Not executed in the
workspace this pack was built in (no Spark there) - run it on Glue on Day 1.
"""
import sys

from awsglue.context import GlueContext
from awsglue.job import Job
from awsglue.utils import getResolvedOptions
from pyspark.context import SparkContext
from pyspark.sql import functions as F, types as T

from pipeline.parse_ae import extract, REQUIRED   # shared with local run
from pipeline.parse_vcf import parse_vcf

args = getResolvedOptions(sys.argv, ["JOB_NAME", "BUCKET", "RUN_DATE"])
sc = SparkContext()
glue = GlueContext(sc)
spark = glue.spark_session
job = Job(glue)
job.init(args["JOB_NAME"], args)

B, RUN = args["BUCKET"], args["RUN_DATE"]
RAW, CONF, QUAR = f"s3://{B}/raw", f"s3://{B}/conformed", f"s3://{B}/quarantine"

# ---------------- Adverse-event narratives (unstructured text) ----------------
# wholeTextFiles -> one record per FILE (path, content). Right choice for many small docs.
ae_rdd = sc.wholeTextFiles(f"{RAW}/adverse_events/*.txt")

AE_FIELDS = ["study_id", "site_id", "subject_id", "report_date", "onset_date", "severity",
             "causality", "outcome", "serious", "ae_verbatim", "ae_pt", "ae_soc",
             "pii_detected", "narrative_redacted", "source_file", "reject_reason"]
ae_schema = T.StructType([T.StructField(c, T.StringType(), True) for c in AE_FIELDS])


def to_row(path_text):
    path, text = path_text
    name = path.rsplit("/", 1)[-1]
    if not text.strip():
        return {**{c: None for c in AE_FIELDS}, "source_file": name, "reject_reason": "EMPTY_FILE"}
    rec = extract(text, name)
    missing = [c for c in REQUIRED if not rec.get(c)]
    rec["reject_reason"] = ("MISSING_" + "|".join(missing).upper()) if missing else None
    return {c: rec.get(c) for c in AE_FIELDS}


ae_all = spark.createDataFrame(ae_rdd.map(to_row), schema=ae_schema) \
    .withColumn("ingest_date", F.lit(RUN))
ae_all.cache()

(ae_all.filter("reject_reason IS NULL").drop("reject_reason")
    .withColumn("ae_id", F.concat(F.lit("AE"), F.monotonically_increasing_id()))
    .write.mode("overwrite").partitionBy("ingest_date").parquet(f"{CONF}/ae/"))
(ae_all.filter("reject_reason IS NOT NULL").select("source_file", "reject_reason", "ingest_date")
    .write.mode("overwrite").partitionBy("ingest_date").parquet(f"{QUAR}/ae_rejects/"))

# ---------------- Genomic variants (VCF) ----------------
vcf_rdd = sc.wholeTextFiles(f"{RAW}/genomics/*.vcf")
var_schema = T.StructType([
    T.StructField("subject_id", T.StringType()), T.StructField("sample_id", T.StringType()),
    T.StructField("chrom", T.StringType()), T.StructField("pos", T.LongType()),
    T.StructField("ref", T.StringType()), T.StructField("alt", T.StringType()),
    T.StructField("qual", T.DoubleType()), T.StructField("filter", T.StringType()),
    T.StructField("gene", T.StringType()), T.StructField("genotype", T.StringType()),
    T.StructField("valid_bases", T.BooleanType()), T.StructField("source_file", T.StringType()),
    T.StructField("reject_reason", T.StringType())])


def vcf_rows(path_text):
    path, text = path_text
    name = path.rsplit("/", 1)[-1]
    subject = name.replace("WGS_", "").replace(".vcf", "")
    recs, err = parse_vcf(text, name)
    if err or (recs and recs[0]["sample_id"] != subject):
        return [(subject, None, None, None, None, None, None, None, None, None, None, name,
                 err or "SAMPLE_ID_MISMATCH")]
    return [(subject, r["sample_id"], r["chrom"], r["pos"], r["ref"], r["alt"], r["qual"],
             r["filter"], r["gene"], r["genotype"], r["valid_bases"], name, None) for r in recs]


var_all = spark.createDataFrame(vcf_rdd.flatMap(vcf_rows), schema=var_schema) \
    .withColumn("ingest_date", F.lit(RUN))
(var_all.filter("reject_reason IS NULL").drop("reject_reason")
    .write.mode("overwrite").partitionBy("ingest_date", "chrom").parquet(f"{CONF}/variants/"))
(var_all.filter("reject_reason IS NOT NULL").select("source_file", "reject_reason", "ingest_date")
    .write.mode("overwrite").partitionBy("ingest_date").parquet(f"{QUAR}/variant_rejects/"))

# ---------------- Lab JSON (semi-structured): explode nested arrays ----------------
labs = (spark.read.option("multiline", "true").json(f"{RAW}/lab_results/*.json")
        .withColumn("source_file", F.element_at(F.split(F.input_file_name(), "/"), -1))
        .select("study_id", "subject_id", "source_file", F.explode("visits").alias("v"))
        .select("study_id", "subject_id", "source_file", "v.visit", "v.visit_date",
                F.explode("v.tests").alias("t"))
        .select("*", "t.code", "t.value", "t.unit", "t.ref_low", "t.ref_high").drop("t")
        .withColumn("censored", F.when(F.col("value").cast("string").rlike("^[<>]"), "Y").otherwise("N"))
        .withColumn("value_num", F.regexp_replace(F.col("value").cast("string"), "[<>]", "").cast("double"))
        .withColumn("value_std", F.when(F.col("unit") == "ukat/L", F.col("value_num") * 60)
                    .otherwise(F.col("value_num")))
        .withColumn("unit_std", F.when(F.col("unit") == "ukat/L", F.lit("U/L")).otherwise(F.col("unit")))
        .withColumn("x_uln", F.round(F.col("value_std") / F.col("ref_high"), 2))
        .withColumnRenamed("code", "lab_code")
        .withColumn("ingest_date", F.lit(RUN)))
labs.write.mode("overwrite").partitionBy("ingest_date").parquet(f"{CONF}/labs/")

job.commit()

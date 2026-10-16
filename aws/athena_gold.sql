-- Gold layer in Athena. Run in the Athena query editor (workgroup: primary, database: clinlab).
-- Prereq: Glue crawler 'clinlab-conformed-crawler' has created tables ae, labs, variants, dm.

-- 0. Demographics master (structured CSV) as an external table
CREATE EXTERNAL TABLE IF NOT EXISTS clinlab.dm (
  study_id string, subject_id string, site_id string, arm string, age int, sex string,
  country string, first_dose_date string, consent_genomics string)
ROW FORMAT DELIMITED FIELDS TERMINATED BY ','
LOCATION 's3://<BUCKET>/raw/dm/'
TBLPROPERTIES ('skip.header.line.count'='1');

-- 1. Safety table: subjects with >=1 AE by arm and System Organ Class
CREATE TABLE clinlab.gold_ae_summary_by_arm
WITH (format = 'PARQUET', external_location = 's3://<BUCKET>/gold/ae_summary_by_arm/') AS
WITH n_arm AS (SELECT arm, COUNT(DISTINCT subject_id) AS n_arm FROM clinlab.dm GROUP BY arm)
SELECT d.arm, a.ae_soc,
       COUNT(DISTINCT a.subject_id)                                   AS n_subjects,
       COUNT(*)                                                       AS n_events,
       n.n_arm,
       ROUND(100.0 * COUNT(DISTINCT a.subject_id) / n.n_arm, 1)       AS pct_subjects
FROM clinlab.ae a
JOIN clinlab.dm d ON a.subject_id = d.subject_id
JOIN n_arm n    ON d.arm = n.arm
GROUP BY d.arm, a.ae_soc, n.n_arm;

-- 2. One row per subject: AE burden + liver signal (ALT > 3x upper limit of normal)
CREATE TABLE clinlab.gold_subject_safety_profile
WITH (format = 'PARQUET', external_location = 's3://<BUCKET>/gold/subject_safety_profile/') AS
WITH ae_agg AS (
  SELECT subject_id, COUNT(*) AS n_ae,
         MAX(CASE severity WHEN 'mild' THEN 1 WHEN 'moderate' THEN 2 WHEN 'severe' THEN 3 END) AS max_sev,
         MAX(CASE WHEN serious = 'Y' THEN 1 ELSE 0 END) AS any_serious
  FROM clinlab.ae GROUP BY subject_id),
alt AS (SELECT subject_id, MAX(x_uln) AS alt_max_x_uln FROM clinlab.labs WHERE lab_code = 'ALT' GROUP BY subject_id)
SELECT d.subject_id, d.arm, d.age, d.sex, d.country,
       COALESCE(e.n_ae, 0) AS n_ae,
       CASE e.max_sev WHEN 1 THEN 'mild' WHEN 2 THEN 'moderate' WHEN 3 THEN 'severe' END AS max_severity,
       IF(COALESCE(e.any_serious, 0) = 1, 'Y', 'N') AS any_serious,
       l.alt_max_x_uln,
       IF(l.alt_max_x_uln > 3, 'Y', 'N') AS liver_signal
FROM clinlab.dm d
LEFT JOIN ae_agg e ON d.subject_id = e.subject_id
LEFT JOIN alt l    ON d.subject_id = l.subject_id;

-- 3. Genomics x safety, CONSENTED subjects only (governance rule enforced in SQL)
CREATE TABLE clinlab.gold_variant_ae_cohort
WITH (format = 'PARQUET', external_location = 's3://<BUCKET>/gold/variant_ae_cohort/') AS
WITH carriers AS (
  SELECT DISTINCT v.subject_id, v.gene, d.arm
  FROM clinlab.variants v JOIN clinlab.dm d ON v.subject_id = d.subject_id
  WHERE v."filter" = 'PASS' AND d.consent_genomics = 'Y')
SELECT c.gene, c.arm,
       COUNT(DISTINCT c.subject_id) AS n_carriers,
       COUNT(DISTINCT CASE WHEN a.subject_id IS NOT NULL THEN c.subject_id END) AS n_carriers_with_ae
FROM carriers c LEFT JOIN (SELECT DISTINCT subject_id FROM clinlab.ae) a ON c.subject_id = a.subject_id
GROUP BY c.gene, c.arm;

-- 4. Spot-check queries to practise (classic data-testing checks)
-- a) Orphan AEs (subject not in DM)
SELECT a.* FROM clinlab.ae a LEFT JOIN clinlab.dm d ON a.subject_id = d.subject_id WHERE d.subject_id IS NULL;
-- b) Impossible chronology
SELECT ae_id, subject_id, onset_date, report_date FROM clinlab.ae WHERE onset_date > report_date;
-- c) Reconciliation: gold events vs conformed rows
SELECT (SELECT SUM(n_events) FROM clinlab.gold_ae_summary_by_arm) AS gold_events,
       (SELECT COUNT(*) FROM clinlab.ae a JOIN clinlab.dm d ON a.subject_id = d.subject_id) AS conformed_events;
-- d) Duplicate detection with a window function
SELECT * FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY subject_id, ae_pt, onset_date ORDER BY report_date) rn
               FROM clinlab.ae) WHERE rn > 1;

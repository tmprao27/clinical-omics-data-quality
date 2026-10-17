#!/usr/bin/env bash
# Builds the lab on AWS with the CLI. Run from the repo root in AWS CloudShell or a
# terminal with `aws configure` done. Region eu-north-1 (Stockholm).
# Usage: BUCKET=clinlab-demo-20261017 bash aws/setup.sh
set -euo pipefail
: "${BUCKET:?set BUCKET, e.g. BUCKET=clinlab-demo-$(date +%Y%m%d)}"
REGION="${REGION:-eu-north-1}"
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
ROLE=ClinLabGlueRole
RUN_DATE=$(date +%F)

echo "1/7 Bucket + medallion prefixes"
aws s3api create-bucket --bucket "$BUCKET" --region "$REGION" \
  --create-bucket-configuration LocationConstraint="$REGION" 2>/dev/null || true
aws s3api put-public-access-block --bucket "$BUCKET" --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-encryption --bucket "$BUCKET" --server-side-encryption-configuration \
  '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}'

echo "2/7 Upload raw data + shared code"
aws s3 sync data/raw "s3://$BUCKET/raw/"
mkdir -p build
# Python's zipfile instead of the zip command, so this also works in Git Bash on Windows
"${PY:-python}" -c "import zipfile,pathlib; z=zipfile.ZipFile('build/pipeline.zip','w'); [z.write(p) for p in pathlib.Path('pipeline').glob('*.py')]; z.close()"
aws s3 cp build/pipeline.zip "s3://$BUCKET/code/pipeline.zip"
aws s3 cp aws/glue_spark_job.py "s3://$BUCKET/code/glue_spark_job.py"

echo "3/7 IAM role for Glue (least privilege on this bucket only)"
aws iam create-role --role-name $ROLE --assume-role-policy-document \
  '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"glue.amazonaws.com"},"Action":"sts:AssumeRole"}]}' \
  >/dev/null 2>&1 || true
aws iam attach-role-policy --role-name $ROLE \
  --policy-arn arn:aws:iam::aws:policy/service-role/AWSGlueServiceRole
sed "s/<BUCKET>/$BUCKET/g" aws/iam_bucket_policy.json > build/clinlab_policy.json
aws iam put-role-policy --role-name $ROLE --policy-name ClinLabBucketAccess \
  --policy-document file://build/clinlab_policy.json
sleep 10  # IAM propagation

echo "4/7 Glue database"
aws glue create-database --database-input '{"Name":"clinlab"}' 2>/dev/null || true

echo "5/7 Glue Spark job (2 workers G.1X, 10 min timeout = pennies per run)"
aws glue create-job --name clinlab-raw-to-conformed \
  --role "arn:aws:iam::$ACCOUNT:role/$ROLE" \
  --glue-version "4.0" --worker-type G.1X --number-of-workers 2 --timeout 10 \
  --command "{\"Name\":\"glueetl\",\"ScriptLocation\":\"s3://$BUCKET/code/glue_spark_job.py\",\"PythonVersion\":\"3\"}" \
  --default-arguments "{\"--BUCKET\":\"$BUCKET\",\"--RUN_DATE\":\"$RUN_DATE\",\"--extra-py-files\":\"s3://$BUCKET/code/pipeline.zip\",\"--enable-metrics\":\"true\"}" \
  >/dev/null 2>&1 || echo "   job exists, skipping"

echo "6/7 Crawler over conformed/ (builds Athena tables from Parquet)"
aws glue create-crawler --name clinlab-conformed-crawler --role "arn:aws:iam::$ACCOUNT:role/$ROLE" \
  --database-name clinlab \
  --targets "{\"S3Targets\":[{\"Path\":\"s3://$BUCKET/conformed/ae/\"},{\"Path\":\"s3://$BUCKET/conformed/labs/\"},{\"Path\":\"s3://$BUCKET/conformed/variants/\"}]}" \
  >/dev/null 2>&1 || echo "   crawler exists, skipping"

echo "7/7 Athena results location"
aws athena update-work-group --work-group primary --configuration-updates \
  "{\"ResultConfigurationUpdates\":{\"OutputLocation\":\"s3://$BUCKET/athena-results/\"}}"

cat <<EOF

Done. Next:
  aws glue start-job-run --job-name clinlab-raw-to-conformed
  aws glue get-job-runs --job-name clinlab-raw-to-conformed --max-items 1   # wait for SUCCEEDED
  aws glue start-crawler --name clinlab-conformed-crawler
  Then open Athena, replace <BUCKET> with $BUCKET in aws/athena_gold.sql and run it.
EOF

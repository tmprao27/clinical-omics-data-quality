#!/usr/bin/env bash
# Deletes everything setup.sh created. Run at the end of Day 2 to protect your credits.
# Usage: BUCKET=clinlab-demo-20261017 bash aws/teardown.sh
set -uo pipefail
: "${BUCKET:?set BUCKET}"
aws glue delete-crawler --name clinlab-conformed-crawler
aws glue delete-job --job-name clinlab-raw-to-conformed
for t in $(aws glue get-tables --database-name clinlab --query 'TableList[].Name' --output text); do
  aws glue delete-table --database-name clinlab --name "$t"; done
aws glue delete-database --name clinlab
aws iam delete-role-policy --role-name ClinLabGlueRole --policy-name ClinLabBucketAccess
aws iam detach-role-policy --role-name ClinLabGlueRole \
  --policy-arn arn:aws:iam::aws:policy/service-role/AWSGlueServiceRole
aws iam delete-role --role-name ClinLabGlueRole
aws s3 rm "s3://$BUCKET" --recursive && aws s3api delete-bucket --bucket "$BUCKET"
echo "Teardown complete. Check Billing > Bills for anything still running."

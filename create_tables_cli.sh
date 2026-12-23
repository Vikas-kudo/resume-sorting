#!/usr/bin/env bash
set -euo pipefail

REGION="${AWS_REGION:-us-east-1}"
JOBS_TABLE="${DYNAMODB_JOBS_TABLE:-ResumeSortingJobs}"
CANDIDATES_TABLE="${DYNAMODB_CANDIDATES_TABLE:-ResumeSortingCandidates}"
NOTIFICATIONS_TABLE="${DYNAMODB_NOTIFICATIONS_TABLE:-ResumeSortingNotifications}"
SNS_TOPIC_NAME="${SNS_TOPIC_NAME:-resume-sorting-alerts}"

echo "Creating DynamoDB table: ${JOBS_TABLE} in ${REGION}..."
aws dynamodb create-table \
  --region "${REGION}" \
  --table-name "${JOBS_TABLE}" \
  --attribute-definitions AttributeName=job_id,AttributeType=S \
  --key-schema AttributeName=job_id,KeyType=HASH \
  --billing-mode PAY_PER_REQUEST

echo "Creating DynamoDB table: ${CANDIDATES_TABLE} with JobIdScoreIndex GSI..."
aws dynamodb create-table \
  --region "${REGION}" \
  --table-name "${CANDIDATES_TABLE}" \
  --attribute-definitions \
    AttributeName=candidate_id,AttributeType=S \
    AttributeName=job_id,AttributeType=S \
    AttributeName=score_total,AttributeType=N \
  --key-schema AttributeName=candidate_id,KeyType=HASH \
  --global-secondary-indexes '[
    {
      "IndexName": "JobIdScoreIndex",
      "KeySchema": [
        {"AttributeName": "job_id", "KeyType": "HASH"},
        {"AttributeName": "score_total", "KeyType": "RANGE"}
      ],
      "Projection": {"ProjectionType": "ALL"}
    }
  ]' \
  --billing-mode PAY_PER_REQUEST

echo "Creating DynamoDB table: ${NOTIFICATIONS_TABLE}..."
aws dynamodb create-table \
  --region "${REGION}" \
  --table-name "${NOTIFICATIONS_TABLE}" \
  --attribute-definitions AttributeName=notification_id,AttributeType=S \
  --key-schema AttributeName=notification_id,KeyType=HASH \
  --billing-mode PAY_PER_REQUEST

echo "Creating SNS topic: ${SNS_TOPIC_NAME}..."
aws sns create-topic --region "${REGION}" --name "${SNS_TOPIC_NAME}"

echo "Done! Wait for tables to become ACTIVE, then set SNS_TOPIC_ARN and APP_MODE=aws in your EC2 environment."

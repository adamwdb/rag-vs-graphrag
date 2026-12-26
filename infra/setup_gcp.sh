#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# BigQuery + BigLake Iceberg Hybrid GraphRAG — Serverless GCP Bootstrap
# Cost profile: $0/hr when idle (BigQuery + GCS + Vertex AI pay-per-call only)
# ==============================================================================
# Usage:
#   export PROJECT_ID="your-gcp-project-id"
#   export REGION="us-central1"           # Use a single region matching Vertex AI (e.g. us-central1, asia-southeast1)
#   export BUCKET_NAME="${PROJECT_ID}-bq-kg-lakehouse"
#   export DATASET_ID="supply_chain_kg"
#   export CONNECTION_ID="biglake_ai_conn"
#   bash infra/setup_gcp.sh
# ==============================================================================

: "${PROJECT_ID:?Please set PROJECT_ID}"
: "${REGION:=us-central1}"
: "${BUCKET_NAME:=${PROJECT_ID}-bq-kg-lakehouse}"
: "${DATASET_ID:=supply_chain_kg}"
: "${CONNECTION_ID:=biglake_ai_conn}"

# Ensure Google Cloud SDK binaries are on PATH in non-interactive macOS shells
for sdk_bin in \
  "${HOME}/google-cloud-sdk/bin" \
  "/opt/homebrew/share/google-cloud-sdk/bin" \
  "/opt/homebrew/bin" \
  "/usr/local/bin"; do
  if [ -d "${sdk_bin}" ]; then
    export PATH="${sdk_bin}:${PATH}"
  fi
done

echo "==> Configuring project=${PROJECT_ID}, region=${REGION}"
gcloud config set project "${PROJECT_ID}"

echo "==> 1/5 Enabling required serverless APIs..."
gcloud services enable \
  bigquery.googleapis.com \
  bigqueryconnection.googleapis.com \
  biglake.googleapis.com \
  aiplatform.googleapis.com \
  storage.googleapis.com

echo "==> 2/5 Creating GCS lakehouse bucket: gs://${BUCKET_NAME} (${REGION})..."
if ! gcloud storage buckets describe "gs://${BUCKET_NAME}" >/dev/null 2>&1; then
  gcloud storage buckets create "gs://${BUCKET_NAME}" \
    --location="${REGION}" \
    --uniform-bucket-level-access
else
  echo "    Bucket already exists, skipping."
fi

echo "==> 3/5 Creating BigQuery dataset: ${PROJECT_ID}:${DATASET_ID} (${REGION})..."
if ! bq show "${PROJECT_ID}:${DATASET_ID}" >/dev/null 2>&1; then
  bq --location="${REGION}" mk --dataset "${PROJECT_ID}:${DATASET_ID}"
else
  echo "    Dataset already exists, skipping."
fi

echo "==> 4/5 Creating BigQuery Cloud Resource Connection: ${CONNECTION_ID} (${REGION})..."
if ! bq show --connection --location="${REGION}" "${PROJECT_ID}.${REGION}.${CONNECTION_ID}" >/dev/null 2>&1; then
  bq mk --connection \
    --location="${REGION}" \
    --project_id="${PROJECT_ID}" \
    --connection_type=CLOUD_RESOURCE \
    "${CONNECTION_ID}"
else
  echo "    Connection already exists, skipping."
fi

CONN_SA=$(bq show --format=prettyjson --connection --location="${REGION}" "${PROJECT_ID}.${REGION}.${CONNECTION_ID}" \
  | python3 -c "import sys, json; print(json.load(sys.stdin)['cloudResource']['serviceAccountId'])")

echo "==> 5/5 Granting least-privilege IAM roles to Connection SA: ${CONN_SA}"
# Needed for BigLake Iceberg read/write + Object Table access on our bucket
gcloud storage buckets add-iam-policy-binding "gs://${BUCKET_NAME}" \
  --member="serviceAccount:${CONN_SA}" \
  --role="roles/storage.objectAdmin" >/dev/null

# Needed for BigQuery ML remote Vertex AI calls (Gemini + Embeddings)
# Note: --condition=None avoids interactive prompt on projects with existing conditional IAM bindings
gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
  --member="serviceAccount:${CONN_SA}" \
  --role="roles/aiplatform.user" \
  --condition=None >/dev/null

echo ""
echo "Setup complete!"
echo "  Project:    ${PROJECT_ID}"
echo "  Region:     ${REGION}"
echo "  Bucket:     gs://${BUCKET_NAME}"
echo "  Dataset:    ${PROJECT_ID}.${DATASET_ID}"
echo "  Connection: ${PROJECT_ID}.${REGION}.${CONNECTION_ID}"
echo "  Conn SA:    ${CONN_SA}"
echo ""
echo "Note: IAM propagation can take 30-60 seconds before the first remote model query."

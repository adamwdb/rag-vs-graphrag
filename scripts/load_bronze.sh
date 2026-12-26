#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Upload local CSVs + 10 Supplier QA PDFs to GCS, create BigLake Managed
# Apache Iceberg Bronze tables + BigLake Object Table, and load data ($0 AI cost).
# ==============================================================================

: "${PROJECT_ID:?Please set PROJECT_ID}"
: "${REGION:=us-central1}"
: "${BUCKET_NAME:=${PROJECT_ID}-bq-kg-lakehouse}"
: "${DATASET_ID:=supply_chain_kg}"
: "${CONNECTION_ID:=biglake_ai_conn}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
GEN_DIR="${ROOT_DIR}/data/generated"

for sdk_bin in \
  "${HOME}/google-cloud-sdk/bin" \
  "/opt/homebrew/share/google-cloud-sdk/bin" \
  "/opt/homebrew/bin" \
  "/usr/local/bin"; do
  if [ -d "${sdk_bin}" ]; then
    export PATH="${sdk_bin}:${PATH}"
  fi
done

echo "==> 1/3 Uploading CSVs & 10 PDFs to gs://${BUCKET_NAME}/raw/ ..."
gcloud storage cp "${GEN_DIR}"/*.csv "gs://${BUCKET_NAME}/raw/csv/"
gcloud storage cp "${GEN_DIR}"/supplier_pdfs/*.pdf "gs://${BUCKET_NAME}/raw/supplier_pdfs/"

echo "==> 2/3 Creating BigLake Managed Apache Iceberg tables + BigLake Object Table..."
RENDERED_SQL=$(sed \
  -e "s|\${PROJECT_ID}|${PROJECT_ID}|g" \
  -e "s|\${REGION}|${REGION}|g" \
  -e "s|\${BUCKET_NAME}|${BUCKET_NAME}|g" \
  -e "s|\${DATASET_ID}|${DATASET_ID}|g" \
  -e "s|\${CONNECTION_ID}|${CONNECTION_ID}|g" \
  "${ROOT_DIR}/sql/02_bronze_biglake_iceberg.sql")

bq query --location="${REGION}" --use_legacy_sql=false <<< "${RENDERED_SQL}"

echo "==> 3/3 Loading CSVs from GCS into BigLake Managed Iceberg Bronze tables..."
# Note: BigQuery Managed Iceberg tables do NOT support LOAD DATA OVERWRITE;
# since step 2 freshly creates/replaces the tables, we use LOAD DATA INTO.
LOAD_SQL="
LOAD DATA INTO \`${PROJECT_ID}.${DATASET_ID}.bronze_suppliers\` (
  supplier_id STRING, supplier_name STRING, location STRING,
  tier STRING, audit_status STRING, specialty STRING
)
FROM FILES (
  format = 'CSV',
  uris = ['gs://${BUCKET_NAME}/raw/csv/suppliers.csv'],
  skip_leading_rows = 1
);

LOAD DATA INTO \`${PROJECT_ID}.${DATASET_ID}.bronze_products\` (
  sku_id STRING, product_name STRING, category STRING,
  supplier_id STRING, component_id STRING, component_name STRING,
  unit_price_usd FLOAT64
)
FROM FILES (
  format = 'CSV',
  uris = ['gs://${BUCKET_NAME}/raw/csv/products.csv'],
  skip_leading_rows = 1
);

LOAD DATA INTO \`${PROJECT_ID}.${DATASET_ID}.bronze_warehouses\` (
  warehouse_id STRING, warehouse_name STRING, region STRING, country STRING
)
FROM FILES (
  format = 'CSV',
  uris = ['gs://${BUCKET_NAME}/raw/csv/warehouses.csv'],
  skip_leading_rows = 1
);

LOAD DATA INTO \`${PROJECT_ID}.${DATASET_ID}.bronze_inventory\` (
  sku_id STRING, warehouse_id STRING, units_on_hand INT64,
  at_risk_flag BOOL, lot_number STRING, snapshot_date DATE
)
FROM FILES (
  format = 'CSV',
  uris = ['gs://${BUCKET_NAME}/raw/csv/inventory.csv'],
  skip_leading_rows = 1
);

LOAD DATA INTO \`${PROJECT_ID}.${DATASET_ID}.bronze_reviews\` (
  review_id STRING, review_date DATE, sku_id STRING,
  rating INT64, channel STRING, review_text STRING
)
FROM FILES (
  format = 'CSV',
  uris = ['gs://${BUCKET_NAME}/raw/csv/reviews.csv'],
  skip_leading_rows = 1
);
"

bq query --location="${REGION}" --use_legacy_sql=false <<< "${LOAD_SQL}"

echo "==> Verifying row counts across Bronze BigLake Iceberg tables & Object Table..."
VERIFY_SQL="
SELECT 'bronze_suppliers (Iceberg)' AS table_name, COUNT(*) AS row_count FROM \`${PROJECT_ID}.${DATASET_ID}.bronze_suppliers\`
UNION ALL SELECT 'bronze_products (Iceberg)', COUNT(*) FROM \`${PROJECT_ID}.${DATASET_ID}.bronze_products\`
UNION ALL SELECT 'bronze_warehouses (Iceberg)', COUNT(*) FROM \`${PROJECT_ID}.${DATASET_ID}.bronze_warehouses\`
UNION ALL SELECT 'bronze_inventory (Iceberg)', COUNT(*) FROM \`${PROJECT_ID}.${DATASET_ID}.bronze_inventory\`
UNION ALL SELECT 'bronze_reviews (Iceberg)', COUNT(*) FROM \`${PROJECT_ID}.${DATASET_ID}.bronze_reviews\`
UNION ALL SELECT 'bronze_supplier_pdfs (Object Table)', COUNT(*) FROM \`${PROJECT_ID}.${DATASET_ID}.bronze_supplier_pdfs\`;
"
bq query --location="${REGION}" --use_legacy_sql=false <<< "${VERIFY_SQL}"

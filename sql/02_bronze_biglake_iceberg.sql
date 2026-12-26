-- ==============================================================================
-- 02_bronze_biglake_iceberg.sql
-- Bronze Layer:
--   - Structured E-Commerce Supply Chain tables as BigLake Managed Apache Iceberg
--     tables stored in GCS (open Parquet/Iceberg format, zero vendor lock-in).
--   - Unstructured Supplier QA PDFs as a BigLake Object Table over GCS.
-- ==============================================================================

-- 1. BigLake Managed Iceberg: Suppliers
CREATE OR REPLACE TABLE `${PROJECT_ID}.${DATASET_ID}.bronze_suppliers` (
  supplier_id STRING,
  supplier_name STRING,
  location STRING,
  tier STRING,
  audit_status STRING,
  specialty STRING
)
WITH CONNECTION `${PROJECT_ID}.${REGION}.${CONNECTION_ID}`
OPTIONS (
  file_format = 'PARQUET',
  table_format = 'ICEBERG',
  storage_uri = 'gs://${BUCKET_NAME}/iceberg/bronze_suppliers'
);

-- 2. BigLake Managed Iceberg: Products
CREATE OR REPLACE TABLE `${PROJECT_ID}.${DATASET_ID}.bronze_products` (
  sku_id STRING,
  product_name STRING,
  category STRING,
  supplier_id STRING,
  component_id STRING,
  component_name STRING,
  unit_price_usd FLOAT64
)
WITH CONNECTION `${PROJECT_ID}.${REGION}.${CONNECTION_ID}`
OPTIONS (
  file_format = 'PARQUET',
  table_format = 'ICEBERG',
  storage_uri = 'gs://${BUCKET_NAME}/iceberg/bronze_products'
);

-- 3. BigLake Managed Iceberg: Warehouses
CREATE OR REPLACE TABLE `${PROJECT_ID}.${DATASET_ID}.bronze_warehouses` (
  warehouse_id STRING,
  warehouse_name STRING,
  region STRING,
  country STRING
)
WITH CONNECTION `${PROJECT_ID}.${REGION}.${CONNECTION_ID}`
OPTIONS (
  file_format = 'PARQUET',
  table_format = 'ICEBERG',
  storage_uri = 'gs://${BUCKET_NAME}/iceberg/bronze_warehouses'
);

-- 4. BigLake Managed Iceberg: Inventory
CREATE OR REPLACE TABLE `${PROJECT_ID}.${DATASET_ID}.bronze_inventory` (
  sku_id STRING,
  warehouse_id STRING,
  units_on_hand INT64,
  at_risk_flag BOOL,
  lot_number STRING,
  snapshot_date DATE
)
WITH CONNECTION `${PROJECT_ID}.${REGION}.${CONNECTION_ID}`
OPTIONS (
  file_format = 'PARQUET',
  table_format = 'ICEBERG',
  storage_uri = 'gs://${BUCKET_NAME}/iceberg/bronze_inventory'
);

-- 5. BigLake Managed Iceberg: Unstructured Customer Reviews
CREATE OR REPLACE TABLE `${PROJECT_ID}.${DATASET_ID}.bronze_reviews` (
  review_id STRING,
  review_date DATE,
  sku_id STRING,
  rating INT64,
  channel STRING,
  review_text STRING
)
WITH CONNECTION `${PROJECT_ID}.${REGION}.${CONNECTION_ID}`
OPTIONS (
  file_format = 'PARQUET',
  table_format = 'ICEBERG',
  storage_uri = 'gs://${BUCKET_NAME}/iceberg/bronze_reviews'
);

-- 6. BigLake Object Table: 10 Small Supplier QA / Incident PDFs in GCS
CREATE OR REPLACE EXTERNAL TABLE `${PROJECT_ID}.${DATASET_ID}.bronze_supplier_pdfs`
WITH CONNECTION `${PROJECT_ID}.${REGION}.${CONNECTION_ID}`
OPTIONS (
  object_metadata = 'SIMPLE',
  uris = ['gs://${BUCKET_NAME}/raw/supplier_pdfs/*.pdf']
);

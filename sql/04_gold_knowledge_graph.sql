-- ==============================================================================
-- 04_gold_knowledge_graph.sql
-- Gold Layer — Intentional Hybrid Storage Pattern:
--   1. gold_kg_edges -> BigLake Managed Apache Iceberg table (GCS)
--      Open, portable Knowledge Graph relationships readable by any Iceberg engine.
--   2. gold_kg_nodes -> Native BigQuery table
--      Ready for ML.GENERATE_EMBEDDING + CREATE VECTOR INDEX (native BQ requirement).
-- ==============================================================================

-- 1. Build Gold Knowledge Graph Nodes (Native BigQuery Table)
CREATE OR REPLACE TABLE `${PROJECT_ID}.${DATASET_ID}.gold_kg_nodes` AS

-- Supplier nodes
SELECT
  supplier_id AS node_id,
  'SUPPLIER' AS node_type,
  supplier_name AS canonical_name,
  CONCAT(
    'Supplier ', supplier_name, ' (', supplier_id, ') located in ', location,
    ', Tier: ', tier, ', Audit Status: ', audit_status, ', Specialty: ', specialty
  ) AS node_text
FROM `${PROJECT_ID}.${DATASET_ID}.bronze_suppliers`

UNION ALL

-- Product SKU nodes
SELECT
  sku_id AS node_id,
  'PRODUCT' AS node_type,
  product_name AS canonical_name,
  CONCAT(
    'Product ', product_name, ' (', sku_id, '), Category: ', category,
    ', Unit Price: $', CAST(unit_price_usd AS STRING),
    ', Uses Component: ', component_name, ' (', component_id, ')'
  ) AS node_text
FROM `${PROJECT_ID}.${DATASET_ID}.bronze_products`

UNION ALL

-- Component nodes (deduplicated)
SELECT DISTINCT
  component_id AS node_id,
  'COMPONENT' AS node_type,
  component_name AS canonical_name,
  CONCAT('Hardware Component ', component_name, ' (', component_id, ')') AS node_text
FROM `${PROJECT_ID}.${DATASET_ID}.bronze_products`

UNION ALL

-- Warehouse nodes
SELECT
  warehouse_id AS node_id,
  'WAREHOUSE' AS node_type,
  warehouse_name AS canonical_name,
  CONCAT(
    'Fulfillment Warehouse ', warehouse_name, ' (', warehouse_id, ') in ',
    country, ' (Region: ', region, ')'
  ) AS node_text
FROM `${PROJECT_ID}.${DATASET_ID}.bronze_warehouses`

UNION ALL

-- QA Incident / Factory Lot nodes extracted from GCS PDFs
SELECT
  report_id AS node_id,
  'QA_INCIDENT' AS node_type,
  CONCAT(report_id, ' / ', lot_number) AS canonical_name,
  CONCAT(
    'Supplier QA Report ', report_id, ' (Severity: ', severity, ', Lot: ', lot_number,
    ', Defect: ', defect_category, ') for Supplier ', supplier_name, ' (', supplier_id,
    '), Component ', component_name, ' (', component_id, '). Root Cause: ',
    root_cause_summary, ' Action: ', immediate_action, ' Source PDF: ', uri
  ) AS node_text
FROM `${PROJECT_ID}.${DATASET_ID}.silver_pdf_extractions`

UNION ALL

-- Aggregated Defect Cluster nodes extracted from Customer Reviews
SELECT
  CONCAT('DEFECT_', defect_category, '_', sku_id) AS node_id,
  'CUSTOMER_DEFECT_SIGNAL' AS node_type,
  CONCAT(defect_category, ' on ', sku_id) AS canonical_name,
  CONCAT(
    'Customer defect signal: ', defect_category, ' on product ', sku_id,
    ' (', CAST(COUNT(*) AS STRING), ' negative reviews, Max Severity: ',
    MAX(severity), '). Sample symptoms: ',
    STRING_AGG(symptom_summary, '; ' LIMIT 3)
  ) AS node_text
FROM `${PROJECT_ID}.${DATASET_ID}.silver_review_extractions`
WHERE has_defect = TRUE
GROUP BY defect_category, sku_id;


-- 2. Build Gold Knowledge Graph Edges as a BigLake Managed Apache Iceberg Table!
CREATE OR REPLACE TABLE `${PROJECT_ID}.${DATASET_ID}.gold_kg_edges` (
  src_id STRING,
  rel_type STRING,
  dst_id STRING,
  weight FLOAT64,
  metadata STRING
)
WITH CONNECTION `${PROJECT_ID}.${REGION}.${CONNECTION_ID}`
OPTIONS (
  file_format = 'PARQUET',
  table_format = 'ICEBERG',
  storage_uri = 'gs://${BUCKET_NAME}/iceberg/gold_kg_edges'
);

INSERT INTO `${PROJECT_ID}.${DATASET_ID}.gold_kg_edges`
-- Edge 1: PRODUCT -> USES_COMPONENT -> COMPONENT
SELECT
  sku_id AS src_id,
  'USES_COMPONENT' AS rel_type,
  component_id AS dst_id,
  1.0 AS weight,
  CONCAT('Product ', product_name, ' uses ', component_name) AS metadata
FROM `${PROJECT_ID}.${DATASET_ID}.bronze_products`

UNION ALL

-- Edge 2: COMPONENT -> SUPPLIED_BY -> SUPPLIER
SELECT DISTINCT
  component_id AS src_id,
  'SUPPLIED_BY' AS rel_type,
  supplier_id AS dst_id,
  1.0 AS weight,
  CONCAT('Component ', component_name, ' supplied by ', supplier_id) AS metadata
FROM `${PROJECT_ID}.${DATASET_ID}.bronze_products`

UNION ALL

-- Edge 3: PRODUCT -> STOCKED_AT -> WAREHOUSE (with exact lot & unit count metadata!)
SELECT
  sku_id AS src_id,
  'STOCKED_AT' AS rel_type,
  warehouse_id AS dst_id,
  CAST(units_on_hand AS FLOAT64) AS weight,
  CONCAT(
    'units_on_hand=', CAST(units_on_hand AS STRING),
    ', lot_number=', lot_number,
    ', at_risk=', CAST(at_risk_flag AS STRING)
  ) AS metadata
FROM `${PROJECT_ID}.${DATASET_ID}.bronze_inventory`

UNION ALL

-- Edge 4: QA_INCIDENT (PDF) -> FLAGS_COMPONENT -> COMPONENT
SELECT
  report_id AS src_id,
  'FLAGS_COMPONENT' AS rel_type,
  component_id AS dst_id,
  1.0 AS weight,
  CONCAT('lot=', lot_number, ', severity=', severity, ', defect=', defect_category) AS metadata
FROM `${PROJECT_ID}.${DATASET_ID}.silver_pdf_extractions`
WHERE component_id IS NOT NULL

UNION ALL

-- Edge 5: QA_INCIDENT (PDF) -> IMPLICATES_SUPPLIER -> SUPPLIER
SELECT
  report_id AS src_id,
  'IMPLICATES_SUPPLIER' AS rel_type,
  supplier_id AS dst_id,
  1.0 AS weight,
  CONCAT('lot=', lot_number, ', severity=', severity) AS metadata
FROM `${PROJECT_ID}.${DATASET_ID}.silver_pdf_extractions`
WHERE supplier_id IS NOT NULL

UNION ALL

-- Edge 6: QA_INCIDENT (PDF) -> AFFECTS_PRODUCT -> PRODUCT
SELECT
  p.report_id AS src_id,
  'AFFECTS_PRODUCT' AS rel_type,
  sku AS dst_id,
  1.0 AS weight,
  CONCAT('lot=', p.lot_number, ', severity=', p.severity) AS metadata
FROM `${PROJECT_ID}.${DATASET_ID}.silver_pdf_extractions` p,
UNNEST(p.affected_skus) AS sku

UNION ALL

-- Edge 7: CUSTOMER_DEFECT_SIGNAL -> REPORTED_ON -> PRODUCT
SELECT
  CONCAT('DEFECT_', defect_category, '_', sku_id) AS src_id,
  'REPORTED_ON' AS rel_type,
  sku_id AS dst_id,
  CAST(COUNT(*) AS FLOAT64) AS weight,
  CONCAT('review_count=', CAST(COUNT(*) AS STRING), ', defect=', defect_category) AS metadata
FROM `${PROJECT_ID}.${DATASET_ID}.silver_review_extractions`
WHERE has_defect = TRUE
GROUP BY defect_category, sku_id;

-- ==============================================================================
-- 05_vector_embeddings.sql
-- Generates semantic embeddings for:
--   1. gold_kg_nodes_embedded (used by Hybrid Vector + GraphRAG)
--   2. baseline_vector_chunks (raw reviews + PDF summaries for Vector-Only RAG)
--
-- Note on CREATE VECTOR INDEX:
--   BigQuery's CREATE VECTOR INDEX requires (a) a Native BigQuery table (not
--   BigLake Iceberg) and (b) >= 5,000 rows for IVF/TreeAH indexing. Below 5,000
--   rows, VECTOR_SEARCH automatically executes exact similarity search cleanly.
-- ==============================================================================

-- 1. Embed Gold Knowledge Graph Nodes (for Hybrid Vector + GraphRAG anchor lookup)
CREATE OR REPLACE TABLE `${PROJECT_ID}.${DATASET_ID}.gold_kg_nodes_embedded` AS
SELECT
  node_id,
  node_type,
  canonical_name,
  node_text,
  ml_generate_embedding_result AS embedding
FROM ML.GENERATE_EMBEDDING(
  MODEL `${PROJECT_ID}.${DATASET_ID}.text_embedding_model`,
  (
    SELECT
      node_id,
      node_type,
      canonical_name,
      node_text,
      node_text AS content
    FROM `${PROJECT_ID}.${DATASET_ID}.gold_kg_nodes`
  ),
  STRUCT(TRUE AS flatten_json_output, 'RETRIEVAL_DOCUMENT' AS task_type)
);

-- 2. Embed Baseline Unstructured Chunks (Raw Reviews + PDF Reports) for Vector-Only RAG
CREATE OR REPLACE TABLE `${PROJECT_ID}.${DATASET_ID}.baseline_vector_chunks` AS
WITH raw_docs AS (
  SELECT
    review_id AS doc_id,
    'REVIEW' AS doc_type,
    CONCAT('Review ', review_id, ' (', CAST(review_date AS STRING), ', SKU: ', sku_id, ', Rating: ', CAST(rating AS STRING), '): ', review_text) AS content
  FROM `${PROJECT_ID}.${DATASET_ID}.bronze_reviews`

  UNION ALL

  SELECT
    report_id AS doc_id,
    'SUPPLIER_PDF' AS doc_type,
    CONCAT(
      'Supplier QA Report ', report_id, ' (Severity: ', severity, ', Lot: ', lot_number,
      ', Supplier: ', supplier_name, ' ', supplier_id, ', Component: ', component_name,
      ' ', component_id, ', Defect: ', defect_category, '). ',
      root_cause_summary, ' ', immediate_action
    ) AS content
  FROM `${PROJECT_ID}.${DATASET_ID}.silver_pdf_extractions`
)
SELECT
  doc_id,
  doc_type,
  content,
  ml_generate_embedding_result AS embedding
FROM ML.GENERATE_EMBEDDING(
  MODEL `${PROJECT_ID}.${DATASET_ID}.text_embedding_model`,
  TABLE raw_docs,
  STRUCT(TRUE AS flatten_json_output, 'RETRIEVAL_DOCUMENT' AS task_type)
);

-- Production scale DDL (for datasets >= 5,000 rows on Native BigQuery tables):
-- CREATE VECTOR INDEX kg_nodes_vec_idx
-- ON `${PROJECT_ID}.${DATASET_ID}.gold_kg_nodes_embedded`(embedding)
-- OPTIONS(index_type = 'IVF', distance_type = 'COSINE');

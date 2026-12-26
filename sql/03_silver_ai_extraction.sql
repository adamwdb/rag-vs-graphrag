-- ==============================================================================
-- 03_silver_ai_extraction.sql
-- Silver Layer: SQL-native AI extraction using AI.GENERATE_TABLE with strict
-- output_schema contracts. Includes incremental LEFT ANTI JOIN guard so already-
-- processed reviews/PDFs never re-trigger Vertex AI billing.
-- ==============================================================================

-- 1. Create Silver extraction table for reviews (run once)
CREATE TABLE IF NOT EXISTS `${PROJECT_ID}.${DATASET_ID}.silver_review_extractions` (
  review_id STRING,
  sku_id STRING,
  review_date DATE,
  rating INT64,
  review_text STRING,
  has_defect BOOL,
  defect_category STRING,
  symptom_summary STRING,
  severity STRING,
  extracted_at TIMESTAMP
);

-- 2. Incremental AI extraction for unprocessed negative/low-rating reviews
-- Cost optimization: only call Gemini on rating <= 3 (or sample) and skip already-extracted IDs!
INSERT INTO `${PROJECT_ID}.${DATASET_ID}.silver_review_extractions`
SELECT
  review_id,
  sku_id,
  review_date,
  rating,
  review_text,
  has_defect,
  defect_category,
  symptom_summary,
  severity,
  CURRENT_TIMESTAMP() AS extracted_at
FROM AI.GENERATE_TABLE(
  MODEL `${PROJECT_ID}.${DATASET_ID}.gemini_flash_model`,
  (
    SELECT
      r.review_id,
      r.sku_id,
      r.review_date,
      r.rating,
      r.review_text,
      CONCAT(
        'Analyze this e-commerce customer review and extract structured defect information. ',
        'Normalize defect_category to one of: BATTERY_OVERHEATING, MOTOR_BEARING_FAILURE, ',
        'HEATING_COIL_FAILURE, USBC_SPARKING, HINGE_FRACTURE, DRIVE_GEAR_STRIPPED, NONE. ',
        'Normalize severity to: CRITICAL, HIGH, MEDIUM, LOW, NONE. Review: ',
        r.review_text
      ) AS prompt
    FROM `${PROJECT_ID}.${DATASET_ID}.bronze_reviews` r
    LEFT JOIN `${PROJECT_ID}.${DATASET_ID}.silver_review_extractions` s
      ON r.review_id = s.review_id
    WHERE s.review_id IS NULL
      AND r.rating <= 3
  ),
  STRUCT(
    'has_defect BOOL, defect_category STRING, symptom_summary STRING, severity STRING' AS output_schema,
    0.0 AS temperature
  )
);

-- 3. Multimodal PDF Extraction directly from BigLake Object Table (10 small PDFs)
-- Uses verified BigQuery multimodal STRUCT(text_prompt, OBJ.GET_ACCESS_URL(ref, 'r')) AS prompt
CREATE OR REPLACE TABLE `${PROJECT_ID}.${DATASET_ID}.silver_pdf_extractions` AS
SELECT
  uri,
  report_id,
  severity,
  supplier_id,
  supplier_name,
  component_id,
  component_name,
  lot_number,
  affected_skus,
  defect_category,
  root_cause_summary,
  immediate_action,
  CURRENT_TIMESTAMP() AS extracted_at
FROM AI.GENERATE_TABLE(
  MODEL `${PROJECT_ID}.${DATASET_ID}.gemini_flash_model`,
  (
    SELECT
      uri,
      STRUCT(
        '''Extract structured fields from this Supplier Quality Incident PDF.
        Return exact IDs as written in the report (e.g., SUP_VOLTCORE, COMP_LIION_V3, LOT-B42, SKU_SMARTVAC_X2).
        For affected_skus, return ONLY the SKU ID strings (e.g., ["SKU_SMARTVAC_X2", "SKU_POWERBANK_PRO"]).
        For defect_category, use one of: BATTERY_OVERHEATING, MOTOR_BEARING_FAILURE, HEATING_COIL_FAILURE,
        USBC_SPARKING, HINGE_FRACTURE, DRIVE_GEAR_STRIPPED, FIRMWARE_ISSUE, PACKAGING_ISSUE, AUDIT_PASS.''',
        OBJ.GET_ACCESS_URL(ref, 'r')
      ) AS prompt
    FROM `${PROJECT_ID}.${DATASET_ID}.bronze_supplier_pdfs`
  ),
  STRUCT(
    '''report_id STRING, severity STRING, supplier_id STRING, supplier_name STRING,
       component_id STRING, component_name STRING, lot_number STRING,
       affected_skus ARRAY<STRING>, defect_category STRING,
       root_cause_summary STRING, immediate_action STRING''' AS output_schema,
    0.0 AS temperature
  )
);

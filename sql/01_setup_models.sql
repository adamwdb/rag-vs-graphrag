-- ==============================================================================
-- 01_setup_models.sql
-- Creates BigQuery ML Remote Models pointing to Vertex AI Gemini & Embeddings.
-- Replace ${PROJECT_ID}, ${REGION}, ${DATASET_ID}, ${CONNECTION_ID} before run.
-- ==============================================================================

-- 1. Remote Gemini model (low-cost Flash / Flash-Lite for structured extraction & Q&A)
-- Note: Verify exact active GA Gemini endpoint in your region during Phase 1 smoke test.
CREATE OR REPLACE MODEL `${PROJECT_ID}.${DATASET_ID}.gemini_flash_model`
REMOTE WITH CONNECTION `${PROJECT_ID}.${REGION}.${CONNECTION_ID}`
OPTIONS (
  ENDPOINT = 'gemini-2.5-flash'
);

-- 2. Remote Text Embedding model (live-verified 3072-dim Gemini embeddings)
CREATE OR REPLACE MODEL `${PROJECT_ID}.${DATASET_ID}.text_embedding_model`
REMOTE WITH CONNECTION `${PROJECT_ID}.${REGION}.${CONNECTION_ID}`
OPTIONS (
  ENDPOINT = 'gemini-embedding-001'
);

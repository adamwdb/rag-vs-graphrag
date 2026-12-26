#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Build Silver (AI.GENERATE_TABLE on 10 PDFs + 120 negative reviews),
# Gold Knowledge Graph (gold_kg_nodes Native + gold_kg_edges BigLake Iceberg),
# and 3072-dim Gemini Embeddings (gold_kg_nodes_embedded + baseline_vector_chunks).
# ==============================================================================

: "${PROJECT_ID:?Please set PROJECT_ID}"
: "${REGION:=us-central1}"
: "${BUCKET_NAME:=${PROJECT_ID}-bq-kg-lakehouse}"
: "${DATASET_ID:=supply_chain_kg}"
: "${CONNECTION_ID:=biglake_ai_conn}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

for sdk_bin in \
  "${HOME}/google-cloud-sdk/bin" \
  "/opt/homebrew/share/google-cloud-sdk/bin" \
  "/opt/homebrew/bin" \
  "/usr/local/bin"; do
  if [ -d "${sdk_bin}" ]; then
    export PATH="${sdk_bin}:${PATH}"
  fi
done

run_sql_file() {
  local sql_file="$1"
  echo "==> Running ${sql_file} ..."
  local rendered
  rendered=$(sed \
    -e "s|\${PROJECT_ID}|${PROJECT_ID}|g" \
    -e "s|\${REGION}|${REGION}|g" \
    -e "s|\${BUCKET_NAME}|${BUCKET_NAME}|g" \
    -e "s|\${DATASET_ID}|${DATASET_ID}|g" \
    -e "s|\${CONNECTION_ID}|${CONNECTION_ID}|g" \
    "${sql_file}")
  bq query --location="${REGION}" --use_legacy_sql=false <<< "${rendered}"
}

run_sql_file "${ROOT_DIR}/sql/03_silver_ai_extraction.sql"
run_sql_file "${ROOT_DIR}/sql/04_gold_knowledge_graph.sql"
run_sql_file "${ROOT_DIR}/sql/05_vector_embeddings.sql"

echo ""
echo "==> VERIFICATION SUMMARY:"
SUMMARY_SQL="
SELECT '1_silver_pdf_extractions' AS layer_table, COUNT(*) AS row_count FROM \`${PROJECT_ID}.${DATASET_ID}.silver_pdf_extractions\`
UNION ALL SELECT '2_silver_review_extractions', COUNT(*) FROM \`${PROJECT_ID}.${DATASET_ID}.silver_review_extractions\`
UNION ALL SELECT '3_gold_kg_nodes (Native BQ)', COUNT(*) FROM \`${PROJECT_ID}.${DATASET_ID}.gold_kg_nodes\`
UNION ALL SELECT '4_gold_kg_edges (BigLake Iceberg)', COUNT(*) FROM \`${PROJECT_ID}.${DATASET_ID}.gold_kg_edges\`
UNION ALL SELECT '5_gold_kg_nodes_embedded (3072d)', COUNT(*) FROM \`${PROJECT_ID}.${DATASET_ID}.gold_kg_nodes_embedded\`
UNION ALL SELECT '6_baseline_vector_chunks (3072d)', COUNT(*) FROM \`${PROJECT_ID}.${DATASET_ID}.baseline_vector_chunks\`
ORDER BY layer_table;
"
bq query --location="${REGION}" --use_legacy_sql=false <<< "${SUMMARY_SQL}"

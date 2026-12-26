#!/usr/bin/env python3
"""
All-Tables Vector-Only Benchmark:
Embeds every structured table (suppliers, products, warehouses, inventory)
plus all 300 reviews and 10 Supplier QA PDFs (446 total rows) into
`baseline_vector_chunks_all_tables` and evaluates all 15 questions with
Vector-Only RAG (`VECTOR_SEARCH`, top_k=8) for an apples-to-apples comparison
against Hybrid Vector + GraphRAG.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_benchmark import (
    CONNECTION_ID,
    DATASET_ID,
    GEMINI_ENDPOINT,
    PROJECT_ID,
    QUESTIONS_PATH,
    REGION,
    RESULTS_DIR,
    compute_entity_recall,
    run_bq_json,
    sql_escape,
)

BUILD_ALL_TABLE_CHUNKS_SQL = f"""
CREATE OR REPLACE TABLE `{PROJECT_ID}.{DATASET_ID}.baseline_vector_chunks_all_tables` AS
WITH all_docs AS (
  SELECT
    review_id AS doc_id, 'REVIEW' AS doc_type,
    CONCAT('Review ', review_id, ' (', CAST(review_date AS STRING), ', SKU: ', sku_id, ', Rating: ', CAST(rating AS STRING), '): ', review_text) AS content
  FROM `{PROJECT_ID}.{DATASET_ID}.bronze_reviews`

  UNION ALL

  SELECT
    report_id AS doc_id, 'SUPPLIER_PDF' AS doc_type,
    CONCAT(
      'Supplier QA Report ', report_id, ' (Severity: ', severity, ', Lot: ', lot_number,
      ', Supplier: ', supplier_name, ' ', supplier_id, ', Component: ', component_name,
      ' ', component_id, ', Defect: ', defect_category, '). ',
      root_cause_summary, ' ', immediate_action
    ) AS content
  FROM `{PROJECT_ID}.{DATASET_ID}.silver_pdf_extractions`

  UNION ALL

  SELECT
    supplier_id AS doc_id, 'SUPPLIER' AS doc_type,
    CONCAT('Supplier ', supplier_name, ' (', supplier_id, ') in ', location, ', Tier: ', tier, ', Audit: ', audit_status, ', Specialty: ', specialty) AS content
  FROM `{PROJECT_ID}.{DATASET_ID}.bronze_suppliers`

  UNION ALL

  SELECT
    sku_id AS doc_id, 'PRODUCT' AS doc_type,
    CONCAT('Product ', product_name, ' (', sku_id, '), Category: ', category, ', Supplier: ', supplier_id, ', Component: ', component_name, ' (', component_id, ')') AS content
  FROM `{PROJECT_ID}.{DATASET_ID}.bronze_products`

  UNION ALL

  SELECT
    warehouse_id AS doc_id, 'WAREHOUSE' AS doc_type,
    CONCAT('Warehouse ', warehouse_name, ' (', warehouse_id, ') in ', country, ' (Region: ', region, ')') AS content
  FROM `{PROJECT_ID}.{DATASET_ID}.bronze_warehouses`

  UNION ALL

  SELECT
    CONCAT(sku_id, '_', warehouse_id) AS doc_id, 'INVENTORY' AS doc_type,
    CONCAT('Inventory record: Product ', sku_id, ' stocked at Warehouse ', warehouse_id, ', units_on_hand=', CAST(units_on_hand AS STRING), ', lot_number=', lot_number, ', at_risk=', CAST(at_risk_flag AS STRING)) AS content
  FROM `{PROJECT_ID}.{DATASET_ID}.bronze_inventory`
)
SELECT
  doc_id, doc_type, content,
  ml_generate_embedding_result AS embedding
FROM ML.GENERATE_EMBEDDING(
  MODEL `{PROJECT_ID}.{DATASET_ID}.text_embedding_model`,
  TABLE all_docs,
  STRUCT(TRUE AS flatten_json_output, 'RETRIEVAL_DOCUMENT' AS task_type)
);
"""


def build_fair_vector_sql(question: str, top_k: int = 8) -> str:
    q = sql_escape(question)
    return f"""
WITH query_embedding AS (
  SELECT ml_generate_embedding_result AS q_vec
  FROM ML.GENERATE_EMBEDDING(
    MODEL `{PROJECT_ID}.{DATASET_ID}.text_embedding_model`,
    (SELECT '{q}' AS content),
    STRUCT(TRUE AS flatten_json_output, 'RETRIEVAL_QUERY' AS task_type)
  )
),
top_chunks AS (
  SELECT base.doc_id, base.doc_type, base.content
  FROM VECTOR_SEARCH(
    TABLE `{PROJECT_ID}.{DATASET_ID}.baseline_vector_chunks_all_tables`,
    'embedding',
    TABLE query_embedding,
    top_k => {top_k},
    distance_type => 'COSINE'
  )
),
rag_context AS (
  SELECT
    STRING_AGG(CONCAT(doc_type, ':', doc_id), ', ') AS retrieved_ids,
    STRING_AGG(CONCAT('[', doc_type, ' | ', doc_id, '] ', content), '\\n') AS context_block
  FROM top_chunks
)
SELECT
  retrieved_ids,
  AI.GENERATE(
    CONCAT(
      'You are a Supply Chain Intelligence analyst. Answer the question using ONLY the retrieved context below. ',
      'Cite exact IDs, warehouse names, and carefully sum exact unit totals if present. ',
      'If information needed to answer is missing, explicitly state what is missing.\\n\\n',
      'Question: {q}\\n\\nContext:\\n', context_block
    ),
    connection_id => '{PROJECT_ID}.{REGION}.{CONNECTION_ID}',
    endpoint => '{GEMINI_ENDPOINT}'
  ).result AS answer
FROM rag_context;
"""


def main() -> None:
    if "--skip-build" not in sys.argv:
        print("1/2 Embedding ALL 446 warehouse rows (reviews + PDFs + suppliers + products + warehouses + inventory)...")
        _, build_sec = run_bq_json(BUILD_ALL_TABLE_CHUNKS_SQL)
        print(f"    Built baseline_vector_chunks_all_tables in {build_sec:.1f}s")
    else:
        print("1/2 Reusing existing baseline_vector_chunks_all_tables (446 rows)...")

    questions = json.loads(QUESTIONS_PATH.read_text(encoding="utf-8"))
    print("\n2/2 Running ALL 15 questions (Q01-Q15) apples-to-apples with Fair Vector-Only (ALL 446 rows, top_k=8)...")

    results = []
    tier_recalls: dict[str, list[float]] = {}
    tier_secs: dict[str, list[float]] = {}

    for item in questions:
        qid = item["id"]
        tier = item["tier"]
        qtext = item["question"]
        expected = item["expected_entities"]
        tier_recalls.setdefault(tier, [])
        tier_secs.setdefault(tier, [])

        rows, sec = run_bq_json(build_fair_vector_sql(qtext, top_k=8))
        ans = rows[0].get("answer", "") if rows else ""
        ret_ids = rows[0].get("retrieved_ids", "") if rows else ""
        rec, hit, miss = compute_entity_recall(ans, expected)
        tier_recalls[tier].append(rec)
        tier_secs[tier].append(sec)

        results.append({
            "id": qid,
            "tier": tier,
            "question": qtext,
            "expected_entities": expected,
            "fair_vector_recall_pct": rec,
            "matched": hit,
            "missed": miss,
            "latency_sec": sec,
            "retrieved_top8_docs": ret_ids,
            "answer": ans,
        })
        print(f"  [{qid}] {tier[:6]} | Fair Vector-Only (446 rows): {rec:5.1f}% ({sec:4.1f}s) | Missed: {', '.join(miss) or 'None'}")

    print("\n=== UNBIASED 15/15 SUMMARY (Fair Vector-Only — ALL 446 Rows Embedded) ===")
    all_r, all_s = [], []
    for tier, vals in tier_recalls.items():
        avg_r = sum(vals) / len(vals)
        avg_s = sum(tier_secs[tier]) / len(tier_secs[tier])
        all_r.extend(vals)
        all_s.extend(tier_secs[tier])
        print(f"  {tier}: {avg_r:.1f}% (avg {avg_s:.2f}s)")
    print(f"  OVERALL (15 Qs): {sum(all_r)/len(all_r):.1f}% (avg {sum(all_s)/len(all_s):.2f}s)")

    out_file = RESULTS_DIR / "all_tables_vector_results.json"
    out_file.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved: {out_file}")


if __name__ == "__main__":
    main()

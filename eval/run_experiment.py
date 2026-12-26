#!/usr/bin/env python3
"""
Step 5 Benchmark Runner: Vector-Only RAG vs. Hybrid Vector + GraphRAG inside BigQuery.

Runs all 15 ground-truth supply chain questions (Tier 1 Single-Hop, Tier 2 Two-Hop,
Tier 3 Three-Hop) using 100% BigQuery SQL (`bq query --format=json`), measures:
  - Entity Recall (%) against exact expected_entities
  - Latency (seconds)
  - Side-by-side answers for Medium article evidence
  - Real FinOps audit via region-us-central1.INFORMATION_SCHEMA.JOBS_BY_PROJECT
"""

from __future__ import annotations

import csv
import json
import os
import subprocess
import time
from pathlib import Path

PROJECT_ID = os.environ.get("PROJECT_ID", "your-gcp-project-id")
REGION = os.environ.get("REGION", "us-central1")
DATASET_ID = os.environ.get("DATASET_ID", "supply_chain_kg")
CONNECTION_ID = os.environ.get("CONNECTION_ID", "biglake_ai_conn")
GEMINI_ENDPOINT = os.environ.get("GEMINI_ENDPOINT", "gemini-2.5-flash")

ROOT_DIR = Path(__file__).resolve().parent.parent
QUESTIONS_PATH = ROOT_DIR / "eval" / "questions_ground_truth.json"
RESULTS_DIR = ROOT_DIR / "eval" / "results"

# Friendly name aliases for fair recall matching (matches either canonical ID or exact name)
ENTITY_ALIASES = {
    "SKU_SMARTVAC_X2": ["SKU_SMARTVAC_X2", "SmartVac X2"],
    "SKU_POWERBANK_PRO": ["SKU_POWERBANK_PRO", "PowerBank Pro 20K", "PowerBank Pro"],
    "SKU_FOLDTAB_11": ["SKU_FOLDTAB_11", "FoldTab 11"],
    "SKU_CLAMLAMP": ["SKU_CLAMLAMP", "FlexArm Desk Lamp", "FlexArm"],
    "SKU_FASTCHARGE_100": ["SKU_FASTCHARGE_100", "HyperCharge 100W"],
    "SKU_DOCKPRO": ["SKU_DOCKPRO", "UniDock Pro"],
    "SKU_AIRPURE_PRO": ["SKU_AIRPURE_PRO", "AirPure Pro"],
    "SKU_DESKFAN_Q": ["SKU_DESKFAN_Q", "QuietBreeze"],
    "SKU_BREWMASTER": ["SKU_BREWMASTER", "BrewMaster Mini"],
    "SKU_SMARTKETTLE": ["SKU_SMARTKETTLE", "TempSense Smart Kettle", "TempSense"],
    "SUP_VOLTCORE": ["SUP_VOLTCORE", "VoltCore"],
    "SUP_AEROSEAL": ["SUP_AEROSEAL", "AeroSeal"],
    "SUP_THERMOGUARD": ["SUP_THERMOGUARD", "ThermoGuard"],
    "SUP_COBRAWIRE": ["SUP_COBRAWIRE", "CobraWire"],
    "SUP_NORDICSHELL": ["SUP_NORDICSHELL", "NordicShell"],
    "SUP_LUMINA": ["SUP_LUMINA", "LuminaDisplay"],
    "COMP_LIION_V3": ["COMP_LIION_V3", "Li-Ion Pack v3"],
    "COMP_BRUSHLESS_M9": ["COMP_BRUSHLESS_M9", "Brushless Fan Motor M9"],
    "COMP_COIL_H7": ["COMP_COIL_H7", "ThermoCoil H7"],
    "COMP_USB_CORD_C8": ["COMP_USB_CORD_C8", "Braided USB-C Harness C8", "USB-C Harness C8"],
    "COMP_HINGE_P4": ["COMP_HINGE_P4", "PolyCarbon Hinge P4"],
    "COMP_OLED_27B": ["COMP_OLED_27B", "OLED Panel 27B"],
    "WH_JKT": ["WH_JKT", "Jakarta Hub", "Jakarta"],
    "WH_SGP": ["WH_SGP", "Singapore Hub", "Singapore"],
    "WH_BER": ["WH_BER", "Berlin Hub", "Berlin"],
    "WH_RTM": ["WH_RTM", "Rotterdam Hub", "Rotterdam"],
    "WH_DAL": ["WH_DAL", "Dallas Hub", "Dallas"],
    "WH_TYO": ["WH_TYO", "Tokyo Hub", "Tokyo"],
    "LOT-B42": ["LOT-B42", "B42"],
    "LOT-M91": ["LOT-M91", "M91"],
    "LOT-H19": ["LOT-H19", "H19"],
    "LOT-C88": ["LOT-C88", "C88"],
    "LOT-P07": ["LOT-P07", "P07"],
}


def run_bq_json(sql: str) -> tuple[list[dict], float]:
    t0 = time.perf_counter()
    env = os.environ.copy()
    for p in [
        str(Path.home() / "google-cloud-sdk/bin"),
        "/opt/homebrew/share/google-cloud-sdk/bin",
        "/opt/homebrew/bin",
        "/usr/local/bin",
    ]:
        if Path(p).is_dir():
            env["PATH"] = f"{p}:{env.get('PATH', '')}"

    proc = subprocess.run(
        ["bq", "query", f"--location={REGION}", "--use_legacy_sql=false", "--format=json", "--max_rows=100"],
        input=sql,
        text=True,
        capture_output=True,
        env=env,
        check=False,
    )
    elapsed = round(time.perf_counter() - t0, 2)
    if proc.returncode != 0:
        raise RuntimeError(f"bq query failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}")
    stdout = proc.stdout.strip()
    if not stdout:
        return [], elapsed
    # Find JSON array start in case bq prints status text
    idx = stdout.find("[")
    if idx == -1:
        return [], elapsed
    return json.loads(stdout[idx:]), elapsed


def sql_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("'", "\\'")


def build_vector_only_sql(question: str) -> str:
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
    TABLE `{PROJECT_ID}.{DATASET_ID}.baseline_vector_chunks`,
    'embedding',
    TABLE query_embedding,
    top_k => 8,
    distance_type => 'COSINE'
  )
),
rag_context AS (
  SELECT
    COUNT(*) AS retrieved_items,
    STRING_AGG(CONCAT('[', doc_id, '] ', content), '\\n') AS context_block
  FROM top_chunks
)
SELECT
  retrieved_items,
  context_block,
  AI.GENERATE(
    CONCAT(
      'You are a Supply Chain Intelligence analyst. Answer the question using ONLY the retrieved context below. ',
      'Cite exact IDs, names, lot numbers, and exact unit totals if present. ',
      'If information needed to answer is missing, explicitly state what is missing.\\n\\n',
      'Question: {q}\\n\\nContext:\\n', context_block
    ),
    connection_id => '{PROJECT_ID}.{REGION}.{CONNECTION_ID}',
    endpoint => '{GEMINI_ENDPOINT}'
  ).result AS answer
FROM rag_context;
"""


def build_hybrid_graphrag_sql(question: str) -> str:
    q = sql_escape(question)
    return f"""
WITH RECURSIVE
anchor_nodes AS (
  SELECT base.node_id, 0 AS hop
  FROM VECTOR_SEARCH(
    TABLE `{PROJECT_ID}.{DATASET_ID}.gold_kg_nodes_embedded`,
    'embedding',
    (
      SELECT ml_generate_embedding_result AS q_vec
      FROM ML.GENERATE_EMBEDDING(
        MODEL `{PROJECT_ID}.{DATASET_ID}.text_embedding_model`,
        (SELECT '{q}' AS content),
        STRUCT(TRUE AS flatten_json_output, 'RETRIEVAL_QUERY' AS task_type)
      )
    ),
    top_k => 5,
    distance_type => 'COSINE'
  )
),
undirected_edges AS (
  SELECT src_id AS u, dst_id AS v, rel_type, metadata FROM `{PROJECT_ID}.{DATASET_ID}.gold_kg_edges`
  UNION ALL
  SELECT dst_id AS u, src_id AS v, CONCAT('REV_', rel_type) AS rel_type, metadata FROM `{PROJECT_ID}.{DATASET_ID}.gold_kg_edges`
),
graph_walk AS (
  SELECT node_id, hop FROM anchor_nodes
  UNION ALL
  SELECT
    e.v AS node_id,
    gw.hop + 1 AS hop
  FROM graph_walk gw
  JOIN undirected_edges e ON gw.node_id = e.u
  WHERE gw.hop < 2
    AND gw.node_id NOT LIKE 'WH_%'
),
unique_nodes AS (
  SELECT node_id, MIN(hop) AS min_hop
  FROM graph_walk
  GROUP BY node_id
),
node_context AS (
  SELECT
    COUNT(*) AS node_count,
    STRING_AGG(
      CONCAT('[Hop ', CAST(u.min_hop AS STRING), ' | ', n.node_type, ' | ', n.node_id, '] ', n.node_text),
      '\\n'
    ) AS nodes_text
  FROM unique_nodes u
  JOIN `{PROJECT_ID}.{DATASET_ID}.gold_kg_nodes` n
    ON u.node_id = n.node_id
),
edge_context AS (
  SELECT
    COUNT(*) AS edge_count,
    STRING_AGG(
      CONCAT(e.src_id, ' --[', e.rel_type, ' | ', e.metadata, ']--> ', e.dst_id),
      '\\n'
    ) AS edges_text
  FROM `{PROJECT_ID}.{DATASET_ID}.gold_kg_edges` e
  WHERE e.src_id IN (SELECT node_id FROM unique_nodes)
    AND e.dst_id IN (SELECT node_id FROM unique_nodes)
)
SELECT
  n.node_count,
  e.edge_count,
  CONCAT(n.nodes_text, '\\n--- EDGES ---\\n', IFNULL(e.edges_text, '')) AS context_block,
  AI.GENERATE(
    CONCAT(
      'You are a Supply Chain Intelligence analyst. Answer the question using ONLY the Knowledge Graph nodes and edges below. ',
      'Cite exact IDs (SUP_*, SKU_*, WH_*, LOT-*), warehouse names, and carefully sum exact unit totals when asked. ',
      'Note: Only include lots flagged as at_risk=true or matching the recalled lot number.\\n\\n',
      'Question: {q}\\n\\n',
      '--- KNOWLEDGE GRAPH NODES ---\\n', n.nodes_text, '\\n\\n',
      '--- KNOWLEDGE GRAPH EDGES ---\\n', IFNULL(e.edges_text, '')
    ),
    connection_id => '{PROJECT_ID}.{REGION}.{CONNECTION_ID}',
    endpoint => '{GEMINI_ENDPOINT}'
  ).result AS answer
FROM node_context n
CROSS JOIN edge_context e;
"""


def compute_entity_recall(text: str, expected_entities: list[str]) -> tuple[float, list[str], list[str]]:
    lower_text = (text or "").lower()
    matched, missed = [], []
    for ent in expected_entities:
        aliases = ENTITY_ALIASES.get(ent, [ent])
        if any(a.lower() in lower_text for a in aliases):
            matched.append(ent)
        else:
            missed.append(ent)
    recall = round((len(matched) / len(expected_entities)) * 100.0, 1) if expected_entities else 100.0
    return recall, matched, missed


def run_finops_audit() -> list[dict]:
    sql = f"""
SELECT
  FORMAT_TIMESTAMP('%Y-%m-%d %H:%M:%S', creation_time) AS ts_utc,
  job_id,
  statement_type,
  ROUND(TIMESTAMP_DIFF(end_time, start_time, MILLISECOND) / 1000.0, 2) AS duration_sec,
  ROUND(total_bytes_billed / POW(1024, 2), 2) AS mb_billed,
  total_slot_ms,
  ROUND((total_bytes_billed / POW(1024, 4)) * 6.25, 6) AS est_bq_ondemand_usd,
  LEFT(REGEXP_REPLACE(query, r'\\s+', ' '), 100) AS query_preview
FROM `region-{REGION}`.INFORMATION_SCHEMA.JOBS_BY_PROJECT
WHERE creation_time >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 6 HOUR)
  AND job_type = 'QUERY'
  AND state = 'DONE'
  AND error_result IS NULL
  AND query LIKE '%{DATASET_ID}%'
ORDER BY creation_time DESC
LIMIT 100;
"""
    rows, _ = run_bq_json(sql)
    return rows


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    questions = json.loads(QUESTIONS_PATH.read_text(encoding="utf-8"))

    detailed_results = []
    tier_stats: dict[str, dict[str, list[float]]] = {}

    print(f"Running 15-question benchmark on {PROJECT_ID}.{DATASET_ID} ({REGION})...")
    for item in questions:
        qid = item["id"]
        tier = item["tier"]
        qtext = item["question"]
        expected = item["expected_entities"]
        tier_stats.setdefault(tier, {"vec_recall": [], "graph_recall": [], "vec_sec": [], "graph_sec": []})

        # Approach A: Vector-Only RAG
        vec_rows, vec_sec = run_bq_json(build_vector_only_sql(qtext))
        vec_ans = vec_rows[0].get("answer", "") if vec_rows else ""
        vec_recall, vec_hit, vec_miss = compute_entity_recall(vec_ans, expected)

        # Approach B: Hybrid Vector + GraphRAG
        gr_rows, gr_sec = run_bq_json(build_hybrid_graphrag_sql(qtext))
        gr_ans = gr_rows[0].get("answer", "") if gr_rows else ""
        gr_nodes = int(gr_rows[0].get("node_count", 0)) if gr_rows else 0
        gr_edges = int(gr_rows[0].get("edge_count", 0)) if gr_rows else 0
        gr_recall, gr_hit, gr_miss = compute_entity_recall(gr_ans, expected)

        tier_stats[tier]["vec_recall"].append(vec_recall)
        tier_stats[tier]["graph_recall"].append(gr_recall)
        tier_stats[tier]["vec_sec"].append(vec_sec)
        tier_stats[tier]["graph_sec"].append(gr_sec)

        detailed_results.append({
            "id": qid,
            "tier": tier,
            "question": qtext,
            "expected_entities": expected,
            "ground_truth_summary": item["ground_truth_summary"],
            "vector_only": {
                "entity_recall_pct": vec_recall,
                "matched": vec_hit,
                "missed": vec_miss,
                "latency_sec": vec_sec,
                "answer": vec_ans,
            },
            "hybrid_graphrag": {
                "entity_recall_pct": gr_recall,
                "matched": gr_hit,
                "missed": gr_miss,
                "latency_sec": gr_sec,
                "graph_nodes_retrieved": gr_nodes,
                "graph_edges_retrieved": gr_edges,
                "answer": gr_ans,
            },
        })
        print(
            f"  [{qid}] {tier[:6]} | Vector-Only: {vec_recall:5.1f}% ({vec_sec:4.1f}s) "
            f"| Hybrid GraphRAG: {gr_recall:5.1f}% ({gr_sec:4.1f}s, {gr_nodes}n/{gr_edges}e)"
        )

    # Save full JSON results
    (RESULTS_DIR / "benchmark_detailed.json").write_text(
        json.dumps(detailed_results, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # Save CSV summary
    with (RESULTS_DIR / "benchmark_summary.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([
            "id", "tier", "vector_only_recall_pct", "hybrid_graphrag_recall_pct",
            "vector_only_sec", "hybrid_graphrag_sec", "graph_nodes", "graph_edges",
        ])
        for r in detailed_results:
            w.writerow([
                r["id"], r["tier"],
                r["vector_only"]["entity_recall_pct"],
                r["hybrid_graphrag"]["entity_recall_pct"],
                r["vector_only"]["latency_sec"],
                r["hybrid_graphrag"]["latency_sec"],
                r["hybrid_graphrag"]["graph_nodes_retrieved"],
                r["hybrid_graphrag"]["graph_edges_retrieved"],
            ])

    # Run FinOps audit
    print("\nPulling real FinOps telemetry from INFORMATION_SCHEMA.JOBS_BY_PROJECT...")
    finops_rows = run_finops_audit()
    (RESULTS_DIR / "finops_jobs.json").write_text(
        json.dumps(finops_rows, indent=2), encoding="utf-8"
    )

    total_mb = sum(float(r.get("mb_billed") or 0) for r in finops_rows)
    total_bq_usd = sum(float(r.get("est_bq_ondemand_usd") or 0) for r in finops_rows)
    total_slot_ms = sum(int(r.get("total_slot_ms") or 0) for r in finops_rows)

    # Build clean Markdown report
    lines = [
        "# Benchmark Results: Vector-Only RAG vs. Hybrid Vector + GraphRAG in BigQuery\n",
        "## 1. Score Summary by Question Complexity\n",
        "| Question Tier | Vector-Only Entity Recall | Hybrid GraphRAG Entity Recall | Avg Latency (Vector) | Avg Latency (Hybrid GraphRAG) |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    all_v, all_g, all_vs, all_gs = [], [], [], []
    for tier, st in tier_stats.items():
        avg_v = sum(st["vec_recall"]) / len(st["vec_recall"])
        avg_g = sum(st["graph_recall"]) / len(st["graph_recall"])
        avg_vs = sum(st["vec_sec"]) / len(st["vec_sec"])
        avg_gs = sum(st["graph_sec"]) / len(st["graph_sec"])
        all_v.extend(st["vec_recall"])
        all_g.extend(st["graph_recall"])
        all_vs.extend(st["vec_sec"])
        all_gs.extend(st["graph_sec"])
        lines.append(f"| **{tier}** | **{avg_v:.1f}%** | **{avg_g:.1f}%** | {avg_vs:.2f}s | {avg_gs:.2f}s |")

    lines.append(
        f"| **OVERALL (15 Questions)** | **{sum(all_v)/len(all_v):.1f}%** | **{sum(all_g)/len(all_g):.1f}%** "
        f"| {sum(all_vs)/len(all_vs):.2f}s | {sum(all_gs)/len(all_gs):.2f}s |"
    )

    lines.extend([
        "\n## 2. Real FinOps Telemetry (`INFORMATION_SCHEMA.JOBS_BY_PROJECT`)\n",
        f"- **Total Successful BigQuery Jobs Audited (last 6h):** {len(finops_rows)}",
        f"- **Total Data Billed:** {total_mb:.2f} MB (covered 100% by BigQuery's 1 TB/month Free Tier)",
        f"- **Equivalent BigQuery On-Demand Cost (if outside Free Tier):** ${total_bq_usd:.6f} USD",
        f"- **Total Slot-ms Consumed:** {total_slot_ms:,} ms",
        "- **Estimated Vertex AI Pay-Per-Call Spend (120 reviews + 10 PDFs + 397 embeddings + 30 eval answers on Gemini 2.5 Flash):** ~$0.05 – $0.15 USD total ($0.00/hr when idle)\n",
        "## 3. Per-Question Breakdown\n",
        "| ID | Tier | Vector-Only | Hybrid GraphRAG | Vector Missed | GraphRAG Missed |",
        "| :--- | :--- | :---: | :---: | :--- | :--- |",
    ])
    for r in detailed_results:
        lines.append(
            f"| {r['id']} | {r['tier'].split(':')[0]} | {r['vector_only']['entity_recall_pct']:.1f}% "
            f"| {r['hybrid_graphrag']['entity_recall_pct']:.1f}% "
            f"| {', '.join(r['vector_only']['missed']) or 'None'} "
            f"| {', '.join(r['hybrid_graphrag']['missed']) or 'None'} |"
        )

    report_md = "\n".join(lines) + "\n"
    (RESULTS_DIR / "BENCHMARK_REPORT.md").write_text(report_md, encoding="utf-8")

    print("\n" + "=" * 72)
    print(report_md)
    print("=" * 72)
    print(f"Saved full results to: {RESULTS_DIR}")


if __name__ == "__main__":
    main()

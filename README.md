# Serverless Knowledge Graph & Hybrid GraphRAG on BigQuery + BigLake Iceberg

A reproducible, **100% serverless Google Cloud** experiment exploring how far **BigQuery + BigLake (Managed Apache Iceberg + Object Tables) + Vertex AI** can go in answering multi-hop supply chain questions across structured tables, messy customer reviews, and raw GCS PDFs — purely in SQL, with zero external Vector DB or Graph DB clusters to manage.

![15-Question Benchmark Results](assets/benchmark_chart.png)

---

## Dataset Disclaimer & Quick Glossary (Start Here!)

> **Zero PII / 100% Synthetic Data:** All suppliers (*VoltCore*, *AeroSeal*, etc.), SKUs, warehouses, 300 customer reviews, and 10 Supplier QA PDFs in [`data/generated/`](data/generated/) are **100% fictional synthetic data** generated deterministically (`seed=42`) via [`data/generate_ecommerce_data.py`](data/generate_ecommerce_data.py). No real company or customer PII is included.

New to any of the terms in this repo?
* **Bronze / Silver / Gold:** Standard Medallion Data Warehouse layers — **Bronze** (raw tables & PDFs), **Silver** (AI-extracted structured columns via `AI.GENERATE_TABLE`), **Gold** (final Knowledge Graph + vector embeddings).
* **`gold_kg_nodes` & `gold_kg_edges`:** A Knowledge Graph modeled as two BigQuery tables — **Nodes** = business entities (*Supplier, Product, Component, Warehouse, PDF Incident, Customer Defect*); **Edges** = relationships connecting them (`From -> Relationship -> To`, e.g., `SKU_SMARTVAC_X2 --[STOCKED_AT]--> WH_JKT`).
* **BigLake Managed Apache Iceberg:** Open Parquet/Iceberg tables stored in your GCS bucket and managed directly by BigQuery SQL (zero vendor lock-in).
* **BigLake Object Table:** A BigQuery table pointing directly to raw unstructured files (our 10 Supplier QA PDFs) in GCS so Gemini can read them natively via SQL.
* **Vector-Only RAG vs. Hybrid Vector + GraphRAG:** Vector-Only uses embeddings (`VECTOR_SEARCH`) alone to retrieve similar text chunks. Hybrid GraphRAG uses embeddings to locate starting **Nodes**, then walks **Edges** (`WITH RECURSIVE`) in SQL to collect connected suppliers, SKUs, and live warehouse stock.

---

## Live Benchmark Results (All 15 Questions Measured on `us-central1`)

| Question Tier | Vector-Only (Docs: 310 rows) | Fair Vector-Only (ALL 446 rows) | Hybrid Vector + GraphRAG (BigLake Iceberg) |
| :--- | :---: | :---: | :---: |
| **Tier 1: Single-Hop (5 Qs)** | **83.3%** | 70.0% | 73.3% |
| **Tier 2: Two-Hop Relational (5 Qs)** | **80.0%** | 60.0% | 73.3% |
| **Tier 3: Three-Hop Supply Chain (5 Qs)** | 22.0% | 64.0% | **100.0% (5/5)** |
| **OVERALL (All 15 Questions)** | **61.8%** *(4.78s)* | **64.7%** *(5.59s)* | **82.2%** *(6.51s)* |

* Full per-question answers and telemetry: [`eval/results/BENCHMARK_REPORT.md`](eval/results/BENCHMARK_REPORT.md), [`eval/results/benchmark_detailed.json`](eval/results/benchmark_detailed.json), and [`eval/results/all_tables_vector_results.json`](eval/results/all_tables_vector_results.json).

---

## Quick Start (Run End-to-End on Your Own GCP Project)

### Prerequisites
* Google Cloud CLI (`gcloud` + `bq`) authenticated (`gcloud auth login`)
* Python 3.10+ (zero external `pip` dependencies required)

### 1. Set Your Environment Variables
```bash
export PROJECT_ID="your-gcp-project-id"
export REGION="us-central1"
export BUCKET_NAME="${PROJECT_ID}-bq-kg-lakehouse"
export DATASET_ID="supply_chain_kg"
export CONNECTION_ID="biglake_ai_conn"
```

### 2. Provision Serverless GCP Resources & Remote Models
```bash
bash infra/setup_gcp.sh

# Register remote Vertex AI models (gemini-2.5-flash + gemini-embedding-001)
sed -e "s|\${PROJECT_ID}|${PROJECT_ID}|g" \
    -e "s|\${REGION}|${REGION}|g" \
    -e "s|\${DATASET_ID}|${DATASET_ID}|g" \
    -e "s|\${CONNECTION_ID}|${CONNECTION_ID}|g" \
    sql/01_setup_models.sql | bq query --location="${REGION}" --use_legacy_sql=false
```

### 3. Load Bronze Layer (BigLake Managed Apache Iceberg + Object Table)
```bash
# Optional: regenerate the deterministic CSVs & 10 PDFs
python3 data/generate_ecommerce_data.py

bash scripts/load_bronze.sh
```

### 4. Build Silver AI Extractions, Gold Knowledge Graph & Embeddings
```bash
bash scripts/build_silver_gold.sh
```

### 5. Run the 15-Question Benchmark
```bash
# Vector-Only (Docs: 310 rows) vs. Hybrid Vector + GraphRAG
python3 eval/run_benchmark.py

# All-Tables Vector-Only baseline (all 446 warehouse rows embedded)
python3 eval/run_all_tables_vector_benchmark.py
```

---

## Repository Structure

```text
.
├── README.md
├── assets/
│   └── benchmark_chart.png              # Verified 15-question benchmark visualization
├── infra/
│   └── setup_gcp.sh                     # Serverless GCP setup (APIs, GCS, BQ dataset, Cloud Resource Connection)
├── data/
│   ├── generate_ecommerce_data.py       # Zero-dependency synthetic supply chain CSV + 10 PDF generator
│   └── generated/                       # Deterministic CSVs + 10 1-page Supplier QA PDFs (Zero PII)
├── scripts/
│   ├── load_bronze.sh                   # Upload raw data to GCS + load BigLake Iceberg & Object Table
│   └── build_silver_gold.sh             # Run Silver AI extraction -> Gold Knowledge Graph -> 3072d Embeddings
├── sql/
│   ├── 01_setup_models.sql              # Remote Vertex AI Gemini 2.5 Flash & gemini-embedding-001 pointers
│   ├── 02_bronze_biglake_iceberg.sql    # BigLake Managed Apache Iceberg tables + BigLake Object Table
│   ├── 03_silver_ai_extraction.sql      # AI.GENERATE_TABLE structured extraction over reviews + GCS PDFs
│   ├── 04_gold_knowledge_graph.sql      # gold_kg_nodes (Native BQ) + gold_kg_edges (BigLake Iceberg)
│   ├── 05_vector_embeddings.sql         # ML.GENERATE_EMBEDDING for Graph nodes & Vector-Only baseline
│   └── 06_experiment_rag_vs_graphrag.sql# Side-by-side Vector-Only vs. Hybrid GraphRAG SQL queries
└── eval/
    ├── questions_ground_truth.json          # 15 ground-truth questions across 1-hop, 2-hop, and 3-hop tiers
    ├── run_benchmark.py                     # 15-question Vector-Only (Docs) vs. Hybrid GraphRAG runner
    ├── run_all_tables_vector_benchmark.py   # 15-question All-Tables Vector-Only baseline runner (446 rows)
    └── results/                             # Raw JSON/CSV benchmark evidence & report
```

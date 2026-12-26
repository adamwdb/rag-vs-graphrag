# Benchmark Results: Vector-Only RAG vs. Hybrid Vector + GraphRAG in BigQuery

## 1. Score Summary by Question Complexity

| Question Tier | Vector-Only Entity Recall | Hybrid GraphRAG Entity Recall | Avg Latency (Vector) | Avg Latency (Hybrid GraphRAG) |
| :--- | :---: | :---: | :---: | :---: |
| **Tier 1: Single-Hop** | **83.3%** | **73.3%** | 4.77s | 5.91s |
| **Tier 2: Two-Hop Relational** | **80.0%** | **73.3%** | 4.96s | 6.51s |
| **Tier 3: Three-Hop Supply Chain Impact** | **22.0%** | **100.0%** | 4.61s | 7.10s |
| **OVERALL (15 Questions)** | **61.8%** | **82.2%** | 4.78s | 6.51s |

## 2. Architecture Execution Profile

- **100% Serverless Google Cloud Stack:** BigQuery (SQL compute + AI) + BigLake Managed Apache Iceberg + BigLake Object Tables + Vertex AI (`gemini-2.5-flash` & `gemini-embedding-001`).
- **Zero Infrastructure Management:** No VMs, no external Vector DB, no dedicated Graph DB clusters to provision or maintain.

## 3. Per-Question Breakdown

| ID | Tier | Vector-Only | Hybrid GraphRAG | Vector Missed | GraphRAG Missed |
| :--- | :--- | :---: | :---: | :--- | :--- |
| Q01 | Tier 1 | 100.0% | 100.0% | None | None |
| Q02 | Tier 1 | 66.7% | 66.7% | COMP_HINGE_P4 | COMP_HINGE_P4 |
| Q03 | Tier 1 | 100.0% | 100.0% | None | None |
| Q04 | Tier 1 | 100.0% | 0.0% | None | SUP_AEROSEAL, COMP_BRUSHLESS_M9, LOT-M91 |
| Q05 | Tier 1 | 50.0% | 100.0% | COMP_OLED_27B | None |
| Q06 | Tier 2 | 100.0% | 33.3% | None | COMP_LIION_V3, LOT-B42 |
| Q07 | Tier 2 | 66.7% | 100.0% | LOT-H19 | None |
| Q08 | Tier 2 | 66.7% | 100.0% | SKU_AIRPURE_PRO | None |
| Q09 | Tier 2 | 100.0% | 100.0% | None | None |
| Q10 | Tier 2 | 66.7% | 33.3% | COMP_HINGE_P4 | COMP_HINGE_P4, LOT-P07 |
| Q11 | Tier 3 | 0.0% | 100.0% | WH_JKT, WH_SGP, WH_BER, WH_RTM, SKU_SMARTVAC_X2, SKU_POWERBANK_PRO | None |
| Q12 | Tier 3 | 50.0% | 100.0% | SKU_FASTCHARGE_100, SKU_DOCKPRO | None |
| Q13 | Tier 3 | 20.0% | 100.0% | WH_TYO, WH_SGP, SKU_AIRPURE_PRO, SKU_DESKFAN_Q | None |
| Q14 | Tier 3 | 0.0% | 100.0% | WH_BER, WH_RTM, SKU_BREWMASTER, SKU_SMARTKETTLE | None |
| Q15 | Tier 3 | 40.0% | 100.0% | WH_JKT, WH_BER, WH_SGP | None |

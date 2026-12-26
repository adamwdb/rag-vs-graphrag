-- ==============================================================================
-- 06_experiment_rag_vs_graphrag.sql
-- Side-by-side SQL templates for our single focused experiment:
--   Approach A: Vector-Only RAG (VECTOR_SEARCH on raw reviews + PDF chunks)
--   Approach B: Hybrid Vector + GraphRAG (VECTOR_SEARCH -> WITH RECURSIVE over
--               BigLake Iceberg gold_kg_edges -> AI.GENERATE)
-- ==============================================================================

-- ------------------------------------------------------------------------------
-- APPROACH A: Vector-Only RAG (Semantic Search Only)
-- ------------------------------------------------------------------------------
DECLARE user_question STRING DEFAULT
  'If Factory Lot LOT-B42 from VoltCore is recalled due to thermal overheating, which warehouses hold affected inventory and how many total units are at risk?';

WITH query_embedding AS (
  SELECT ml_generate_embedding_result AS q_vec
  FROM ML.GENERATE_EMBEDDING(
    MODEL `${PROJECT_ID}.${DATASET_ID}.text_embedding_model`,
    (SELECT user_question AS content),
    STRUCT(TRUE AS flatten_json_output, 'RETRIEVAL_QUERY' AS task_type)
  )
),
top_chunks AS (
  SELECT
    base.doc_id,
    base.doc_type,
    base.content,
    distance
  FROM VECTOR_SEARCH(
    TABLE `${PROJECT_ID}.${DATASET_ID}.baseline_vector_chunks`,
    'embedding',
    TABLE query_embedding,
    top_k => 8,
    distance_type => 'COSINE'
  )
),
rag_context AS (
  SELECT STRING_AGG(CONCAT('[', doc_id, '] ', content), '\n') AS context_block
  FROM top_chunks
)
SELECT
  'VECTOR_ONLY_RAG' AS approach,
  AI.GENERATE(
    CONCAT(
      'Answer the supply chain question using ONLY the retrieved context below. ',
      'If information is missing, explicitly state what is missing.\n\n',
      'Question: ', user_question, '\n\nContext:\n', context_block
    ),
    connection_id => '${PROJECT_ID}.${REGION}.${CONNECTION_ID}',
    endpoint => 'gemini-2.5-flash'
  ).result AS answer
FROM rag_context;


-- ------------------------------------------------------------------------------
-- APPROACH B: Hybrid Vector + GraphRAG (VECTOR_SEARCH + Multi-Hop SQL Traversal)
-- Joins Native BigQuery gold_kg_nodes_embedded with BigLake Iceberg gold_kg_edges!
-- ------------------------------------------------------------------------------
WITH RECURSIVE
-- Step 1: Semantic anchor discovery via VECTOR_SEARCH
-- Note: Inside WITH RECURSIVE, pass the query embedding as an inline subquery
-- rather than `TABLE cte_name` to avoid BigQuery's recursive CTE table lookup error.
anchor_nodes AS (
  SELECT
    base.node_id,
    0 AS hop
  FROM VECTOR_SEARCH(
    TABLE `${PROJECT_ID}.${DATASET_ID}.gold_kg_nodes_embedded`,
    'embedding',
    (
      SELECT ml_generate_embedding_result AS q_vec
      FROM ML.GENERATE_EMBEDDING(
        MODEL `${PROJECT_ID}.${DATASET_ID}.text_embedding_model`,
        (SELECT user_question AS content),
        STRUCT(TRUE AS flatten_json_output, 'RETRIEVAL_QUERY' AS task_type)
      )
    ),
    top_k => 5,
    distance_type => 'COSINE'
  )
),
-- Step 2: Undirected edges view over BigLake Managed Iceberg table
undirected_edges AS (
  SELECT src_id AS u, dst_id AS v, rel_type, metadata FROM `${PROJECT_ID}.${DATASET_ID}.gold_kg_edges`
  UNION ALL
  SELECT dst_id AS u, src_id AS v, CONCAT('REV_', rel_type) AS rel_type, metadata FROM `${PROJECT_ID}.${DATASET_ID}.gold_kg_edges`
),
-- Step 3: Multi-hop Graph Expansion (up to 3 hops with Hub Pruning!)
-- Hub Pruning best practice: stop expanding outward once we reach leaf/hub
-- nodes (WAREHOUSE) so traversal stays laser-focused instead of bouncing
-- through a warehouse into unrelated products.
graph_walk AS (
  SELECT node_id, hop FROM anchor_nodes
  UNION ALL
  SELECT
    e.v AS node_id,
    gw.hop + 1 AS hop
  FROM graph_walk gw
  JOIN undirected_edges e ON gw.node_id = e.u
  WHERE gw.hop < 3
    AND gw.node_id NOT LIKE 'WH_%'
),
unique_nodes AS (
  SELECT node_id, MIN(hop) AS min_hop
  FROM graph_walk
  GROUP BY node_id
),
node_context AS (
  SELECT
    STRING_AGG(
      CONCAT('[Hop ', CAST(u.min_hop AS STRING), ' | ', n.node_type, ' | ', n.node_id, '] ', n.node_text),
      '\n'
    ) AS nodes_text
  FROM unique_nodes u
  JOIN `${PROJECT_ID}.${DATASET_ID}.gold_kg_nodes` n
    ON u.node_id = n.node_id
),
edge_context AS (
  SELECT
    STRING_AGG(
      CONCAT(e.src_id, ' --[', e.rel_type, ' | ', e.metadata, ']--> ', e.dst_id),
      '\n'
    ) AS edges_text
  FROM `${PROJECT_ID}.${DATASET_ID}.gold_kg_edges` e
  WHERE e.src_id IN (SELECT node_id FROM unique_nodes)
    AND e.dst_id IN (SELECT node_id FROM unique_nodes)
)
SELECT
  'HYBRID_VECTOR_GRAPHRAG' AS approach,
  AI.GENERATE(
    CONCAT(
      'You are a Supply Chain Intelligence analyst. Answer the question using ONLY ',
      'the Knowledge Graph nodes and relationships below. Cite exact IDs, lot numbers, ',
      'warehouse names, and calculate exact unit totals when asked.\n\n',
      'Question: ', user_question, '\n\n',
      '--- KNOWLEDGE GRAPH NODES ---\n', n.nodes_text, '\n\n',
      '--- KNOWLEDGE GRAPH EDGES ---\n', e.edges_text
    ),
    connection_id => '${PROJECT_ID}.${REGION}.${CONNECTION_ID}',
    endpoint => 'gemini-2.5-flash'
  ).result AS answer
FROM node_context n
CROSS JOIN edge_context e;

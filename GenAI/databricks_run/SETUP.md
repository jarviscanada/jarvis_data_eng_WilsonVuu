# Databricks run (Free Edition): setup checklist

Goal: rebuild nb02 (retrieval) + nb03 (RAG) on Databricks with Delta, Vector Search, Foundation Model APIs and MLflow,
then compare with the local run (Qwen3 + Chroma + LM Studio) on the same 30 test questions.
Local project stays the main copy. Hugging Face is blocked on Free Edition -> hosted models only.

## Folder
- `notebooks/` -> ready to import into Databricks: `1.Data_Ingestion`, `2.Vector_Search`, `3.RAG` (run in that order)
- `upload/` -> files to upload to a Unity Catalog Volume
  - `chunks.parquet` (5,153 chunks) -> becomes the Delta table / Vector Search source
  - `filing_index.csv` -> bank_name per bank (needed for the context line)
  - `test_questions.csv` -> frozen test set (do not edit)
  - `retrieval_log.csv`, `rag_answers_v2.csv`, `prompt_answers_final.jsonl` -> local results, for the comparisons (db02 search, db03 answers)
- `reference_code/` -> local code to port (copies, not changed)
  - `retrieval_local.py` -> copy of `src/retrieval.py`
  - `nb03_local_code.py` -> all nb03 code cells
  - `embedding_text_nb02.py` -> the context line function from nb02

## 0. In the workspace UI (once)
- [x] Embedding endpoint: `databricks-qwen3-embedding-0-6b` (same model as local -> fair comparison; backup `databricks-gte-large-en`)
- [x] Chat endpoint: `databricks-qwen3-next-80b-a3b-instruct`; backup Meta Llama 3.3 70B Instruct
- Workspace URL: `https://dbc-b19af08b-947a.cloud.databricks.com`
- [x] Catalog `bank_rag`, schema `default` (done)
- [x] Volume `bank_rag.default.filings` -> the 20 PDFs (done, source record only)
- [x] Second Volume `bank_rag.default.processed` -> upload everything in `upload/` (path: `/Volumes/bank_rag/default/processed/`)
- [x] Vector Search (AI Search) endpoint `bank_rag_vs`, Standard, ONLINE (done)

## 1. Notebook db01: Volume -> Delta  (exam: data prep, Unity Catalog Delta tables)
- [ ] read `chunks.parquet` + `filing_index.csv` from the Volume
- [ ] add `bank_name`, then `embedding_text` (port `embedding_text_nb02.py`) -> same context line as local = fair comparison
- [ ] write Delta table `bank_rag.default.chunks` (primary key `chunk_id`)
- [ ] turn on Change Data Feed (needed for Delta Sync)
- [ ] write `bank_rag.default.test_questions`

## 2. Notebook db02: Vector Search + retrieval eval  (exam: create/query a Vector Search index, retrieval metrics)
- [ ] create Delta Sync index on `bank_rag.default.chunks`, embedding source column `embedding_text`, hosted embedding endpoint
- [ ] keep metadata columns for filters: bank, fiscal_year, doc_type, section, parent_heading, page_start, page_end, heading
- [ ] port from `retrieval_local.py`:
  - copy as is: `BANK_ALIASES`, `SECTION_ALIASES`, `find_banks`, `find_years`, `find_sections`, `expand_bank_names`
  - rewrite: `field_condition` / `question_filter` -> Vector Search filter dict (e.g. `{"bank": "BNS", "fiscal_year": 2025}`)
  - rewrite: `search_top_k` / `retrieve_chunks` -> `index.similarity_search(...)`, return the SAME table columns
  - drop: `load_retriever`, `embed_query` (Databricks embeds the question)
- [ ] run 30 questions x (top-k, top-k + filter) -> hit@3 / mrr@3 / precision@3 (port nb02 metric code)
- [ ] compare with `retrieval_log.csv` (local Qwen3 holdout top-k + filter: 0.95 / 0.89 / 0.63)

## 3. Notebook 3.RAG: RAG + MLflow  (exam: prompts, chains, MLflow tracing, prompt versioning)
- Dec 1: built as a port of the local FINAL system (src/final_rag.py, nb06 b2), not nb03 v2 -> llm search plan + hybrid filter + few-shot prompt + code checks; prompt sha1 checked = local; outputs Delta `rag_answers_final`, Volume `rag_answers_db.csv` + `rag_compare_local_vs_db.csv`
- [ ] port from `nb03_local_code.py`:
  - copy as is: `page_label`, `citation`, `source_header`, `build_context`, `SYSTEM_PROMPT`, `NOT_FOUND`,
    `build_user_prompt`, `cited_numbers`, `source_label`, `readable_answer`, `answer_question`, `quick_verdict`, trap tests, run-all-30
  - change: `ask_llm` -> `OpenAI(base_url=f"{workspace_url}/serving-endpoints", api_key=token)` + chat endpoint name; drop think-mode bits
  - change: `count_tokens` -> drop, or estimate chars / 4 (Qwen3 tokenizer not available)
- [ ] MLflow: `mlflow.openai.autolog()` (tracing), one run per prompt version (params: endpoint, temperature, top_k, prompt_version; metrics: quick_verdict pass rate)
- [ ] register `SYSTEM_PROMPT` in the MLflow Prompt Registry (prompt version control)
- [ ] save answers to Delta + csv -> manual check like `rag_review_v2.csv` (local: 25/30 answers, 29/30 citations correct)

## Later (exam topics still open)
- [ ] wrap `answer_question` as an MLflow pyfunc / agent -> register to Unity Catalog
- [ ] input guardrail (off-topic / prompt injection)
- [ ] mlflow.genai evaluate with judges (nb06 plan)

## Watch out
- daily compute quota -> if hit, compute is off until the next day (data is kept)
- don't re-run Docling or local embeddings here (CPU only)
- account can be deleted after long inactivity -> keep the local project as the main copy

# Canadian Bank Annual Report Research Agent (Module 4 capstone)

RAG system + agent that answers compliance questions about the Big Five Canadian banks' filings (RBC, TD, BMO, Scotiabank, CIBC; Annual Reports + Annual Information Forms, fiscal 2024 and 2025), with a citation after every fact.
- Everything runs on a laptop for $0 -> local embedding model (Qwen3-Embedding-0.6B), local LLM (Qwen2.5-7B-Instruct in LM Studio), local judge (Qwen2.5-7B, optional bigger judge Gemma 3 12B)
- Results and recommendation -> `reports/executive_summary.md`; how it works -> `reports/system_documentation.md`; all scores -> `reports/evaluation_report.md`

## Project structure
```
GenAI/
  data/
    raw/            <- 20 PDFs, named BANK_TYPE_YEAR.pdf (e.g. RBC_AR_2025.pdf, TD_AIF_2024.pdf)
    processed/      <- parsed elements, chunks.parquet (5,153 chunks), filing_index.csv, chunk_segments.csv
    test_set/       <- test_questions.csv (30 frozen questions + answer key)
  demos/            <- instructor demo scripts + project brief (reference only)
  notebooks/
    01_data_ingestion.ipynb              <- PDF parsing (Docling), cleanup, labels, chunking, filing index, token analysis
    02_embedding_vectordb.ipynb          <- MiniLM vs Qwen3 embeddings, ChromaDB, top-k vs MMR, filters, precision@3
    03_rag_pipeline.ipynb                <- RAG pipeline + prompt v2, 30 questions checked by hand
    03b_rag_pipeline_langchain.ipynb     <- same pipeline in LangChain (comparison)
    04_prompt_optimization.ipynb         <- zero-shot / few-shot / CoT / JSON, query rewriting, hybrid filter, edge cases
    05_agentic_workflow.ipynb            <- 4 tools, ReAct agent in plain Python (v1 -> v2), traces, cost
    05b_agentic_workflow_langchain.ipynb <- same agent with LangChain create_agent (comparison)
    06_evaluation.ipynb                  <- LLM judge, hallucinations, cost per query, MLflow, master comparison
  src/              <- shared code: retrieval.py, rag.py, final_rag.py, segments.py, tools.py, agent.py, agent_loop.py
  models/           <- embeddings (.npy) + ChromaDB collection (models/chroma/, not in git: rebuild with nb02)
  reports/          <- the 3 written reports (executive_summary.md, system_documentation.md, evaluation_report.md)
    figures/          <- all charts (nb01, nb02, nb06)
    nb02_retrieval/   <- embedding comparison, retrieval log, manual retrieval review
    nb03_rag/         <- nb03 answers + hand labels + accuracy, 03b LangChain answers
    nb04_prompts/     <- answers per prompt version, labels, search plans, query rewriting, edge cases
    nb05_agent/       <- agent runs, traces (full audit trail) and labels: v1, v2, LangChain
    nb06_evaluation/  <- judge scores, hand labels, hallucinations, cost per query, master comparison
  databricks_run/   <- side experiment (same pipeline on Databricks), not part of the graded run
  archive/          <- old notebook / report backups and unused files, not needed to reproduce anything
  mlflow.db         <- MLflow runs from nb06 (created when nb06 runs)
```

## 1. Install
- Python 3.14 (any 3.11+ should work), a Mac with 16 GB RAM (uses `mps`), ~15 GB free disk for models
```bash
cd GenAI
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```
- Notebooks also `%pip install` what they need in their first cell
- If `mlflow` doesn't install on your Python version -> everything in nb06 still runs, only section 12 (MLflow) is skipped

## 2. Data
- Download the 2024 and 2025 Annual Report and Annual Information Form of each bank (20 PDFs) from the banks' investor relations sites (or SEDAR+)
- Save them in `data/raw/` named `BANK_TYPE_YEAR.pdf` -> BANK = RBC, TD, BMO, BNS, CIBC; TYPE = AR or AIF; YEAR = fiscal year (ends October 31)
- nb01 checks the names and skips anything that doesn't match

## 3. LM Studio (local LLM server)
- Install LM Studio -> download **qwen2.5-7b-instruct-1m** (answers + judge; optional bigger judge: google/gemma-3-12b)
- Developer tab -> start the server on `http://localhost:1234`
- Load the model with **context length 16384** (type it in; LM Studio resets it when a model is reloaded -> long prompts then fail with error 400)
- Keep only one model loaded and close other notebooks' kernels before LLM runs (16 GB RAM)
- If the identifier differs on your machine -> change `LLM_MODEL` in `src/rag.py` / `JUDGE_MODEL` in nb06 section 1

## 4. Run order
Run every notebook from the `notebooks/` folder, top to bottom. Saved answers are reused, so re-runs are fast unless a switch says "rerun".

| Notebook | Needs | Time (M-series Mac) |
|---|---|---|
| 01 data ingestion | PDFs | long (Docling parses ~3,000 pages) |
| 02 embeddings + ChromaDB | 01 | ~30 min (Qwen3 embeds 5,153 chunks in ~26 min) |
| 03 RAG pipeline | 02, Qwen 7B | ~5-8 min |
| 03b LangChain RAG (optional) | 02, Qwen 7B | ~10 min |
| 04 prompt optimization | 03, Qwen 7B | ~40 min first run |
| 05 agent | 02, Qwen 7B | ~15 min (v1 + v2, 11 questions) |
| 05b LangChain agent (optional) | 05, Qwen 7B | ~5 min |
| 06 evaluation, run 1 | 04, 05, Qwen 7B | ~30 min (sections 1-5) |
| 06 evaluation, run 2 | Qwen 7B (as judge) | ~35-45 min (sections 1-12) |

**Notebook 06 in two runs**
- Run 1 -> `STAGE = "answers"`, run sections 1-5 -> config b (MMR) and the agent on all 30 questions
- Run 2 -> `STAGE = "judge"`, Restart + Run All -> judge, hallucinations, cost, master table, MLflow
- Judge = Qwen 7B itself (free, fits 16 GB; self-judging bias noted). Bigger judge -> set `JUDGE_MODEL = "google/gemma-3-12b"` in section 1, load it with context 16384, re-run; section 7c then measures Qwen's self-judging bias
- `STAGE = "report"` -> no model calls, rebuilds every table from saved files
- MLflow UI -> `mlflow ui --backend-store-uri sqlite:///mlflow.db` in the project folder, then open http://127.0.0.1:5000

## 5. Main outputs
- `reports/executive_summary.md`, `system_documentation.md`, `evaluation_report.md` -> written deliverables
- `reports/nb03_rag/` -> `rag_answers_v2.*`, `rag_review_v2.csv` (nb03 answers + hand labels)
- `reports/nb04_prompts/` -> `prompt_answers_*.jsonl`, `rag_review_prompts.csv`, `edge_cases.csv`
- `reports/nb05_agent/` -> `agent_runs*.jsonl`, `agent_traces*.jsonl`, `agent_review*.csv` (nb05 / 05b, full audit trail per step)
- `reports/nb06_evaluation/` -> `judge_scores.*`, `hallucinations.csv`, `cost_per_query.csv`, `master_comparison.csv`; charts in `reports/figures/`

## Notes
- Temperature 0 + seed 42 everywhere, but local runs aren't perfectly repeatable (long answers can change wording)
- Hand labels come from one reviewer per answer (nb04-06 labels by Claude, marked `labelled_by`) -> to be spot-checked
- `databricks_run/` -> side experiment (Nov 25): the same pipeline on Databricks, not part of the graded run

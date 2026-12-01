# System documentation: Bank Filings Research Assistant
*For the model review committee · December 1, 2026 · code in `src/`, notebooks 01-06*

## 1. Purpose and scope
- Answers compliance analysts' questions about the Big Five Canadian banks' filings, with a page citation after every fact
- Scope -> RBC, TD, BMO, Scotiabank (BNS), CIBC · Annual Report + Annual Information Form (AIF) · fiscal 2024 and 2025 -> 20 PDFs, 2,638 pages
- Use -> first-pass lookup tool; an analyst checks the cited page before relying on an answer. Not for unsupervised decisions
- Runs fully locally (16 GB Mac): no filing text or question leaves the machine, $0 per query

## 2. Architecture

```
                      OFFLINE (once per new filing)
  20 PDFs ──> Docling parse ──> cleanup (6 rules) ──> labels ──> chunking ──> Qwen3-Embedding-0.6B ──> ChromaDB
  data/raw    nb01              nb01                  section,    5,153 chunks   1,024-dim vectors       models/chroma/
                                                      risk cat.,  + metadata     (nb02)                  filing_chunks_qwen3
                                                      parent heading

                      ONLINE (per question)
                       ┌─────────────────────── RAG pipeline (b2, recommended) ───────────────────────┐
  question ──> search  │ 1. LLM search plan (JSON: query, banks, years, top_risks, section)           │
               plan    │ 2. hybrid filter = regex bank/year  +  plan  ──> where-filter (fallback: none)│
                       │ 3. top-5 dense search in ChromaDB (cosine)                                   │
                       │ 4. Qwen2.5-7B: v2 rules + few-shot examples + 5 numbered sources [S1]-[S5]   │
                       │ 5. code: out-of-scope check, citations -> page labels, JSON {answer, sources,│
                       │    confidence, caveats}, uncited lines, numbers not in the sources           │
                       └──────────────────────────────────────────────────────────────────────────────┘
                       ┌─────────────────────── Agent (c, not recommended yet) ───────────────────────┐
                       │ Qwen2.5-7B ReAct loop (≤ 8 steps) with 4 tools via function calling:         │
                       │ get_filing_list · search_filings · get_section · compare_sections            │
                       │ guards: steps left, repeat-call block, 12k-token forced answer,              │
                       │ citation check + 1 retry, clean final answer; full trace logged per step      │
                       └──────────────────────────────────────────────────────────────────────────────┘
  LM Studio (localhost:1234, OpenAI-compatible API) serves the LLM · evaluation: nb06 + MLflow (mlflow.db)
```

## 3. Data pipeline (nb01)
- **Input** -> PDFs named `BANK_TYPE_YEAR.pdf` in `data/raw/` (from the banks' investor-relations sites)
- **Parsing** -> Docling -> 39,766 elements (headings, text, tables as markdown) with page numbers
- **Cleanup** -> merge duplicated table columns, fix escaped characters, drop contents / page-reference tables, forward-looking boilerplate and stray page numbers, turn false headings (`138%`) back into text
- **Labels** (rule-based, become metadata) -> `section` (12 values: MD&A, Risk Management, Capital Management, Notes, ...), `risk_category` (credit, market, liquidity, capital, climate, ...), `parent_heading` (rebuilds the link to "Top and emerging risks", because Docling headings have no levels)
- **Chunking** -> by heading and section, not by page
  - target 500-1,000 tokens, long text split near 800 at sentence boundaries with 100-200 tokens of overlap
  - every table is its own chunk; tables over 1,500 tokens split between rows, header repeated
  - each chunk starts with its `## heading`
- **Result** -> `data/processed/chunks.parquet`: 5,153 chunks (2,885 text, 2,268 table), 2.93M tokens (tiktoken), metadata: bank, doc_type, fiscal_year, section, parent_heading, heading, risk_category, chunk_type, pages, token_count, source element ids
- **Filing index** -> `data/processed/filing_index.csv` (one row per filing: pages, elements, chunks, tokens)
- **Business segments** -> `src/segments.py` labels 285 chunks with their segment (e.g. "U.S. Retail") at read time -> the agent's tools show "segment: ..."

## 4. Embedding and retrieval (nb02, nb04)
- **Embedding model** -> Qwen3-Embedding-0.6B (local, 3,072-token input, query instruction on questions only). Chosen over all-MiniLM-L6-v2 in nb02 (better hit@3 on the test questions; MiniLM truncates at 256 tokens)
- **Vector store** -> ChromaDB, persistent on disk, cosine distance, metadata filters; text stubs under 60 characters skipped
- **Search** -> `src/retrieval.py: search_top_k` (one function used everywhere), k = 5
- **Filters**
  - regex -> bank names / aliases ("Scotiabank" -> BNS) and fiscal years in the question
  - hybrid (nb04, used by b2) -> regex + an LLM search plan (rewritten query, banks, years, "top risks?", likely section) -> a where-filter; top-risk questions are limited to the "Top and emerging risks" section; falls back to no filter if nothing matches
  - out of scope -> a bank outside the five -> fixed "not found" answer without searching
- **MMR** (config b) -> picks 5 of the 25 closest chunks, λ = 0.7. Tested and not adopted (precision 0.57 -> 0.46, 27 -> 24 right)
- **Search quality** (holdout questions) -> hit@3 0.95 / mrr@3 0.89 with the regex filter -> 1.00 / 0.97 with the hybrid filter

## 5. Prompts and output (nb03, nb04, `src/rag.py`, `src/final_rag.py`)
- **Answer model** -> Qwen2.5-7B-Instruct (1M-context build), temperature 0, seed 42, max 800 answer tokens, LM Studio context 16,384
- **System prompt v2** -> intro ("Use ONLY the numbered sources... no outside knowledge") + 10 numbered rules, each guarding a trap found in testing:
  1. bank and year: only sources for the bank / year asked; no year named -> latest, say which
  2. prior-year columns: check every number's column or sentence is for the year asked
  3. whole bank: consolidated figure unless a segment is named
  4. ignore targets and multi-year averages
  5. reported, not adjusted, unless asked
  6. copy numbers exactly; prefer exact over rounded; no calculating
  7. cite a source id after every fact, e.g. [S3]
  8. not found -> reply exactly "Not found in the provided documents."
  9. format: 1-2 sentences for a figure, ≤ 8 bullets for a list
  10. answer only what is asked
- **Few-shot** (b2) -> 3 examples with a made-up bank (reported vs adjusted vs segment figure; a risk list; a not-found case)
- **User message** -> numbered sources first (`[S1] BNS, Annual Report 2025, p. 116 | Risk Management > ...` + chunk text), question last
- **Search-plan prompt** -> returns JSON (search_query, banks, years, top_risks, section); JSON schema enforced
- **Output** -> JSON built in code, not by the model (30/30 valid): `answer`, `sources` (bank, document, year, pages from chunk metadata), `confidence`, `caveats` (uncited lines, numbers not found in the sources, fallback used)
- Prompt comparison (nb04) -> v2 rules 26/30 · few-shot 25 · zero-shot 24 · JSON mode 24 · chain-of-thought 22 -> rules beat examples, CoT hurts a 7B model

## 6. Agent (nb05, `src/tools.py`, `src/agent_loop.py`)
- **Tools** (OpenAI function-calling schemas, bank and year as enums)
  - `get_filing_list(bank, year)` -> which filings exist
  - `search_filings(query, bank, year, doc_type, k)` -> top-k chunks with page labels
  - `get_section(bank, year)` -> outline of the whole "Top and emerging risks" section (risk names per passage)
  - `compare_sections(topic, banks, year, per_bank)` -> same search across several banks, side by side
- **Loop v2** -> plain Python ReAct: thought -> tool call -> observation, ≤ 8 steps
  - every tool result ends with "[steps left: n]"; results capped at 9,000 characters
  - repeat guard (same call twice -> told to use the result above); one filing-list call only
  - over 12,000 prompt tokens or last step -> forced final answer without tools
  - citation guard -> labels not in any tool result, or no labels -> one rewrite
  - full trace per step (thought, tool, arguments, observation, tokens, seconds) -> `reports/nb05_agent/agent_traces*.jsonl`
- LangChain version (nb05b, `create_agent`) -> same quality within noise, 58 vs 194 lines of agent code, no guards -> kept as a comparison

## 7. Evaluation methodology (nb06)
- **Test set** -> 30 frozen questions (10 tuning, 20 holdout), all 5 banks, 12 topics, single figures, risk lists, a trend, no year named, one unanswerable; each with an expected answer and an evidence key
- **Configurations** -> a basic top-k · b MMR + structured · b2 nb04 final · c agent v2
- **LLM judge** -> Qwen2.5-7B, one call per answer, 1-5 faithfulness / relevance / completeness with a rubric example for every level, reasons and unsupported claims first, strict JSON. Sees question, reference answer, the system's own sources and the answer
- **Judge checks** -> 5 planted errors, 10 answers judged twice, agreement with hand labels, rank correlation with nb05's /5 scores
- **Hand labels** -> every answer right / half / wrong + citation right / wrong, with a note on the cause (one reviewer)
- **Hallucinations** -> faithfulness ≤ 2 -> cause from the evidence key (search miss vs misread vs made up) + a code check for numbers not in the sources; why / fix written per case
- **Retrieval** -> evidence recall and context precision against the evidence key
- **Cost** -> tokens priced on gpt-4o-mini / text-embedding-3-small (and gpt-4o), × 1,000 a day × 365
- **Tracking** -> MLflow, one run per configuration (params, 14 metrics, judge scores as an artifact)

## 8. Performance (details in `evaluation_report.md`)

| config | faithfulness | relevance | completeness | right (hand) | holdout | hallucinations | s / query | $ / year at 1,000/day (gpt-4o-mini) |
|---|---|---|---|---|---|---|---|---|
| a. basic top-k | 4.97 | 5.00 | 4.90 | 26/30 | 18/20 | 0 | 5.1 | 256 |
| b. MMR + structured | 4.97 | 5.00 | 5.00 | 24/30 | 17/20 | 0 | 19.1 | 278 |
| **b2. nb04 final** | 4.90 | 5.00 | 4.90 | **27/30** | **19/20** | **0** | 20.2 | 306 |
| c. agent v2 | 4.30 | 4.67 | 4.43 | 19/30 | 14/20 | 4 | 28.3 | 413 |

- Recommended config -> b2 (local cost $0)

## 9. Limitations and failure modes
- **Faithful misreadings** (main risk) -> a real number from the wrong place: prior-year column or prior-year review text, a business segment instead of the bank total, shareholders' vs total net income. Causes: Docling mislabels some table columns (q05), chunks don't carry their segment name
- **Incomplete lists** -> top-5 chunks can't hold a 13-item risk list (q09, h12); the RAG answer is correct but partial and doesn't say so
- **Dense-only search** -> exact terms ("U.S. Retail", "E-23", "T81") are blurred; figures buried in large tables are missed
- **Agent** -> wrong tool choice (5-bank comparison for one bank), stops after one search, invents a number under a long history (h29), copies prompt examples into answers. Year-over-year comparisons and "check all banks" questions are weak
- **No bank named** -> the system doesn't ask back which bank is meant
- **Judge** -> same 7B model as the answers (self-judging), passes every faithful-but-wrong answer, never stricter than a person
- **Evaluation** -> 30 questions, one reviewer, tuning questions seen while building, temperature 0 not fully repeatable on a local server
- **Operational** -> LM Studio resets the context length on reload (long prompts then fail with error 400); one 16 GB machine -> one model at a time, ~20 s per answer
- **Coverage** -> only fiscal 2024-2025 annual filings; no quarterly reports, no French versions

## 10. Monitoring plan
- **Model inventory (OSFI E-23)** -> register the system with owner, purpose, models and versions (Qwen2.5-7B-Instruct, Qwen3-Embedding-0.6B), prompt fingerprint, test-set version, evaluation results and known limitations; review yearly or after any change
- **Version everything** -> prompts (fingerprint logged per answer), rubric, test set, embedding model and ChromaDB collection, LLM build; one MLflow run per release
- **Scheduled evaluation** -> re-run nb06 (`STAGE = "judge"`) on the frozen test set after every change and monthly; alert if:
  - faithfulness average < 4.0, or any answer ≤ 2
  - hand-labelled right answers on the holdout < 90%
  - evidence recall < 0.95
  - median latency > 30 s
- **Per-answer checks in production** -> log question, sources, answer, citations and the code checks (uncited lines, numbers not in the sources, fallback used); answers with a caveat are shown to the analyst flagged
- **Human feedback** -> analysts mark each answer right / wrong with one click; review wrong ones weekly and add them to the test set
- **Drift** -> each new filing season: re-run nb01-02 for the new PDFs, check new risk names and regulatory references (e.g. a new OSFI guideline) appear in search, add 5-10 questions on the new filings before switching over
- **Judge upgrade** -> move to a stronger, different judge (Gemma 3 12B locally or gpt-4o) and keep 20-30 hand-labelled answers per release to recheck agreement (target ≥ 80%, and judge stricter-than-human cases > 0)

## 11. Files and reproduction
- Run order and setup -> `README.md` (install, data download, LM Studio with context 16,384, notebooks 01 -> 06)
- Code -> `src/retrieval.py` (search), `src/rag.py` (nb03 pipeline, prompt v2), `src/final_rag.py` (b2 pipeline + MMR switch), `src/tools.py`, `src/agent.py`, `src/agent_loop.py` (agent v2), `src/segments.py`
- Results -> `reports/` (answers, traces, labels, judge scores, hallucinations, cost, master comparison, figures) and `mlflow.db`

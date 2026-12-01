# Evaluation report
*Bank Filings Research Assistant · Step 6 · run Nov 30 - Dec 1, 2026 · notebook `notebooks/06_evaluation.ipynb`*

## 1. Setup
- **Test set** -> `data/test_set/test_questions.csv`, frozen since nb02: 30 questions, all 5 banks, 12 topics (top risks, capital, liquidity, market, regulatory, credit, climate, operational, ratings, earnings, dividends, unanswerable)
  - tuning q01-q10 (used while building) -> holdout h11-h30 (never used to tune = the honest score)
  - types -> 15 single figures, 12 "how / which risks", 1 trend (2024 -> 2025), 1 no year named, 1 not in the documents (h30)
  - each question has an expected answer + an evidence key (right document AND evidence text or page)
- **Answer model** -> Qwen2.5-7B-Instruct (local, LM Studio, temperature 0, seed 42, context 16,384)
- **Configurations** (the brief's a / b / c, plus b2 = the tuned pipeline from nb04)

| config | search | prompt | output | from |
|---|---|---|---|---|
| a. basic top-k | top-5 dense search + regex bank/year filter | v2 rules (10) | text | nb03 |
| b. MMR + structured | MMR (fetch 25, λ 0.7) + hybrid filter | v2 rules + few-shot | JSON built in code | nb06 run 1 |
| b2. nb04 final | top-5 + hybrid filter (regex + LLM search plan) | v2 rules + few-shot | JSON built in code | nb04 |
| c. agent v2 | ReAct loop, 4 tools (top-k inside) | agent v2 rules | text with page labels | nb05 loop, nb06 run 1 on all 30 |

- **LLM judge** -> one call per answer, reasons first, then faithfulness / relevance / completeness 1-5 as strict JSON (json_schema)
  - rubric with an example for every score level (full text in nb06 §6)
  - the judge gets the question, the reference answer, the sources the system actually saw (agent: its tool results, cited ones first, capped at 36k characters -> never cut in this run) and the answer
  - judge model = Qwen2.5-7B, the same model that wrote the answers (free, fits 16 GB). The brief asks for a stronger judge -> limits in §5, upgrade path `JUDGE_MODEL = "google/gemma-3-12b"`
- **Hand labels** -> every one of the 120 answers labelled right / half / wrong (`answer_correct` 1 / 0.5 / 0) + citation right / wrong. 65 reused from nb03/nb04 (identical answer text), 55 new in `reports/nb06_evaluation/answer_labels_nb06.csv`. One reviewer (Claude), notes per answer -> to be spot-checked

## 2. Headline results

| config | faithfulness | relevance | completeness | right (hand) | holdout right | hallucinations | s / query | $ / query (gpt-4o-mini) |
|---|---|---|---|---|---|---|---|---|
| a. basic top-k | 4.97 | 5.00 | 4.90 | 26/30 | 18/20 | 0 | 5.1 | 0.00070 |
| b. MMR + structured | 4.97 | 5.00 | 5.00 | 24/30 | 17/20 | 0 | 19.1 | 0.00076 |
| b2. nb04 final | 4.90 | 5.00 | 4.90 | **27/30** | **19/20** | 0 | 20.2 | 0.00084 |
| c. agent v2 | 4.30 | 4.67 | 4.43 | 19/30 (+1 half) | 14/20 | 4 | 28.3 | 0.00113 |

- Brief's targets -> faithfulness ≥ 3.5 (compliance target 4.0) and relevance ≥ 4.0 -> **all 4 configs pass both**
- Best config -> **b2**: most right answers (27/30, holdout 19/20), 0 hallucinations, every citation correct
- The judge can't separate a, b and b2 (almost all 5s) -> the hand labels decide the ranking

## 3. Faithfulness, relevance, completeness

**By split** (judge averages)

| config | faithfulness tuning / holdout | relevance tuning / holdout | completeness tuning / holdout |
|---|---|---|---|
| a. basic top-k | 4.90 / 5.00 | 5.00 / 5.00 | 4.80 / 4.95 |
| b. MMR + structured | 5.00 / 4.95 | 5.00 / 5.00 | 5.00 / 5.00 |
| b2. nb04 final | 4.90 / 4.90 | 5.00 / 5.00 | 4.90 / 4.90 |
| c. agent v2 | 4.80 / 4.05 | 5.00 / 4.50 | 5.00 / 4.15 |

- Share of answers scored 5 for faithfulness -> a 97%, b 97%, b2 90%, c 70%
- Agent drops on the holdout (faithfulness 4.80 -> 4.05) -> its v2 fixes were designed on tuned questions

**By question type** (judge average of the 3 scores | hand right)

| question type (n) | a | b | b2 | c |
|---|---|---|---|---|
| single figure (15) | 4.93 \| 14 | 5.00 \| 11 | 4.93 \| 14 | 4.49 \| 9.5 |
| how / which risks (12) | 4.97 \| 9 | 4.97 \| 10 | 4.92 \| 10 | 4.58 \| 9 |
| trend 2024 -> 2025 (1) | 5.00 \| 1 | 5.00 \| 1 | 5.00 \| 1 | 3.00 \| 0 |
| no year named (1) | 5.00 \| 1 | 5.00 \| 1 | 5.00 \| 1 | 3.67 \| 0 |
| not in the documents (1) | 5.00 \| 1 | 5.00 \| 1 | 5.00 \| 1 | 5.00 \| 1 |

- RAG configs -> strong on single figures (14/15 for a and b2); lists are where they lose points (top-5 chunks can't hold a 13-item list)
- Agent -> the opposite: full lists (q09 all 13 CIBC risks, h12 13 TD risks, h13 all 7 BMO risks) but only 9.5/15 single figures
- Every config handles the unanswerable question (h30) -> "not found", no guess

## 4. Hand labels vs judge
- Judge "pass" = faithfulness ≥ 4 and completeness ≥ 4 -> compared with hand "right" (= 1)

| config | agreement | hand right | judge pass |
|---|---|---|---|
| a. basic top-k | 87% | 87% | 100% |
| b. MMR + structured | 80% | 80% | 100% |
| b2. nb04 final | 90% | 90% | 100% |
| c. agent v2 | 80% | 63% | 83% |
| **all 120** | **84%** | | |

- 84% passes the brief's 80% bar, but it is misleading -> all 19 disagreements are the judge being kinder, 0 stricter. For a, b, b2 it passed every answer, so agreement there = just the share of right answers
- What the judge misses (all scored 5 / 5 / 5):
  - **right source, wrong figure** -> b q03 ($1,523M is one business segment's PCL, not BMO's $3,761M), a/b/b2 q05 (2023 VaR column, mislabelled by the PDF parser), b h28 ($7,318M = net income to shareholders; total $7,327M)
  - **incomplete lists** -> q09 lists 5 of 13 risks, completeness 5 even with the 13-item reference in the prompt
  - **"not found" when the answer exists** -> agent q04, q05; the rubric says relevance 1 for this, the judge gave 5
- Agent's 11 complex questions (nb05) -> judge average vs nb05's hand score /5: rank correlation **0.51**. Biggest gaps: a1 and a4 (judge 3.3, hand 1/5), x4 (judge 5.0, hand 1/5)

## 5. LLM-as-judge results: is the judge trustworthy?

| check | result | reading |
|---|---|---|
| 5 planted errors (wrong number ×2, wrong bank, invented list item, invented answer) | caught 4/5 | misses an invented list item (h12 -> faithfulness 4) |
| 10 answers judged twice | 10/10 identical, all 3 scores | consistent at temperature 0 |
| agreement with hand right / wrong (120) | 84% | above 80%, but never stricter than the hand label |
| rank correlation with nb05 /5 scores (11) | 0.51 | moderate |
| self-judging bias (§7c, second judge) | not run | needs a second model |
| context cut / JSON errors | 0 / 0 | every answer judged in full |

- Judge cost -> ~3,790 tokens in + 210 out per answer, median 24 s, 50 min for 120 answers, $0 locally
- **Verdict** -> useful as a **hallucination alarm** (it flagged exactly the 4 agent answers with made-up or wrong numbers) and to compare configs on faithfulness. Not a correctness score: it is the same 7B model, so it shares the answer model's misreadings. Hand labels stay the main correctness metric
- To make it stricter -> a stronger, different judge (Gemma 3 12B locally or gpt-4o), a separate call per dimension as in the brief, and a code check for "reference figure not in the answer"

## 6. Hallucination analysis (faithfulness ≤ 2)
- RAG configs a, b, b2 -> **0** of 90 answers
- Agent c -> **4** of 30 (13%), all holdout questions. Full table with why / fix -> `reports/nb06_evaluation/hallucinations.csv`

| id | question | answer said | cause | why | fix |
|---|---|---|---|---|---|
| h19 | TD PCL fiscal 2024 | $2,933M (2023's) | model misread | the 2024 report repeats last year's review in prose; the $4,253M table was in the same tool result | flag figures that match the prior-year column; tag "2023 vs 2022" review chunks with their real year |
| h22 | RBC climate risk 2025 | "not explicitly mentioned" | search / plan miss | only read the top-risks list (twice), never searched the climate-related risk section | after a list lookup finds nothing, search the topic; remove the "OSFI E-23 / BNS" example from the prompt (leaked into the answer) |
| h28 | BMO net income 2024 | $2,304M (Q4 only) | search / plan miss | used the 5-bank comparison tool for one bank, 1 passage each -> only the Q4 review came back | one bank -> search_filings; retry when the cited passage is a quarter and the question asks for a year |
| h29 | RBC CET1 2024 -> 2025 | 14.6%, +1.4 pts | made-up number | 13.2% and 13.5% were both in the results; after 5 tool calls the model wrote a number from nowhere | run the existing "numbers outside the sources" check on agent answers before returning (it flags 14.6 and 1.4); take "up 30 bps" from the source, don't calculate |

- Pattern -> 2 search/plan misses (the agent chose the wrong tool), 2 misreads/inventions with the evidence in hand
- A prompt example ("no mention of OSFI E-23 found for BNS") leaked into 2 agent answers -> small models copy examples word for word
- **The other failure mode (not hallucinations)** -> all 13 wrong RAG answers (a 4, b 6, b2 3) are faithful to the sources they saw, so the judge scores them 4-5:
  - wrong figure from a real passage (6) -> prior-year column or prior-year text (q05 ×3, b h19), a business segment instead of the bank total (b q03), net income to shareholders instead of the total (b h28)
  - incomplete risk lists (7) -> q09 and h12 in all three configs, a h14 (only the intro paragraph retrieved)
  - causes -> parsing (Docling table columns), chunks without segment names, top-5 too small for long lists

## 7. Retrieval quality (context precision / recall)
- Evidence recall = was a passage that holds the answer (nb02's key) anywhere in the sources? Context precision = share of the 5 chunks that hold it (RAG only; agent tool results show shortened chunks)

| config | evidence recall | context precision |
|---|---|---|
| a. basic top-k | 1.00 | 0.52 |
| b. MMR + structured | 0.93 | 0.46 |
| b2. nb04 final | 1.00 | 0.57 |
| c. agent v2 | 0.86 | n/a |

- MMR vs top-k -> different chunks on 29/30 questions, different answers on 26/30. More variety, less precision (0.57 -> 0.46), 2 questions lose the evidence, right answers 27 -> 24 -> **keep top-k + hybrid filter**
- Agent misses the evidence on 14% of questions -> tool choice (compare_sections for one bank, get_section when the topic isn't a top risk)
- Earlier search results (nb02, nb04) -> holdout hit@3 0.95 (Qwen3 top-k + filter) -> 1.00 with the hybrid filter, mrr@3 0.97

## 8. Cost per query
- Local cost = **$0** for every config (laptop, LM Studio, local embeddings, ChromaDB on disk)
- For comparison -> the same tokens priced on OpenAI: text-embedding-3-small $0.02 / 1M, gpt-4o-mini $0.15 in / $0.60 out per 1M, gpt-4o $2.50 / $10 per 1M. Token counts from Qwen's tokenizer (close to OpenAI's, not equal)

| config | LLM calls | tokens in | tokens out | embedding $ | retrieval $ | generation $ (gpt-4o-mini) | per query gpt-4o-mini | per query gpt-4o |
|---|---|---|---|---|---|---|---|---|
| a. basic top-k | 1.0 | 4,145 | 131 | 0.0000004 | 0 | 0.00070 | 0.00070 | 0.0117 |
| b. MMR + structured | 2.0 | 4,399 | 169 | 0.0000004 | 0 | 0.00076 | 0.00076 | 0.0127 |
| b2. nb04 final | 2.0 | 4,850 | 186 | 0.0000004 | 0 | 0.00084 | 0.00084 | 0.0140 |
| c. agent v2 | 2.8 | 6,157 | 345 | 0.0000002 | 0 | 0.00113 | 0.00113 | 0.0188 |

**Projection at 1,000 queries a day × 365**

| config | local | gpt-4o-mini | gpt-4o |
|---|---|---|---|
| a. basic top-k | $0 | $256 | $4,263 |
| b. MMR + structured | $0 | $278 | $4,632 |
| b2. nb04 final | $0 | $306 | $5,104 |
| c. agent v2 | $0 | $413 | $6,879 |

- All well under the brief's $0.01 / query example ($3,650 a year)
- Retrieval = $0 (ChromaDB local); a managed vector database would add a fixed monthly fee, not a per-query one
- One-time -> embedding all 5,153 chunks (2.93M tokens) = $0.06 on text-embedding-3-small; locally 26 min
- Evaluation itself -> one judge call per answer ≈ 4,000 tokens -> ~$0.0007 on gpt-4o-mini, ~$0.012 on gpt-4o

## 9. Latency
- Median seconds per question on a 16 GB M-series Mac (Qwen 7B in LM Studio)

| config | median s | LLM calls | run time for 30 |
|---|---|---|---|
| a. basic top-k | 5.1 | 1 | ~3 min |
| b. MMR + structured | 19.1 | 2 (search plan + answer) | 8.5 min |
| b2. nb04 final | 20.2 | 2 (search plan + answer) | ~10 min |
| c. agent v2 | 28.3 | 2.8 | 18.6 min (85 LLM calls, 184,696 tokens in) |

- The search-plan call costs b / b2 ~15 s on top of a -> it buys the hybrid filter (b2: 27/30 vs a: 26/30, holdout 19 vs 18)
- On a hosted model (gpt-4o-mini) the same calls would take ~1-3 s each

## 10. Configuration comparison (MLflow)
- 4 runs in experiment `bank-filings-rag-evaluation` (`mlflow.db`, artifacts in `mlruns/`) -> params (search, prompt, output, agent, answer and judge model, top_k 5, temperature 0, 30 questions), 14 metrics, judge scores per config as an artifact
- View -> `mlflow ui --backend-store-uri sqlite:///mlflow.db`
- Ranking (hand-labelled quality first, then cost) -> **b2 > a > b > c**
  - b2 vs a -> +1 right answer, +1 holdout, +$50 a year on gpt-4o-mini, 4× slower locally
  - a is the best accuracy per dollar and per second -> a good fallback for simple lookups
  - b (MMR) -> loses precision without gaining coverage on this test set
  - c (agent) -> only config that gets full lists right; worst on everything else
- Agent with LangChain (nb05b, 11 complex questions) -> same quality as the plain-Python agent within noise, 25% fewer tokens, no guards -> not run on all 30

## 11. Is the agent worth the extra complexity?
The brief: if the agent scores lower than basic RAG, say why and whether it is worth it. It does score lower -> 19/30 right vs 26/30 (a) and 27/30 (b2), faithfulness 4.30 vs 4.97 / 4.90, 4 hallucinations vs 0.

**Why it scores lower**
- Wrong tool for simple questions -> for one bank / one figure it sometimes used `compare_sections` (1 passage per bank) or `get_section` instead of a plain search, so the evidence never came back (h22, h28; evidence recall 0.86 vs 1.00)
- More steps = more chances to misread -> a 7B model reading 3-5 tool results loses track of which year / column a number belongs to (h19), and once it invented a number with the right ones in hand (h29)
- Its fixes were tuned on 11 questions -> faithfulness 4.80 on tuning vs 4.05 on holdout
- Prompt examples leak -> "no mention of OSFI E-23 found for BNS" copied into 2 answers
- The test set is mostly single facts (15 of 30) -> the agent's weakest type, the RAG pipeline's strongest

**Where the agent is better**
- Full lists -> all 13 CIBC top risks (q09), 13 TD risks (h12), all 7 BMO risks (h13); every RAG config lists only what fits in 5 chunks
- Multi-step questions (nb05) -> cross-bank and cross-section questions can't be answered from one top-5 search at all; v2 scored 2.4/5 on the brief's 5 complex questions vs 0.8 for v1

**Cost of the complexity**
- 1.3× the tokens of b2 (6,157 vs 4,850 in), 1.35× the $ ($413 vs $306 a year on gpt-4o-mini), 1.4× slower (28 s vs 20 s), 194 lines of loop + guards to maintain, a trace per step to log and review

**Recommendation -> not as the default, yes as a routed mode later**
- Default = b2 for single-bank, single-figure and "how does X manage Y" questions (90% of this test set, 90% right, 0 hallucinations)
- Agent = only for "list all", cross-bank and year-over-year questions, and only after: (1) the numbers-outside-sources check runs on its answers (would have flagged h29), (2) one-bank questions forced to `search_filings` (h22, h28), (3) neutral prompt examples
- A simple router (question mentions "all banks", "list all", "compare", "change from") is enough to send each question to the right path
- Re-test the agent on ~20 complex questions before turning it on -> the 30-question set under-samples the cases where it helps

## 12. Conclusions
- The tuned RAG pipeline (b2) meets the brief's quality bar: faithfulness 4.90, relevance 5.00, 0 hallucinations, 27/30 right (19/20 holdout), every citation correct
- The real risk is not invented facts but **faithful misreadings** (right document, wrong column / segment / year, incomplete lists) -> 3 of 30 for b2, and the judge can't see them
- The agent is the only way to answer "list everything" questions today, but hallucinates on 13% -> not ready
- Next changes, in order of expected gain:
  1. agent -> run the numbers-outside-sources check before returning; one-bank questions -> search_filings; neutral prompt examples
  2. route by question type -> b2 for one bank / one figure, agent for full lists and cross-bank questions
  3. search -> hybrid BM25 + dense with a reranker (exact terms like "U.S. Retail", "T81"), segment names in chunk text
  4. judge -> a stronger, different model; add a code check that the reference figure appears in the answer
  5. test set -> ~100 questions, more trend and cross-bank questions

## 13. Limits of this evaluation
- 30 questions -> one question = 3.3 points; differences of 1-2 answers between configs are within noise
- Hand labels by one reviewer (Claude), not yet spot-checked by a person
- Self-judging (same 7B model) -> scores are generous; §7c not run
- Tuning questions were seen while building (trap rules, hybrid filter built after h13 / h14) -> the holdout numbers are the honest ones
- Temperature 0 isn't fully repeatable on a local server (long answers can change wording)
- Cost uses Qwen's token counts with OpenAI prices -> an estimate

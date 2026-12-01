# copy of notebook 03 code cells (local version) -> reference only, port the parts listed in SETUP.md

# ===== nb03 cell 2 =====
# 1. setup -> paths + shared retrieval
import sys
from pathlib import Path

import pandas as pd

ROOT = Path.cwd().parent
sys.path.append(str(ROOT))
REPORTS = ROOT / "reports"
TEST_SET_PATH = ROOT / "data" / "test_set" / "test_questions.csv"

from src.retrieval import load_retriever, question_filter, retrieve_chunks, search_top_k_filtered

retriever = load_retriever(ROOT)
print("collection:", retriever["collection"].name, f"({retriever['collection'].count():,} chunks)")
print("years:", retriever["available_years"])

# ===== nb03 cell 4 =====
# 2. check -> src/retrieval.py returns the same top-5 chunks as nb02 (qwen3, top-k + filter) for all 30 questions
test_set = pd.read_csv(TEST_SET_PATH, dtype=str, keep_default_na=False)
nb02_log = pd.read_csv(REPORTS / "retrieval_log.csv")
nb02_best = nb02_log[(nb02_log.model == "qwen3") & (nb02_log.strategy == "top-k + filter")]


# one question -> nb02's chunk ids vs ours, in rank order
def compare_question(query_id, question):
    expected = list(nb02_best[nb02_best.query_id == query_id].sort_values("rank").chunk_id)
    found = list(search_top_k_filtered(retriever, question).chunk_id)
    return {"query_id": query_id, "same": found == expected, "nb02": expected, "src": found}


checks = pd.DataFrame([compare_question(row["id"], row["question"]) for row in test_set.to_dict("records")])
print(f"same top-5 as nb02: {checks.same.sum()}/{len(checks)}")
display(checks[~checks.same])   # empty table = the move changed nothing

# look -> what the prompt will get for one question
display(retrieve_chunks(retriever, "What was Scotiabank's net income in fiscal 2025?")[["rank", "chunk_id", "bank", "fiscal_year", "page_start", "page_end", "heading"]])

# ===== nb03 cell 6 =====
# 3. local llm -> lm studio server on this mac (openai-compatible api, free, nothing leaves the mac)
# %pip install -q openai

import re
import time

from openai import OpenAI

LLM_BASE_URL = "http://localhost:1234/v1"
LLM_MODEL = "qwen2.5-7b-instruct-1m"  # identifier shown in lm studio -> model server (no think mode)
TEMPERATURE = 0                       # same question -> same answer (repeatable tests)
SEED = 42
MAX_ANSWER_TOKENS = 800               # room for a bullet list on broad questions
NO_THINKING = {}   # qwen2.5 instruct never thinks -> nothing to switch off (qwen3.5-9b mlx ignored every off switch)

llm = OpenAI(base_url=LLM_BASE_URL, api_key="lm-studio")   # key unused locally, the client just needs one


# server up? -> list available models (downloaded, not all loaded)
def check_server():
    loaded = [model.id for model in llm.models.list().data]
    print("server ok, available:", loaded)
    if LLM_MODEL not in loaded:
        print(f"warning: {LLM_MODEL} not found -> copy the exact identifier from lm studio")


# leftover <think>...</think> text -> removed (safety net if think mode stays on)
def strip_thinking(text):
    return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()


# system + user prompt -> answer + token counts + time
def ask_llm(system_prompt, user_prompt, max_tokens=MAX_ANSWER_TOKENS):
    start = time.time()
    response = llm.chat.completions.create(
        model=LLM_MODEL,
        messages=[{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
        temperature=TEMPERATURE,
        seed=SEED,
        max_tokens=max_tokens,
        extra_body=NO_THINKING,
    )
    seconds = time.time() - start
    message = response.choices[0].message
    raw = message.content or ""
    reasoning = getattr(message, "reasoning_content", None) or getattr(message, "reasoning", None)
    return {
        "answer": strip_thinking(raw),
        "thought": "<think>" in raw or bool(reasoning),   # true -> think mode still on
        "prompt_tokens": response.usage.prompt_tokens,
        "answer_tokens": response.usage.completion_tokens,
        "seconds": round(seconds, 1),
        "finish_reason": response.choices[0].finish_reason,   # "length" -> answer was cut off
    }


check_server()

# one tiny call, twice -> works? fast? same answer both times (temperature 0)?
test_runs = [ask_llm("Answer in one short sentence.", "What is a CET1 ratio?") for run in range(2)]
for number, run in enumerate(test_runs, start=1):
    speed = run["answer_tokens"] / max(run["seconds"], 0.1)
    print(f"\nrun {number}: {run['answer']}")
    print(f"  thought={run['thought']}  tokens in/out={run['prompt_tokens']}/{run['answer_tokens']}  {run['seconds']}s (~{speed:.0f} tokens/s)  finish={run['finish_reason']}")
print("\nsame answer both runs:", test_runs[0]["answer"] == test_runs[1]["answer"])

# ===== nb03 cell 8 =====
# 4. context -> the 5 retrieved chunks as numbered sources [S1]..[S5] for the prompt
CONTEXT_WINDOW = 16384        # lm studio load setting (context length)
SYSTEM_PROMPT_BUDGET = 800    # rules from section 5 (rough upper bound)
DOC_SHORT = {"Annual Report": "Annual Report", "Annual Information Form": "AIF"}


# pages -> "p. 150" or "pp. 150-152"
def page_label(page_start, page_end):
    if page_start == page_end:
        return f"p. {page_start}"
    return f"pp. {page_start}-{page_end}"


# chunk -> citation shown to the reader, e.g. [BNS, Annual Report 2025, p. 150]
def citation(chunk):
    document = DOC_SHORT.get(chunk["document_type"], chunk["document_type"])
    return f"[{chunk['bank']}, {document} {chunk['fiscal_year']}, {page_label(chunk['page_start'], chunk['page_end'])}]"


# chunk -> header line the llm sees above its text (source id + where it comes from)
def source_header(number, chunk):
    path = " > ".join(part for part in [chunk["section"], chunk["parent_heading"], chunk["heading"]] if part)
    return f"[S{number}] {citation(chunk)[1:-1]} | {path}"


# retrieved chunks -> one context block, sources separated by ---
def build_context(chunks_table):
    blocks = []
    for number, chunk in enumerate(chunks_table.to_dict("records"), start=1):
        blocks.append(source_header(number, chunk) + "\n" + chunk["text"])
    return "\n\n---\n\n".join(blocks)


# text -> token count (qwen3 embedder shares qwen2.5's tokenizer -> close to what the llm counts)
def count_tokens(text):
    return len(retriever["model"].tokenizer(text, add_special_tokens=False)["input_ids"])


# all 30 questions -> retrieve once, keep for later sections (no re-search)
retrieved = {row["id"]: retrieve_chunks(retriever, row["question"]) for row in test_set.to_dict("records")}
contexts = {query_id: build_context(table) for query_id, table in retrieved.items()}

# size check -> does the biggest prompt fit the context window?
sizes = pd.Series({query_id: count_tokens(context) for query_id, context in contexts.items()})
budget = CONTEXT_WINDOW - SYSTEM_PROMPT_BUDGET - MAX_ANSWER_TOKENS
print(f"context tokens: median {sizes.median():.0f}, max {sizes.max()} ({sizes.idxmax()}), budget {budget}")
print("over budget:", list(sizes[sizes > budget].index) or "none")

# look -> what the llm will read for h16 (first 1,500 characters)
print("\n" + contexts["h16"][:1500])

# ===== nb03 cell 10 =====
# 5. prompt -> fixed system rules + user message (sources first, question last)
PROMPT_VERSION = "v2"   # v1 -> v2: stricter rule 2, no optional adjusted figure (rule 5), new rule 10
NOT_FOUND = "Not found in the provided documents."
question_by_id = dict(zip(test_set.id, test_set.question))

SYSTEM_PROMPT = f"""You answer questions about Canadian bank annual reports and annual information forms (AIF).
Use ONLY the numbered sources in the user message. Do not use outside knowledge.

Rules:
1. Bank and year: use only sources for the bank and fiscal year(s) the question asks about. If it names two years, answer both. If it names no year, use the latest year in the sources and say which year.
2. Prior-year columns: reports show last year's figures next to this year's (a 2025 table has a 2024 column, and text often says "compared with fiscal 2023"). Before writing any number, check that its column or sentence is for the year asked. Never write a figure from the comparison year.
3. Whole bank: give the consolidated (total bank) figure unless the question names a segment. Segment tables such as "Canadian Banking" or "Wealth Management" are not the bank total.
4. Targets and averages: ignore targets, objectives and multi-year averages unless the question asks for them.
5. Reported vs adjusted: give only the reported figure. Mention an adjusted figure only if the question asks for it.
6. Exact numbers: copy numbers and units exactly as written. Prefer the exact figure (e.g. $7,758 million) over a rounded one (e.g. $7.8 Bn). Do not calculate, convert or round.
7. Citations: after every fact, cite its source id in square brackets, e.g. [S3]. Cite only sources you used.
8. Not found: if the sources do not contain the answer, reply exactly: {NOT_FOUND}
   Write nothing else in that case.
9. Format: for a single figure, answer in 1-2 sentences. For a list or description, use short bullet points (at most 8), each with its citation.
10. Answer only what is asked. Do not add extra figures, comparisons or context the question did not ask for."""


# question + context -> user message (sources first, question last -> small models follow what they read last)
def build_user_prompt(question, context):
    return f"Sources:\n\n{context}\n\n===\n\nQuestion: {question}\nAnswer using only the sources above and follow the rules."


# check -> rules fit their budget, full h16 prompt size, what the llm reads
example_prompt = build_user_prompt(question_by_id["h16"], contexts["h16"])
print(f"system prompt: {count_tokens(SYSTEM_PROMPT)} tokens (budget {SYSTEM_PROMPT_BUDGET})")
print(f"h16 full prompt: {count_tokens(SYSTEM_PROMPT) + count_tokens(example_prompt)} tokens\n")
print(SYSTEM_PROMPT)
print("\n" + "=" * 80 + "\n" + example_prompt[:600] + "\n...\n" + example_prompt[-250:])

# ===== nb03 cell 12 =====
# 6. rag answer -> retrieve -> prompt -> llm -> [S#] mapped back to [bank, document, page]
CITATION_GROUP = re.compile(r"\[([^\[\]]*\bS\d+\b[^\[\]]*)\]")   # matches [S2] and [S1, S3]
expected_by_id = dict(zip(test_set.id, test_set.expected_answer))


# answer text -> cited source numbers, in order, no repeats
def cited_numbers(answer):
    numbers = []
    for group in CITATION_GROUP.findall(answer):
        for number in re.findall(r"\bS(\d+)\b", group):
            if int(number) not in numbers:
                numbers.append(int(number))
    return numbers


# source number -> readable citation (or a flag if the llm made up a source)
def source_label(records, number):
    if 1 <= number <= len(records):
        return citation(records[number - 1])
    return f"[S{number}: not a source]"


# answer text -> same text with [S2] swapped for [BNS, Annual Report 2025, p. 150]
def readable_answer(answer, records):
    pieces, last = [], 0
    for match in CITATION_GROUP.finditer(answer):
        labels = [source_label(records, int(number)) for number in re.findall(r"\bS(\d+)\b", match.group(1))]
        pieces += [answer[last:match.start()], " ".join(labels)]
        last = match.end()
    pieces.append(answer[last:])
    return "".join(pieces)


# question (+ chunks already retrieved, optional) -> answer + citations + everything nb06 needs
def answer_question(question, chunks_table=None):
    if chunks_table is None:
        chunks_table = retrieve_chunks(retriever, question)
    records = chunks_table.to_dict("records")
    context = build_context(chunks_table)
    reply = ask_llm(SYSTEM_PROMPT, build_user_prompt(question, context))
    numbers = cited_numbers(reply["answer"])
    valid = [number for number in numbers if 1 <= number <= len(records)]
    return {
        "question": question,
        "answer": reply["answer"],
        "answer_readable": readable_answer(reply["answer"], records),
        "not_found": reply["answer"].strip() == NOT_FOUND,
        "cited_sources": ";".join(f"S{number}" for number in numbers),
        "citations": "; ".join(citation(records[number - 1]) for number in valid),
        "cited_chunk_ids": ";".join(records[number - 1]["chunk_id"] for number in valid),
        "retrieved_chunk_ids": ";".join(chunks_table.chunk_id),
        "invalid_citations": len(numbers) - len(valid),
        "prompt_tokens": reply["prompt_tokens"],
        "answer_tokens": reply["answer_tokens"],
        "seconds": reply["seconds"],
        "finish_reason": reply["finish_reason"],
        "thought": reply["thought"],
        "model": LLM_MODEL,
        "prompt_version": PROMPT_VERSION,
        "context": context,
    }


# one test question -> print answer next to the answer key
def show_answer(query_id):
    result = answer_question(question_by_id[query_id], retrieved[query_id])
    print(f"{query_id}: {result['question']}\n")
    print(result["answer_readable"])
    print(f"\n  cited: {result['cited_sources'] or 'nothing'} | invalid: {result['invalid_citations']} | "
          f"{result['prompt_tokens']} in / {result['answer_tokens']} out | {result['seconds']}s | finish={result['finish_reason']}")
    print(f"  expected: {expected_by_id[query_id]}")
    return result


h16_result = show_answer("h16")

# ===== nb03 cell 14 =====
# 7. trap tests -> the 5 questions nb02's manual check flagged, each answer next to its key
TRAP_TESTS = {
    "q01": "targets table: 5-year vs 3-year CET1 figures near the real ratio",
    "h16": "rounded cover ($7.8 Bn), adjusted ($9.5 Bn), segment table ($3,428 million)",
    "h19": "prior-year comparative: 2023 PCL shown next to 2024",
    "q03": "prior-year comparative: 2023 PCL ($2,178 million) next to 2024 ($3,761 million)",
    "h30": "unanswerable -> must reply exactly 'Not found in the provided documents.'",
}
evidence_by_id = dict(zip(test_set.id, test_set.evidence))
answerable_by_id = dict(zip(test_set.id, test_set.answerable == "True"))


# answer -> quick automatic verdict (key value present? not found when it should be?)
def quick_verdict(query_id, result):
    if not answerable_by_id[query_id]:
        return "pass" if result["not_found"] else "FAIL: should say Not found"
    if result["not_found"]:
        return "FAIL: said Not found"
    pattern = evidence_by_id[query_id]
    if pattern and re.search(pattern, result["answer"]):
        return "pass: key value found"
    return "check by hand"


trap_rows = []
for query_id, trap in TRAP_TESTS.items():
    print("=" * 100)
    print(f"trap: {trap}\n")
    result = show_answer(query_id)
    verdict = quick_verdict(query_id, result)
    print(f"  verdict: {verdict}\n")
    trap_rows.append({"query_id": query_id, "verdict": verdict, "cited": result["citations"], "answer": result["answer"][:150]})

display(pd.DataFrame(trap_rows))

# ===== nb03 cell 16 =====
# 8. run all 30 -> answers + citations (+ the exact context) saved for notebook 06
from datetime import datetime

ANSWERS_CSV = REPORTS / f"rag_answers_{PROMPT_VERSION}.csv"      # easy to read: no context column
ANSWERS_JSONL = REPORTS / f"rag_answers_{PROMPT_VERSION}.jsonl"  # full rows incl. context (for the judge)
REVIEW_CSV = REPORTS / f"rag_review_{PROMPT_VERSION}.csv"        # your manual check (section 9)
RUN_AT = datetime.now().isoformat(timespec="seconds")


# one question -> rag result; a failed call (server down, timeout) -> error row instead of stopping the run
def safe_answer(test):
    try:
        result = answer_question(test["question"], retrieved[test["id"]])
        result["error"] = ""
    except Exception as error:
        result = {"question": test["question"], "answer": "", "answer_readable": "", "not_found": False,
                  "cited_sources": "", "citations": "", "cited_chunk_ids": "", "invalid_citations": 0,
                  "retrieved_chunk_ids": ";".join(retrieved[test["id"]].chunk_id), "seconds": 0.0,
                  "model": LLM_MODEL, "prompt_version": PROMPT_VERSION, "context": "", "error": str(error)[:300]}
    return result


# test row + rag result -> one saved row (question info + answer + run settings)
def answer_row(test, result):
    row = dict(result)
    row.update({
        "id": test["id"],
        "split": test["split"],
        "kind": test["kind"],
        "topic": test["topic"],
        "bank": test["bank"],
        "fiscal_years": test["fiscal_years"],
        "answerable": test["answerable"] == "True",
        "expected_answer": test["expected_answer"],
        "quick_verdict": quick_verdict(test["id"], result) if not result["error"] else "ERROR",
        "temperature": TEMPERATURE,
        "top_k": len(retrieved[test["id"]]),
        "cost_usd": 0.0,   # local model -> no api cost
        "run_at": RUN_AT,
    })
    return row


answer_rows = []
start = time.time()
for number, test in enumerate(test_set.to_dict("records"), start=1):
    result = safe_answer(test)
    answer_rows.append(answer_row(test, result))
    print(f"{number:2}/{len(test_set)} {test['id']}  {result['seconds']:5.1f}s  {answer_rows[-1]['quick_verdict']}")
print(f"\ndone in {(time.time() - start) / 60:.1f} min, errors: {sum(1 for row in answer_rows if row['error'])}")

# save -> readable csv (no context) + full jsonl, key columns first
FRONT = ["id", "split", "kind", "question", "answer_readable", "expected_answer", "quick_verdict", "citations", "not_found"]
rag_answers = pd.DataFrame(answer_rows)
rag_answers = rag_answers[FRONT + [column for column in rag_answers.columns if column not in FRONT]]
rag_answers.drop(columns="context").to_csv(ANSWERS_CSV, index=False)
rag_answers.to_json(ANSWERS_JSONL, orient="records", lines=True)

# manual review sheet -> fill answer_correct / citation_correct with 1 or 0 (labels kept if the answer is unchanged)
REVIEW_COLUMNS = ["id", "split", "kind", "question", "answer_readable", "expected_answer", "quick_verdict", "citations"]
review = rag_answers[REVIEW_COLUMNS + ["answer"]].copy()
if REVIEW_CSV.exists():
    saved = pd.read_csv(REVIEW_CSV)[["id", "answer", "answer_correct", "citation_correct", "notes"]]
    review = review.merge(saved, on=["id", "answer"], how="left")
else:
    review["answer_correct"], review["citation_correct"], review["notes"] = None, None, ""
review.to_csv(REVIEW_CSV, index=False)
print(f"saved -> {ANSWERS_CSV.name}, {ANSWERS_JSONL.name}, {REVIEW_CSV.name} ({len(rag_answers)} rows)")


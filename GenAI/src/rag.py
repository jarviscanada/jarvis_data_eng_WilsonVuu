"""llm side of the rag pipeline shared by notebooks 04-06 (moved from notebook 03 sections 3-7).

everything is a plain function: pass in the llm client, the retriever and the prompt you want to use.
notebook 03 keeps its own copy; nb04 section 1 checks this file gives the same v2 prompt.
"""
import hashlib
import re
import time

import requests
from openai import OpenAI

from src.retrieval import retrieve_chunks

# llm -> lm studio on this mac (free, local, openai-compatible api); same settings as notebook 03
LLM_SERVER = "http://localhost:1234"
LLM_MODEL = "qwen2.5-7b-instruct-1m"   # identifier shown in lm studio -> model server
TEMPERATURE = 0                        # same question -> same answer (repeatable tests)
SEED = 42
MAX_ANSWER_TOKENS = 800                # room for a bullet list on broad questions
CONTEXT_WINDOW = 16384                 # lm studio context length (q05's prompt alone is ~8,400 tokens)

PROMPT_VERSION = "v2"
PROMPT_V2_FINGERPRINT = "6a104c8afd8df4227315773e9382140fe339ea8c"   # sha1 of the v2 text used for nb03's saved answers


# server address -> openai client pointed at lm studio (key unused locally, the client just needs one)
def connect_llm(server=LLM_SERVER):
    return OpenAI(base_url=f"{server}/v1", api_key="lm-studio")


# server up? -> our model in the list of available (downloaded) models
def check_server(llm, model=LLM_MODEL):
    available = [entry.id for entry in llm.models.list().data]
    print("server ok, available:", available)
    if model not in available:
        print(f"warning: {model} not found -> copy the exact identifier from lm studio")


# loaded context length -> warn if too small (lm studio resets it when the model is reloaded)
def check_context_length(server=LLM_SERVER, model=LLM_MODEL, need=CONTEXT_WINDOW):
    try:
        models = requests.get(f"{server}/api/v0/models", timeout=5).json()["data"]
    except Exception as error:   # older lm studio without this endpoint
        print("context length: can't check ->", error)
        return
    entry = next((item for item in models if item["id"] == model), {})
    length = entry.get("loaded_context_length")
    print(f"context length: {length} loaded (need {need})")
    if length and length < need:
        print("warning: reload the model in lm studio with a bigger context length (long prompts fail with error 400)")


# system + user prompt -> answer + token counts + time; response_format only sent when given (json output in nb04)
def ask_llm(llm, system_prompt, user_prompt, model=LLM_MODEL, max_tokens=MAX_ANSWER_TOKENS,
            temperature=TEMPERATURE, response_format=None):
    options = {"response_format": response_format} if response_format else {}
    start = time.time()
    response = llm.chat.completions.create(
        model=model,
        messages=[{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
        temperature=temperature,
        seed=SEED,
        max_tokens=max_tokens,
        **options,
    )
    return {
        "answer": (response.choices[0].message.content or "").strip(),
        "prompt_tokens": response.usage.prompt_tokens,
        "answer_tokens": response.usage.completion_tokens,
        "seconds": round(time.time() - start, 1),
        "finish_reason": response.choices[0].finish_reason,   # "length" -> answer was cut off
    }


# context -> the retrieved chunks as numbered sources [S1]..[S5] for the prompt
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
def count_tokens(retriever, text):
    return len(retriever["model"].tokenizer(text, add_special_tokens=False)["input_ids"])


# prompt v2 -> copied unchanged from notebook 03 section 5
NOT_FOUND = "Not found in the provided documents."

PROMPT_INTRO = (
    "You answer questions about Canadian bank annual reports and annual information forms (AIF).\n"
    "Use ONLY the numbered sources in the user message. Do not use outside knowledge."
)

# one rule per item -> numbered in the prompt; comment = trap it guards against
PROMPT_RULES = [
    # bank + year (h29 two years, h25 no year)
    "Bank and year: use only sources for the bank and fiscal year(s) the question asks about. "
    "If it names two years, answer both. If it names no year, use the latest year in the sources and say which year.",
    # prior-year comparatives (h19, q03)
    "Prior-year columns: reports show last year's figures next to this year's "
    '(a 2025 table has a 2024 column, and text often says "compared with fiscal 2023"). '
    "Before writing any number, check that its column or sentence is for the year asked. "
    "Never write a figure from the comparison year.",
    # segment vs whole bank (h16)
    "Whole bank: give the consolidated (total bank) figure unless the question names a segment. "
    'Segment tables such as "Canadian Banking" or "Wealth Management" are not the bank total.',
    # targets + multi-year averages (q01)
    "Targets and averages: ignore targets, objectives and multi-year averages unless the question asks for them.",
    # reported vs adjusted (h16, q03)
    "Reported vs adjusted: give only the reported figure. Mention an adjusted figure only if the question asks for it.",
    # rounded vs exact (h16)
    "Exact numbers: copy numbers and units exactly as written. "
    "Prefer the exact figure (e.g. $7,758 million) over a rounded one (e.g. $7.8 Bn). Do not calculate, convert or round.",
    # citations
    "Citations: after every fact, cite its source id in square brackets, e.g. [S3]. Cite only sources you used.",
    # unanswerable (h30)
    f"Not found: if the sources do not contain the answer, reply exactly: {NOT_FOUND}\n   Write nothing else in that case.",
    # format
    "Format: for a single figure, answer in 1-2 sentences. "
    "For a list or description, use short bullet points (at most 8), each with its citation.",
    # no unasked extras (q03)
    "Answer only what is asked. Do not add extra figures, comparisons or context the question did not ask for.",
]


# intro + rules -> system prompt text
def build_system_prompt(intro, rules):
    numbered = [f"{number}. {rule}" for number, rule in enumerate(rules, start=1)]
    return intro + "\n\nRules:\n" + "\n".join(numbered)


# question + context -> user message (sources first, question last -> small models follow what they read last)
def build_user_prompt(question, context):
    return f"Sources:\n\n{context}\n\n===\n\nQuestion: {question}\nAnswer using only the sources above and follow the rules."


SYSTEM_PROMPT_V2 = build_system_prompt(PROMPT_INTRO, PROMPT_RULES)


# prompt text -> sha1 (any edit = a new prompt version)
def prompt_fingerprint(text):
    return hashlib.sha1(text.encode()).hexdigest()


# citations -> [S#] in the answer mapped back to [bank, document, page]
CITATION_GROUP = re.compile(r"\[([^\[\]]*\bS\d+\b[^\[\]]*)\]")   # matches [S2] and [S1, S3]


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
# defaults = notebook 03's v2 setup; nb04 passes other prompts / user-prompt builders to compare versions
# final_answer -> optional function: raw reply -> the part the reader sees (cot drops its reasoning, json keeps "answer")
def answer_question(llm, retriever, question, chunks_table=None, system_prompt=SYSTEM_PROMPT_V2,
                    prompt_version=PROMPT_VERSION, user_prompt_builder=build_user_prompt,
                    model=LLM_MODEL, response_format=None, max_tokens=MAX_ANSWER_TOKENS, final_answer=None):
    if chunks_table is None:
        chunks_table = retrieve_chunks(retriever, question)
    records = chunks_table.to_dict("records")
    context = build_context(chunks_table)
    reply = ask_llm(llm, system_prompt, user_prompt_builder(question, context), model=model,
                    max_tokens=max_tokens, response_format=response_format)
    answer = final_answer(reply["answer"]) if final_answer else reply["answer"]
    numbers = cited_numbers(answer)
    valid = [number for number in numbers if 1 <= number <= len(records)]
    return {
        "question": question,
        "answer": answer,
        "raw_answer": reply["answer"],
        "answer_readable": readable_answer(answer, records),
        "not_found": answer.strip() == NOT_FOUND,
        "cited_sources": ";".join(f"S{number}" for number in numbers),
        "citations": "; ".join(citation(records[number - 1]) for number in valid),
        "cited_chunk_ids": ";".join(records[number - 1]["chunk_id"] for number in valid),
        "retrieved_chunk_ids": ";".join(chunks_table.chunk_id),
        "invalid_citations": len(numbers) - len(valid),
        "prompt_tokens": reply["prompt_tokens"],
        "answer_tokens": reply["answer_tokens"],
        "seconds": reply["seconds"],
        "finish_reason": reply["finish_reason"],
        "model": model,
        "prompt_version": prompt_version,
        "context": context,
    }


# answer -> quick automatic verdict (key value present? not found when it should be?)
def quick_verdict(result, answerable, evidence):
    if not answerable:
        return "pass" if result["not_found"] else "FAIL: should say Not found"
    if result["not_found"]:
        return "FAIL: said Not found"
    if evidence and re.search(evidence, result["answer"]):
        return "pass: key value found"
    return "check by hand"

"""nb04's best configuration as functions, for notebook 06 (moved from notebook 04 sections 2a, 2c, 4, 5, 6).

copied word for word from notebook 04 (which keeps its own copy, like nb03 vs src/rag.py), plus one switch:
search="mmr" -> same pipeline, but mmr (nb02's settings) picks the 5 chunks instead of top-k (= nb06 config b).
call setup_final(llm, retriever, root) once, then answer_final(question, search).
"""
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

from src import rag
from src.retrieval import (BANK_ALIASES, SKIP_SHORT_TEXT_UNDER, TOP_K, embed_query, field_condition, find_banks,
                           find_years, hit_row, question_filter, search_top_k)

MMR_FETCH_K = 25     # mmr picks its 5 from the 25 closest chunks (nb02)
MMR_LAMBDA = 0.7     # 1 = only relevance, 0 = only variety (nb02, brief's value)
STATE = {}           # llm, retriever, plans path; filled by setup_final()

# few-shot -> v2 rules + 3 worked examples (made-up bank, never from the test set)
FEW_SHOT_EXAMPLES = """Examples (a made-up bank, only to show the style; never use their numbers):

Example 1
Sources:
[S1] MPL, Annual Report 2025, p. 40 | MD&A > Financial highlights
| ($ millions) | 2025 | 2024 |
|---|---|---|
| Net income (reported) | 5,412 | 5,108 |
| Adjusted net income | 5,690 | 5,301 |
[S2] MPL, Annual Report 2025, p. 52 | MD&A > Personal Banking
Personal Banking net income was $2,104 million in 2025, up 4% from $2,023 million.
Question: What was Maple Bank's net income in fiscal 2025?
Answer: Maple Bank's reported net income for fiscal 2025 was $5,412 million [S1].

Example 2
Sources:
[S1] MPL, Annual Report 2024, p. 61 | Risk Management > Top and emerging risks
Our top and emerging risks include geopolitical uncertainty, cyber and data security, and climate change.
[S2] MPL, Annual Report 2024, p. 62 | Risk Management > Top and emerging risks > Third-party risk
Reliance on outside vendors for critical services exposes us to third-party risk.
Question: What top risks does Maple Bank identify in its 2024 annual report?
Answer:
- Geopolitical uncertainty [S1]
- Cyber and data security [S1]
- Climate change [S1]
- Third-party risk from relying on outside vendors [S2]

Example 3
Sources:
[S1] MPL, AIF 2025, p. 8 | Other > Dividends
Dividends declared per common share were $3.10 in 2025 and $2.96 in 2024.
Question: How many branches did Maple Bank open in Chile in 2025?
Answer: Not found in the provided documents."""

FEW_SHOT_PROMPT = rag.SYSTEM_PROMPT_V2 + "\n\n" + FEW_SHOT_EXAMPLES
FINAL_MAX_TOKENS = 800
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")

BANK_CODES = list(BANK_ALIASES)
REPORT_SECTIONS = ["MD&A", "Risk Management", "Capital Management", "Financial Statements", "Notes", "Governance",
                   "Capital Structure", "Legal & Regulatory", "Business", "Risk Factors", "Front Matter", "Other"]
TOP_RISKS_HEADING = "Top and emerging risks"

PLAN_PROMPT = """You turn a question about Canadian bank reports into a search plan. Do not answer the question.
Banks in the data: RBC (Royal Bank of Canada), TD (Toronto-Dominion Bank), BMO (Bank of Montreal), BNS (Scotiabank, Bank of Nova Scotia), CIBC (Canadian Imperial Bank of Commerce). Fiscal years: 2024, 2025. Documents: Annual Report and Annual Information Form (AIF).
Return JSON:
- "search_query": the question rewritten in English as one clear search query, using the words a bank annual report would use (e.g. "emerging threats" -> "top and emerging risks", "how much did it earn" -> "net income"). Keep the bank and the years.
- "banks": codes of the banks the question names; "OTHER" for any bank not in the list; [] if it names none.
- "years": fiscal years the question names; [] if it names none.
- "top_risks": true only if the question asks for a bank's top, key or emerging risks or threats in general.
- "section": the report section most likely to hold the answer, or "any" if unsure."""

COVERED_BANKS = "RBC, TD, BMO, Scotiabank and CIBC"
OUT_OF_SCOPE_ANSWER = f"{rag.NOT_FOUND} These documents only cover {COVERED_BANKS}."


# llm + retriever + project root -> pipeline ready (plan schema needs the years we have)
def setup_final(llm, retriever, root):
    STATE["llm"] = llm
    STATE["retriever"] = retriever
    STATE["plans_path"] = Path(root) / "reports" / "nb04_prompts/query_plans.jsonl"
    plan_schema = {
        "type": "object",
        "properties": {
            "search_query": {"type": "string"},
            "banks": {"type": "array", "items": {"type": "string", "enum": BANK_CODES + ["OTHER"]}},
            "years": {"type": "array", "items": {"type": "integer", "enum": retriever["available_years"]}},
            "top_risks": {"type": "boolean"},
            "section": {"type": "string", "enum": ["any"] + REPORT_SECTIONS},
        },
        "required": ["search_query", "banks", "years", "top_risks", "section"],
        "additionalProperties": False,
    }
    STATE["plan_format"] = {"type": "json_schema", "json_schema": {"name": "search_plan", "strict": True, "schema": plan_schema}}


# question -> llm search plan (+ seconds); saved by question text so edge cases can reuse it
def plan_query(question):
    reply = rag.ask_llm(STATE["llm"], PLAN_PROMPT, f"Question: {question}", max_tokens=300, response_format=STATE["plan_format"])
    plan = json.loads(reply["answer"])
    plan.update({"question": question, "seconds": reply["seconds"]})
    return plan


# saved plans -> {question: plan}
def load_plans():
    path = STATE["plans_path"]
    if not path.exists():
        return {}
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return {row["question"]: row for row in rows}


# questions -> plans (asks only new questions, saves all)
def get_plans(questions):
    plans = load_plans()
    new = [question for question in questions if question not in plans]
    for question in new:
        plans[question] = plan_query(question)
    if new:
        STATE["plans_path"].write_text("\n".join(json.dumps(plan, ensure_ascii=False) for plan in plans.values()) + "\n")
    return plans


# conditions -> one chromadb filter (none, one, or all of them)
def combine(conditions):
    if not conditions:
        return None
    if len(conditions) == 1:
        return conditions[0]
    return {"$and": conditions}


# question + plan -> bank codes (regex first, llm only if regex finds none)
def pick_banks(question, plan):
    return find_banks(question) or [bank for bank in plan["banks"] if bank in BANK_CODES]


# question + plan -> fiscal years (regex first, llm only if regex finds none)
def pick_years(question, plan):
    years = STATE["retriever"]["available_years"]
    return find_years(question, years) or [year for year in plan["years"] if year in years]


# question + plan -> chromadb filter
def hybrid_filter(question, plan):
    conditions = []
    years = pick_years(question, plan)
    banks = pick_banks(question, plan)
    if years:
        conditions.append(field_condition("fiscal_year", years))
    if banks:
        conditions.append(field_condition("bank", banks))
    if plan["top_risks"]:
        conditions.append({"parent_heading": TOP_RISKS_HEADING})
    if SKIP_SHORT_TEXT_UNDER:
        conditions.append({"$or": [{"chunk_type": "table"}, {"token_count": {"$gte": SKIP_SHORT_TEXT_UNDER}}]})
    return combine(conditions)


# mmr -> from the closest fetch_k chunks, pick k that are relevant but not repeats of each other (nb02's search_mmr)
def search_mmr(retriever, question, k=TOP_K, fetch_k=MMR_FETCH_K, mmr_lambda=MMR_LAMBDA, where=None):
    query_vector = embed_query(retriever, question)
    result = retriever["collection"].query(query_embeddings=[query_vector.tolist()], n_results=fetch_k, where=where,
                                           include=["metadatas", "embeddings", "documents"])
    candidates = np.array(result["embeddings"][0])
    if len(candidates) == 0:
        return pd.DataFrame()
    relevance = candidates @ query_vector
    selected = []
    while len(selected) < min(k, len(candidates)):
        best_position, best_score = None, -np.inf
        for position in range(len(candidates)):
            if position in selected:
                continue
            redundancy = max((float(candidates[position] @ candidates[chosen]) for chosen in selected), default=0.0)
            score = mmr_lambda * relevance[position] - (1 - mmr_lambda) * redundancy
            if score > best_score:
                best_position, best_score = position, score
        selected.append(best_position)
    rows = []
    for rank, position in enumerate(selected, start=1):
        rows.append(hit_row(rank, result["ids"][0][position], relevance[position], result["metadatas"][0][position],
                            result["documents"][0][position]))
    return pd.DataFrame(rows)


# search name + text + filter -> chunks with full text
def search(search_name, text, where):
    if search_name == "mmr":
        return search_mmr(STATE["retriever"], text, where=where)
    return search_top_k(STATE["retriever"], text, where=where, with_text=True)


# search text + filter -> top-5 chunks; fewer than 3 found -> fall back to nb02's regex filter
def search_with_fallback(search_text, where, question, search_name="top-k"):
    found = search(search_name, search_text, where)
    if len(found) >= 3:
        return found, False
    regex_where = question_filter(question, STATE["retriever"]["available_years"])
    return search(search_name, search_text, regex_where), True


# question + plan -> 5 chunks with the hybrid filter (fallback to regex if fewer than 3)
def retrieve_hybrid(question, plan, search_name="top-k"):
    return search_with_fallback(question, hybrid_filter(question, plan), question, search_name)


# answer -> lines without any [S#] (headers ending in ":" and Not found don't count)
def uncited_lines(answer):
    if answer.strip() == rag.NOT_FOUND:
        return 0
    count = 0
    for line in answer.splitlines():
        line = line.strip()
        if line and not line.endswith(":") and not rag.CITATION_GROUP.search(line):
            count += 1
    return count


# answer + context -> numbers in the answer that never appear in the 5 chunks
def numbers_outside_context(answer, context):
    text = rag.CITATION_GROUP.sub("", answer)
    missing = []
    for number in NUMBER.findall(text):
        number = number.rstrip(",.")
        if number and number not in context and number not in missing:
            missing.append(number)
    return missing


# question + plan -> names only a bank we don't have?
def out_of_scope(question, plan):
    return "OTHER" in plan["banks"] and not pick_banks(question, plan)


# rag result + its chunks -> {answer, sources, confidence, caveats} from real chunk metadata + code checks
def structured_answer(result, records, plan):
    sources = []
    for number in rag.cited_numbers(result["answer"]):
        if 1 <= number <= len(records):
            chunk = records[number - 1]
            sources.append({"source_id": f"S{number}", "bank": chunk["bank"],
                            "document": rag.DOC_SHORT.get(chunk["document_type"], chunk["document_type"]),
                            "section": chunk["section"], "year": int(chunk["fiscal_year"]),
                            "pages": rag.page_label(chunk["page_start"], chunk["page_end"])})
    caveats = []
    if result["invalid_citations"]:
        caveats.append("cites a source that doesn't exist")
    if uncited_lines(result["answer"]):
        caveats.append("some lines have no citation")
    missing = numbers_outside_context(result["answer"], result["context"])
    if missing:
        caveats.append("numbers not found in the sources: " + ", ".join(missing))
    if plan["top_risks"]:
        caveats.append("list built from the top 5 chunks, may be incomplete")
    if result["not_found"]:
        confidence = "low"
    elif caveats:
        confidence = "medium"
    else:
        confidence = "high"
    return {"answer": result["answer"], "sources": sources, "confidence": confidence, "caveats": caveats}


# out-of-scope question -> answer row without calling the answer llm
def out_of_scope_result(question):
    return {"question": question, "answer": OUT_OF_SCOPE_ANSWER, "raw_answer": "", "answer_readable": OUT_OF_SCOPE_ANSWER,
            "not_found": True, "cited_sources": "", "citations": "", "cited_chunk_ids": "", "retrieved_chunk_ids": "",
            "invalid_citations": 0, "prompt_tokens": 0, "answer_tokens": 0, "seconds": 0.0, "finish_reason": "out of scope",
            "model": rag.LLM_MODEL, "prompt_version": "final", "context": "", "error": ""}


# question -> final answer (plan, retrieval, prompt, json); search "top-k" = nb04 final, "mmr" = nb06 config b
def answer_final(question, search_name="top-k"):
    plan = get_plans([question])[question]
    if out_of_scope(question, plan):
        result = out_of_scope_result(question)
        result["structured"] = {"answer": OUT_OF_SCOPE_ANSWER, "sources": [], "confidence": "low",
                                "caveats": [f"names a bank outside the data ({COVERED_BANKS} only)"]}
        result["plan"] = plan
        return result
    chunks, fell_back = retrieve_hybrid(question, plan, search_name)
    result = rag.answer_question(STATE["llm"], STATE["retriever"], question, chunks, system_prompt=FEW_SHOT_PROMPT,
                                 prompt_version="final" if search_name == "top-k" else f"final-{search_name}",
                                 user_prompt_builder=rag.build_user_prompt, max_tokens=FINAL_MAX_TOKENS)
    result.update({"error": "", "plan": plan, "fell_back": fell_back, "search": search_name,
                   "structured": structured_answer(result, chunks.to_dict("records"), plan)})
    return result

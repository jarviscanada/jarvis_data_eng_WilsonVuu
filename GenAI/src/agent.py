"""agent pieces shared by notebooks 05 (plain python) and 05b (langchain create_agent): v2 prompt, questions, checks.

copied word for word from notebook 05 (which keeps its own copy, like nb03 vs src/rag.py) so 05b runs the identical text.
"""
import re

PRICE_IN, PRICE_OUT = 0.15, 0.60   # gpt-4o-mini usd per 1m tokens (nov 2026), for the cost estimate only

AGENT_PROMPT_V2 = """You are a compliance analyst for Canadian bank filings.
Data: annual reports and annual information forms (AIF) of RBC, TD, BMO, BNS (Scotiabank) and CIBC for fiscal 2024 and 2025. There are no 2023 or quarterly reports, but the reports include prior-year comparatives and quarterly tables (e.g. "quarterly financial highlights", "selected quarterly information").

Rules:
1. Evidence only: use ONLY facts written in the tool results. No outside knowledge, no guessing.
2. Citations: after every fact, copy its source label exactly as shown, e.g. [RBC, Annual Report 2025, p. 74]. Cite only labels that appear in the tool results.
3. Not found: never state something the tool results don't support. Say plainly what you could not find (e.g. "no mention of OSFI E-23 found for BNS").
4. Periods and segments: check the year or quarter of every number ("compared to" = the earlier period). A passage marked "segment: ..." is one business line, not the whole bank.
5. Plan: call get_filing_list at most once, and only if unsure what exists. To compare banks, call compare_sections once with all the banks. For a bank's top and emerging risks, use get_section (one call per bank and year). For figures by quarter, search for the quarterly table.
6. Cover every bank and year the question asks about before answering.
7. Budget: every tool result ends with the steps left. Answer before they run out.

Before each tool call, write one short line starting with "Thought:".
When you are done, write "Final answer:" and then a short, structured answer with a source label after every fact."""

FINAL_MARKER = re.compile(r"\**\s*final answer\s*\**\s*:\s*\**", re.IGNORECASE)


# raw reply -> only the answer (text after the last "Final answer:", no "Thought:" lines)
def clean_final(text):
    parts = FINAL_MARKER.split(text or "")
    answer = parts[-1] if len(parts) > 1 else (text or "")
    lines = [line for line in answer.splitlines() if not line.strip().lower().startswith("thought:")]
    return "\n".join(lines).strip()


AGENT_QUESTIONS = {
    "a1": "What new risks did RBC add in 2025 that were not in 2024?",
    "a2": "How does TD's credit risk language compare to BMO's in their most recent annual reports?",
    "a3": "Which of the Big Five banks has the most detailed climate risk disclosure?",
    "a4": "How did Scotiabank's provision for credit losses change over the past 4 quarters?",
    "a5": "Which banks mention AI risk or OSFI E-23 in their most recent filings?",
    "q09": "What are CIBC's top and emerging risks in 2025?",
    "h12": "What are the top risks TD identifies in its 2024 annual report?",
    # agent holdout -> written after v2's fixes, never looked at while fixing (honest check that v2 generalizes)
    "x1": "How did BMO's top risks change from 2024 to 2025?",
    "x2": "Compare RBC's and CIBC's cyber risk disclosures in their 2025 annual reports.",
    "x3": "Which banks list third-party risk among their top and emerging risks in 2025?",
    "x4": "What was TD's U.S. Retail provision for credit losses in fiscal 2025?",
}
AGENT_SPLIT = {key: "holdout" if key.startswith("x") else "tuned" for key in AGENT_QUESTIONS}

LABEL_GROUP = re.compile(r"\[([^\[\]]+)\]")   # [one label] or [label; label]
LABEL_TEXT = re.compile(r"^(?:RBC|TD|BMO|BNS|CIBC), (?:Annual Report|AIF) \d{4}, pp?\. [\d-]+$")


# answer -> its source labels, one by one (also when several share a bracket: [TD, ...; BMO, ...])
def answer_labels(answer):
    labels = []
    for group in LABEL_GROUP.findall(answer or ""):
        for part in group.split(";"):
            part = part.strip()
            if LABEL_TEXT.match(part) and f"[{part}]" not in labels:
                labels.append(f"[{part}]")
    return labels


# answer + tool results -> (labels in the answer, labels that appear in some tool result)
def grounding(answer, observations):
    seen = "\n".join(observation or "" for observation in observations)
    labels = answer_labels(answer)
    return labels, [label for label in labels if label in seen]


# tokens -> estimated usd if the same run went to gpt-4o-mini
def cost_gpt4o_mini(tokens_in, tokens_out):
    return round(tokens_in / 1e6 * PRICE_IN + tokens_out / 1e6 * PRICE_OUT, 5)

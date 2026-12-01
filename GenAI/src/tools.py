"""agent tools shared by notebooks 05 (plain python) and 05b (langgraph): plain functions, text in -> text out.

call setup_tools(retriever, root) once, then the tools (or run_tool for an llm tool call).
every chunk comes back with a source label like [RBC, Annual Report 2025, p. 74] so the agent can cite it.
"""
import json
import re
from pathlib import Path

import pandas as pd

from src.rag import DOC_SHORT, citation
from src.retrieval import BANK_ALIASES, SKIP_SHORT_TEXT_UNDER, search_top_k
from src.segments import build_chunk_segments

MAX_CHUNK_CHARS = 1500          # one chunk in a search result (~400 tokens)
MAX_OUTLINE_CHARS = 160         # one line of a section outline
MAX_OUTLINE_LINES = 6           # sub-headings / paragraph starts per passage in an outline
PARAGRAPH_START_WORDS = 10      # passage with no specific sub-heading -> first words of each paragraph (rbc puts risk names there)
MAX_COMPARE_CHARS = 900         # one chunk in a side-by-side comparison
MAX_OBSERVATION_CHARS = 9000    # whole tool result (~2,500 tokens) -> keeps the agent's history under 16k
TOP_RISKS_HEADING = "Top and emerging risks"
DOC_TYPES = {"Annual Report": "Annual Report", "AIF": "Annual Information Form"}
GENERIC_HEADING = re.compile(r"top (?:&|and) emerging risks|risks that may affect future results", re.I)

STATE = {}   # retriever + filing index, filled by setup_tools()


# retriever + project root -> tools ready to use (builds the chunk -> business segment lookup once)
def setup_tools(retriever, root):
    root = Path(root)
    segments_path = root / "data" / "processed" / "chunk_segments.csv"
    segments = pd.read_csv(segments_path, keep_default_na=False) if segments_path.exists() else build_chunk_segments(root)
    STATE["retriever"] = retriever
    STATE["filing_index"] = pd.read_csv(root / "data" / "processed" / "filing_index.csv")
    STATE["years"] = retriever["available_years"]
    STATE["segments"] = dict(zip(segments.chunk_id, segments.segment))


# "Scotiabank" / "bns" / "Bank of Nova Scotia" -> "BNS" (None if not one of the five)
def bank_code(bank):
    if not bank:
        return None
    text = str(bank).strip().lower()
    for code, aliases in BANK_ALIASES.items():
        if text == code.lower() or any(text == alias.lower() for alias in aliases):
            return code
    return None


# "2025" / 2025 / "FY2025" -> 2025 (None if missing or not a year we have)
def fiscal_year(year):
    if year in (None, ""):
        return None
    digits = "".join(character for character in str(year) if character.isdigit())
    if len(digits) == 4 and int(digits) in STATE["years"]:
        return int(digits)
    return None


# banks we have -> one line for error messages
def known_banks():
    return "RBC, TD, BMO, BNS (Scotiabank), CIBC"


# text -> cut to a length, marked when cut
def cut(text, limit):
    text = str(text).strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + " [...]"


# conditions -> one chromadb filter
def combine(conditions):
    if not conditions:
        return None
    if len(conditions) == 1:
        return conditions[0]
    return {"$and": conditions}


# bank / year / document type -> chromadb conditions (short text stubs skipped, like nb02)
def filter_conditions(code=None, year=None, doc_type=None):
    conditions = []
    if code:
        conditions.append({"bank": code})
    if year:
        conditions.append({"fiscal_year": year})
    if doc_type:
        conditions.append({"document_type": DOC_TYPES[doc_type]})
    if SKIP_SHORT_TEXT_UNDER:
        conditions.append({"$or": [{"chunk_type": "table"}, {"token_count": {"$gte": SKIP_SHORT_TEXT_UNDER}}]})
    return conditions


# chunk -> "[BNS, Annual Report 2025, p. 49] MD&A > segment: Canadian Banking > heading" + text
def chunk_block(chunk, limit):
    segment = STATE.get("segments", {}).get(chunk["chunk_id"], "")
    parts = [chunk["section"], f"segment: {segment}" if segment else "", chunk.get("parent_heading", ""), chunk["heading"]]
    path = " > ".join(part for part in parts if part)
    return f"{citation(chunk)} {path}\n{cut(chunk['text'], limit)}"


# tool 1: which documents exist (optionally for one bank / year)
def get_filing_list(bank=None, year=None):
    table = STATE["filing_index"]
    code, year_number = bank_code(bank), fiscal_year(year)
    if bank and not code:
        return f"Unknown bank '{bank}'. The data only covers {known_banks()}."
    if code:
        table = table[table.bank == code]
    if year_number:
        table = table[table.fiscal_year == year_number]
    lines = [f"{row.bank} | {DOC_SHORT.get(row.doc_type, row.doc_type)} | fiscal {row.fiscal_year} (year end {row.period_end}) | {row.pages} pages"
             for row in table.itertuples()]
    note = (f"Fiscal years available: {', '.join(str(year) for year in STATE['years'])}. "
            "No 2023 or quarterly reports, but annual reports show prior-year comparatives and some quarterly tables.")
    return "\n".join(lines + [note]) if lines else "No documents match. " + note


# tool 2: semantic search, optionally filtered by bank / year / document type
def search_filings(query, bank=None, year=None, doc_type=None, k=5):
    code, year_number = bank_code(bank), fiscal_year(year)
    if bank and not code:
        return f"Unknown bank '{bank}'. The data only covers {known_banks()}."
    if doc_type and doc_type not in DOC_TYPES:
        return f"Unknown doc_type '{doc_type}'. Use one of: {', '.join(DOC_TYPES)}."
    where = combine(filter_conditions(code, year_number, doc_type))
    found = search_top_k(STATE["retriever"], query, k=min(int(k or 5), 8), where=where, with_text=True)
    if found.empty:
        return "No matching passages."
    return "\n\n---\n\n".join(chunk_block(chunk, MAX_CHUNK_CHARS) for chunk in found.to_dict("records"))


# tool 3: outline of a bank's whole "Top and emerging risks" section (one line per chunk, in page order)
def get_section(bank, year):
    code, year_number = bank_code(bank), fiscal_year(year)
    if not code:
        return f"Unknown bank '{bank}'. The data only covers {known_banks()}."
    if not year_number:
        return f"Unknown year '{year}'. Use one of: {', '.join(str(year) for year in STATE['years'])}."
    where = combine([{"bank": code}, {"fiscal_year": year_number}, {"parent_heading": TOP_RISKS_HEADING}])
    result = STATE["retriever"]["collection"].get(where=where, include=["metadatas", "documents"])
    chunks = [dict(metadata, chunk_id=chunk_id, text=text)
              for chunk_id, metadata, text in zip(result["ids"], result["metadatas"], result["documents"])]
    if not chunks:
        return f"No '{TOP_RISKS_HEADING}' section found for {code} {year_number}."
    chunks.sort(key=chunk_order)
    lines = [f"{citation(chunk)} " + " | ".join(outline_items(chunk["text"])) for chunk in chunks]
    return (f"{code} {year_number} '{TOP_RISKS_HEADING}' section, {len(chunks)} passages "
            "(risk names = sub-headings, or the first words of each paragraph):\n" + "\n".join(lines))


# passage text -> its specific sub-headings; if it has none, the first words of each paragraph
def outline_items(text):
    headings, paragraphs = [], []
    for block in str(text).split("\n\n"):
        block = block.strip()
        if block.startswith("#"):
            heading = block.lstrip("#").strip()
            if heading and not GENERIC_HEADING.search(heading):
                headings.append(heading)
        elif block and not block.startswith("|"):
            paragraphs.append(" ".join(block.split()[:PARAGRAPH_START_WORDS]) + " ...")
    items = headings or paragraphs or [first_text_line(text)]
    return [cut(item, MAX_OUTLINE_CHARS) for item in items[:MAX_OUTLINE_LINES]]


# chunk -> sort key (page, then chunk number)
def chunk_order(chunk):
    return (chunk["page_start"], chunk["chunk_id"])


# chunk text -> first line that isn't a markdown heading
def first_text_line(text):
    for line in str(text).splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            return line
    return str(text).strip()


# tool 4: the same topic searched in several banks, side by side (top 2 passages each)
def compare_sections(topic, banks, year=None, per_bank=2):
    if isinstance(banks, str):
        banks = [part.strip() for part in banks.replace(";", ",").split(",")]
    year_number = fiscal_year(year) or max(STATE["years"])
    blocks = []
    for bank in banks:
        code = bank_code(bank)
        if not code:
            blocks.append(f"## {bank}\nUnknown bank. The data only covers {known_banks()}.")
            continue
        where = combine(filter_conditions(code, year_number, "Annual Report"))
        found = search_top_k(STATE["retriever"], topic, k=min(int(per_bank or 2), 3), where=where, with_text=True)
        passages = [chunk_block(chunk, MAX_COMPARE_CHARS) for chunk in found.to_dict("records")]
        blocks.append(f"## {code} (Annual Report {year_number})\n" + ("\n\n".join(passages) or "No matching passages."))
    return "\n\n".join(blocks)


TOOL_FUNCTIONS = {
    "get_filing_list": get_filing_list,
    "search_filings": search_filings,
    "get_section": get_section,
    "compare_sections": compare_sections,
}

BANK_PROPERTY = {"type": "string", "enum": ["RBC", "TD", "BMO", "BNS", "CIBC"],
                 "description": "bank code; Scotiabank = BNS"}
YEAR_PROPERTY = {"type": "integer", "enum": [2024, 2025], "description": "fiscal year (2025 = most recent)"}

# openai function-calling schemas -> what the llm sees about each tool
TOOL_SCHEMAS = [
    {"type": "function", "function": {
        "name": "get_filing_list",
        "description": "List the filings in the database (bank, document, fiscal year). Use it to check what exists before searching.",
        "parameters": {"type": "object", "properties": {"bank": BANK_PROPERTY, "year": YEAR_PROPERTY}, "required": []}}},
    {"type": "function", "function": {
        "name": "search_filings",
        "description": "Semantic search over the filings. Returns up to k passages with source labels. Use for specific facts, figures and tables.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "what to look for, in the words a bank report would use"},
            "bank": BANK_PROPERTY, "year": YEAR_PROPERTY,
            "doc_type": {"type": "string", "enum": list(DOC_TYPES), "description": "Annual Report or AIF"},
            "k": {"type": "integer", "description": "number of passages, 1-8 (default 5)"}},
            "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "get_section",
        "description": "Outline of one bank's whole 'Top and emerging risks' section for a year: every risk heading with its first line. Use for full lists of top or emerging risks and to compare risk lists across years.",
        "parameters": {"type": "object", "properties": {"bank": BANK_PROPERTY, "year": YEAR_PROPERTY}, "required": ["bank", "year"]}}},
    {"type": "function", "function": {
        "name": "compare_sections",
        "description": "Search the same topic in several banks' annual reports and show the top passages per bank side by side. Use to compare banks.",
        "parameters": {"type": "object", "properties": {
            "topic": {"type": "string", "description": "topic to compare, e.g. 'credit risk management' or 'climate risk'"},
            "banks": {"type": "array", "items": BANK_PROPERTY, "description": "banks to compare"},
            "year": YEAR_PROPERTY,
            "per_bank": {"type": "integer", "description": "passages per bank, 1-3 (default 2)"}},
            "required": ["topic", "banks"]}}},
]


# llm tool call (name + json arguments) -> tool result text, capped (errors come back as text so the agent can recover)
def run_tool(name, arguments):
    if name not in TOOL_FUNCTIONS:
        return f"Error: unknown tool '{name}'. Tools: {', '.join(TOOL_FUNCTIONS)}."
    try:
        kwargs = json.loads(arguments) if isinstance(arguments, str) else dict(arguments or {})
    except json.JSONDecodeError as error:
        return f"Error: arguments are not valid JSON ({error})."
    try:
        result = TOOL_FUNCTIONS[name](**kwargs)
    except TypeError as error:
        return f"Error: wrong arguments for {name} ({error})."
    except Exception as error:
        return f"Error in {name}: {error}"
    return cut(result, MAX_OBSERVATION_CHARS)

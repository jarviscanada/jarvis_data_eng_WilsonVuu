"""query-side retrieval shared by notebooks 03-06 (moved from notebook 02 section 8)."""
import re
from pathlib import Path

import chromadb
import pandas as pd
from sentence_transformers import SentenceTransformer

# same settings as notebook 02 -> changing one here changes every notebook that imports it
EMBEDDING_MODEL = "Qwen/Qwen3-Embedding-0.6B"
QUERY_PROMPT = "query"          # qwen3 search instruction, added to questions only
MAX_TOKENS = 3072
COLLECTION_NAME = "filing_chunks_qwen3"
TOP_K = 5
SKIP_SHORT_TEXT_UNDER = 60      # short text stubs out, tables kept; 0 = off

# bank nicknames -> bank code (questions say "Scotiabank", chunks say "Bank of Nova Scotia (BNS)")
BANK_ALIASES = {
    "BNS": ["Scotiabank", "Scotia", "Bank of Nova Scotia", "BNS"],
    "RBC": ["Royal Bank of Canada", "Royal Bank", "RBC"],
    "TD": ["Toronto-Dominion", "TD Bank", "TD"],
    "BMO": ["Bank of Montreal", "BMO"],
    "CIBC": ["Canadian Imperial Bank of Commerce", "CIBC"],
}

# section names in questions -> parent_heading values (prototype, replaced by llm query understanding in nb04)
SECTION_ALIASES = {
    "Top and emerging risks": [r"top (?:and|&) emerging risks?", r"\bemerging risks?\b", r"\btop risks\b"],
}


# project root -> everything a search needs, in one dict (model, collection, bank names, years)
def load_retriever(root):
    root = Path(root)
    filing_index = pd.read_csv(root / "data" / "processed" / "filing_index.csv")
    model = SentenceTransformer(EMBEDDING_MODEL)
    model.max_seq_length = MAX_TOKENS
    client = chromadb.PersistentClient(path=str(root / "models" / "chroma"))
    return {
        "model": model,
        "collection": client.get_collection(COLLECTION_NAME),
        "bank_names": dict(zip(filing_index.bank, filing_index.bank_name)),
        "available_years": sorted(int(year) for year in filing_index.fiscal_year.unique()),
    }


# question -> bank codes it mentions (whole words, any case)
def find_banks(question):
    found = []
    for code, aliases in BANK_ALIASES.items():
        for alias in aliases:
            if re.search(rf"\b{re.escape(alias)}\b", question, re.IGNORECASE):
                found.append(code)
                break
    return found


# question -> fiscal years it mentions ("2025", "fiscal 2024", "FY2025"), only years we have
def find_years(question, available_years):
    years = []
    for match in re.findall(r"\b(?:FY\s?|F)?(20\d{2})\b", question, re.IGNORECASE):
        year = int(match)
        if year in available_years and year not in years:
            years.append(year)
    return years


# question -> parent sections it names
def find_sections(question):
    found = []
    for parent, patterns in SECTION_ALIASES.items():
        for pattern in patterns:
            if re.search(pattern, question, re.IGNORECASE):
                found.append(parent)
                break
    return found


# values -> one chromadb condition (one value = equal, several = any of them)
def field_condition(field, values):
    if len(values) == 1:
        return {field: values[0]}
    return {field: {"$in": values}}


# question -> chromadb filter from what it names; names nothing -> no filter
def question_filter(question, available_years, by_year=True, by_bank=True, by_section=True):
    conditions = []
    years = find_years(question, available_years) if by_year else []
    banks = find_banks(question) if by_bank else []
    sections = find_sections(question) if by_section else []
    if years:
        conditions.append(field_condition("fiscal_year", years))
    if banks:
        conditions.append(field_condition("bank", banks))
    if sections:
        conditions.append(field_condition("parent_heading", sections))
    if SKIP_SHORT_TEXT_UNDER:
        conditions.append({"$or": [{"chunk_type": "table"}, {"token_count": {"$gte": SKIP_SHORT_TEXT_UNDER}}]})
    if not conditions:
        return None
    if len(conditions) == 1:
        return conditions[0]
    return {"$and": conditions}


# question -> same question + official bank names, so it matches the chunks' context line
def expand_bank_names(question, bank_names):
    official_names = [f"{bank_names[code]} ({code})" for code in find_banks(question)]
    if not official_names:
        return question
    return f"{question} ({', '.join(official_names)})"


# question -> query vector (bank names expanded + qwen3 query instruction)
def embed_query(retriever, question):
    question = expand_bank_names(question, retriever["bank_names"])
    vector = retriever["model"].encode([question], prompt_name=QUERY_PROMPT, normalize_embeddings=True)
    return vector[0]


# one chromadb hit -> one row (same columns as notebook 02, plus page_end, doc_id and text when asked)
def hit_row(rank, chunk_id, similarity, metadata, text=None):
    row = {
        "rank": rank,
        "chunk_id": chunk_id,
        "similarity": round(float(similarity), 3),
        "bank": metadata["bank"],
        "fiscal_year": metadata["fiscal_year"],
        "document_type": metadata["document_type"],
        "section": metadata["section"],
        "risk_category": metadata["risk_category"],
        "page_start": metadata["page_start"],
        "heading": metadata["heading"],
    }
    if text is not None:
        row.update({"page_end": metadata["page_end"], "doc_id": metadata["doc_id"],
                    "parent_heading": metadata["parent_heading"], "text": text})
    return row


# top-k -> the k most similar chunks; with_text adds the full chunk text (for the llm prompt)
def search_top_k(retriever, question, k=TOP_K, where=None, with_text=False):
    include = ["metadatas", "distances"] + (["documents"] if with_text else [])
    result = retriever["collection"].query(
        query_embeddings=[embed_query(retriever, question).tolist()], n_results=k, where=where, include=include
    )
    rows = []
    for position, chunk_id in enumerate(result["ids"][0]):
        similarity = 1 - result["distances"][0][position]
        text = result["documents"][0][position] if with_text else None
        rows.append(hit_row(position + 1, chunk_id, similarity, result["metadatas"][0][position], text))
    return pd.DataFrame(rows)


# filtered top-k -> nb02's best setup (hit@3 0.95 on holdout)
def search_top_k_filtered(retriever, question, k=TOP_K, with_text=False):
    where = question_filter(question, retriever["available_years"])
    return search_top_k(retriever, question, k=k, where=where, with_text=with_text)


# rag entry point -> best setup + full text, ready to become the llm context
def retrieve_chunks(retriever, question, k=TOP_K):
    return search_top_k_filtered(retriever, question, k=k, with_text=True)

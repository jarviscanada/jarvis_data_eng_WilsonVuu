"""business segment per chunk (e.g. "Canadian Banking"), found from the heading order in nb01's parsed elements.

why: docling headings have no levels, so a chunk under "Canadian Banking > Provision for credit losses" only knows
"MD&A > Provision for credit losses". the agent then can't tell segment figures from whole-bank figures (nb05 a4).
this adds the segment at read time (tool output); embeddings stay unchanged, so nb02-04 scores stay valid.
"""
import re
from pathlib import Path

import pandas as pd

# bank -> segment -> heading names used for it (2024 and 2025 reports; footnote marks like "(1)" are dropped first)
SEGMENTS = {
    "RBC": {"Personal Banking": ["Personal Banking"], "Commercial Banking": ["Commercial Banking"],
            "Wealth Management": ["Wealth Management"], "Insurance": ["Insurance"],
            "Capital Markets": ["Capital Markets"], "Corporate Support": ["Corporate Support"]},
    "TD": {"Canadian Personal and Commercial Banking": ["Canadian Personal and Commercial Banking"],
           "U.S. Retail": ["U.S. Retail"], "Wealth Management and Insurance": ["Wealth Management and Insurance"],
           "Wholesale Banking": ["Wholesale Banking"], "Corporate": ["Corporate"]},
    "BMO": {"Canadian P&C": ["Canadian Personal and Commercial Banking", "Canadian P&C"],
            "U.S. P&C / U.S. Banking": ["U.S. Personal and Commercial Banking", "U.S. P&C", "U.S. Banking"],
            "Wealth Management": ["BMO Wealth Management", "Wealth Management"],
            "Capital Markets": ["BMO Capital Markets", "Capital Markets"],
            "Corporate Services": ["Corporate Services, including Technology and Operations"]},
    "BNS": {"Canadian Banking": ["Canadian Banking"], "International Banking": ["International Banking"],
            "Global Wealth Management": ["Global Wealth Management"],
            "Global Banking and Markets": ["Global Banking and Markets"], "Other": ["Other"]},
    "CIBC": {"Canadian Personal and Business Banking": ["Canadian Personal and Business Banking"],
             "Canadian Commercial Banking and Wealth Management": ["Canadian Commercial Banking and Wealth Management"],
             "U.S. Commercial Banking and Wealth Management": ["U.S. Commercial Banking and Wealth Management"],
             "Capital Markets": ["Capital Markets", "Capital Markets and Direct Financial Services"],
             "Corporate and Other": ["Corporate and Other"]},
}
LAST_SEGMENTS = {"Corporate Support", "Corporate", "Corporate Services", "Other", "Corporate and Other"}
LAST_SEGMENT_PAGES = 2      # the last (corporate) segment is short -> stop 2 pages after it starts
CLUSTER_PAGES = 2           # headings of one segment within 2 pages of its last mention = its detailed section (overview pages list them earlier)
# group-level headings that end the segment part of the md&a (matched anywhere in the heading, any case)
END_HEADING = re.compile(r"^(?:group )?financial condition|^quarterly|^fourth quarter|^capital management|"
                         r"^risk management|^accounting|^critical accounting|^selected annual|"
                         r"financial results overview", re.I)
FOOTNOTE = re.compile(r"\s*\(\d+\)\s*$")


# heading -> name without footnote marks, e.g. "Canadian P&C (1)" -> "Canadian P&C"
def clean_heading(heading):
    return FOOTNOTE.sub("", str(heading)).strip()


# element id "BNS_AR_2025_00412" -> 412 (reading order inside the document)
def element_position(element_id):
    return int(str(element_id).rsplit("_", 1)[1])


# one annual report's md&a headings -> [(start position, end position, segment)]
# a segment ends at the next segment, a group-level heading (END_HEADING), or 2 pages after the last (corporate) segment starts
def segment_spans(headings, bank):
    alias_to_segment = {}
    for segment, aliases in SEGMENTS[bank].items():
        for alias in aliases:
            alias_to_segment[alias.lower()] = segment
    starts = {}
    for segment in SEGMENTS[bank]:
        hits = headings[headings.name.str.lower().map(alias_to_segment.get) == segment]
        if hits.empty:
            continue
        last_page = hits.page.max()
        cluster = hits[hits.page >= last_page - CLUSTER_PAGES]
        starts[segment] = cluster.sort_values("position").iloc[0]
    ordered = sorted(starts.items(), key=start_position)
    spans = []
    for index, (segment, start) in enumerate(ordered):
        later = headings[headings.position > start.position]
        ends = [later[later.name.str.contains(END_HEADING)].position.min()]
        if index + 1 < len(ordered):
            ends.append(ordered[index + 1][1].position)
        if segment in LAST_SEGMENTS:
            ends.append(later[later.page > start.page + LAST_SEGMENT_PAGES].position.min())
        end = min(value for value in ends if pd.notna(value)) if any(pd.notna(value) for value in ends) else float("inf")
        spans.append((start.position, end, segment))
    return spans


# (segment, start row) -> sort key
def start_position(item):
    return item[1].position


# elements of one document -> its md&a headings with position, clean name, page
def md_and_a_headings(elements):
    headings = elements[(elements.type == "section_header") & (elements.section == "MD&A")].copy()
    headings["position"] = headings.element_id.map(element_position)
    headings["name"] = headings.heading.map(clean_heading)
    return headings


# chunk position + spans -> segment name ("" if outside every segment)
def segment_for(position, spans):
    for start, end, segment in spans:
        if start <= position < end:
            return segment
    return ""


# project root -> chunk_id -> segment table, saved to data/processed/chunk_segments.csv
def build_chunk_segments(root):
    root = Path(root)
    elements = pd.read_parquet(root / "data" / "processed" / "elements_labeled.parquet")
    chunks = pd.read_parquet(root / "data" / "processed" / "chunks.parquet", columns=["chunk_id", "doc_id", "bank", "doc_type", "section", "source_element_ids"])
    rows = []
    for doc_id, document in chunks.groupby("doc_id"):
        bank = document.bank.iloc[0]
        spans = []
        if document.doc_type.iloc[0] == "Annual Report":
            spans = segment_spans(md_and_a_headings(elements[elements.doc_id == doc_id]), bank)
        for chunk in document.itertuples():
            position = element_position(chunk.source_element_ids[0])
            segment = segment_for(position, spans) if chunk.section == "MD&A" else ""
            rows.append({"chunk_id": chunk.chunk_id, "segment": segment})
    table = pd.DataFrame(rows)
    table.to_csv(root / "data" / "processed" / "chunk_segments.csv", index=False)
    return table

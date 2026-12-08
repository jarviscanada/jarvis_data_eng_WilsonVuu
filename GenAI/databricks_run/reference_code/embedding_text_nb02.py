# from notebook 02 -> builds the context line + text that gets embedded
# needs chunks["bank_name"] = chunks.bank.map(dict(zip(filing_index.bank, filing_index.bank_name)))
# segment comes from notebook 01 section 10.3 (Dec 1)

# chunk -> what the model embeds: one context line (bank, filing, section, segment, heading) + the chunk text
# e.g. "Toronto-Dominion Bank (TD) - Annual Report 2025 - MD&A - U.S. Retail - REVIEW OF FINANCIAL PERFORMANCE"
# a name already in the line is skipped (no "Risk Factors - Risk Factors")
def embedding_text(chunk):
    context = [f"{chunk['bank_name']} ({chunk['bank']})", f"{chunk['doc_type']} {chunk['fiscal_year']}", chunk["section"]]
    for part in [chunk["segment"], chunk["parent_heading"], chunk["heading"]]:
        if part and part.lower() not in [existing.lower() for existing in context]:
            context.append(part)
    return " - ".join(context) + "\n\n" + chunk["text"]


chunks["embedding_text"] = [embedding_text(chunk) for chunk in chunks.to_dict("records")]

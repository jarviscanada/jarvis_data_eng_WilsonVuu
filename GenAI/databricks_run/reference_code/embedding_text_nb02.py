# from notebook 02 -> builds the context line + text that gets embedded
# needs chunks["bank_name"] = chunks.bank.map(dict(zip(filing_index.bank, filing_index.bank_name)))

# chunk -> what the model embeds: one context line (bank, filing, section, heading) + the chunk text
# e.g. "Canadian Imperial Bank of Commerce (CIBC) - Annual Report 2025 - Risk Management - Top and emerging risks - Geopolitical risk"
def embedding_text(chunk):
    context = [f"{chunk['bank_name']} ({chunk['bank']})", f"{chunk['doc_type']} {chunk['fiscal_year']}", chunk["section"]]
    if chunk["parent_heading"]:
        context.append(chunk["parent_heading"])
    if chunk["heading"]:
        context.append(chunk["heading"])
    return " - ".join(context) + "\n\n" + chunk["text"]


chunks["embedding_text"] = [embedding_text(chunk) for chunk in chunks.to_dict("records")]


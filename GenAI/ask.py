"""ask the rag -> type a question, get a cited answer (local version: qwen3 + chromadb + qwen 7b in lm studio).

same pipeline as nb04 final (config b2, the recommended one): llm search plan -> hybrid filter -> top-5 chunks
-> few-shot prompt -> answer with [S#] citations -> code checks (confidence + caveats).

run from the GenAI folder (lm studio server on, qwen2.5-7b-instruct-1m loaded with context 16384):
    python ask.py                          -> ask questions one after another (empty line or "q" to stop)
    python ask.py "your question here"     -> one question, then exit
"""
import sys
from pathlib import Path

from src import final_rag
from src import rag
from src.retrieval import load_retriever

ROOT = Path(__file__).resolve().parent
PLANS_PATH = ROOT / "reports" / "ask_plans.jsonl"   # -> your own questions' search plans, kept apart from nb04's saved ones


# lm studio + embedder + chromadb -> pipeline ready
def start():
    llm = rag.connect_llm()
    rag.check_server(llm)
    rag.check_context_length()
    print("loading embedder + chromadb (first time ~20 s)...")
    retriever = load_retriever(ROOT)
    final_rag.setup_final(llm, retriever, ROOT)
    final_rag.STATE["plans_path"] = PLANS_PATH
    print(f"ready -> {retriever['collection'].count():,} chunks, years {retriever['available_years']}\n")


# structured answer -> sources as one line each
def source_lines(structured):
    lines = []
    for source in structured["sources"]:
        lines.append(f"  {source['source_id']}  {source['bank']} {source['document']} {source['year']}, "
                     f"{source['pages']} | {source['section']}")
    return lines


# one result -> printed answer, sources, confidence, caveats
def show(result):
    structured = result["structured"]
    print("\nanswer:\n" + result["answer_readable"])
    if structured["sources"]:
        print("\nsources:")
        print("\n".join(source_lines(structured)))
    print(f"\nconfidence: {structured['confidence']}")
    for caveat in structured["caveats"]:
        print(f"  caveat: {caveat}")
    print(f"({result['seconds']} s)\n")


# question -> answer, or the error instead of a crash
def ask(question):
    try:
        show(final_rag.answer_final(question))
    except Exception as error:
        print(f"error -> {error}\n(is lm studio running with the model loaded?)\n")


# keep asking until an empty line or "q"
def ask_loop():
    while True:
        question = input("question> ").strip()
        if question.lower() in ["", "q", "quit", "exit"]:
            break
        ask(question)


if __name__ == "__main__":
    start()
    if len(sys.argv) > 1:
        ask(" ".join(sys.argv[1:]))
    else:
        ask_loop()

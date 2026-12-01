"""nb05's agent v2 loop as functions, for notebook 06 (moved from notebook 05 sections 3 and 6).

copied from notebook 05 (which keeps its own copy); only change: llm comes from setup_agent() instead of a notebook global,
and grounding() gets the tool results as a list (src/agent.py's version, same check).
call tools.setup_tools(retriever, root) and setup_agent(llm) once, then run_agent_v2(question).
"""
import json
import re
import time

from src import rag
from src import tools
from src.agent import AGENT_PROMPT_V2, clean_final, cost_gpt4o_mini, grounding

MAX_STEPS = 8
TOKEN_LIMIT = 12000                          # prompt tokens -> above this, force the final answer
TEXT_TOOL_CALL = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S)
FINAL_NUDGE = "Write the final answer now, using only the evidence above, with source labels."
CITATION_GUARD = ("Check your answer: {problem} Rewrite the final answer using only facts from the tool results above, "
                  "with their source labels copied exactly. Leave out anything you cannot cite. Start with 'Final answer:'.")
STATE = {}   # llm client, filled by setup_agent()


# llm client -> agent ready
def setup_agent(llm):
    STATE["llm"] = llm


# assistant message -> dict the api accepts back in the history
def assistant_entry(message):
    entry = {"role": "assistant", "content": message.content or ""}
    if message.tool_calls:
        entry["tool_calls"] = [{"id": call.id, "type": "function",
                                "function": {"name": call.function.name, "arguments": call.function.arguments}}
                               for call in message.tool_calls]
    return entry


# assistant text -> tool calls written as text (<tool_call>{"name": ..., "arguments": ...}</tool_call>), if any
def text_tool_calls(text):
    calls = []
    for raw in TEXT_TOOL_CALL.findall(text or ""):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and data.get("name"):
            calls.append({"name": data["name"], "arguments": json.dumps(data.get("arguments", {}))})
    return calls


# one step -> log row (thought, action, observation, tokens)
def log_step(step, thought, tool, arguments, observation, response, seconds):
    return {"step": step, "thought": (thought or "").strip(), "tool": tool, "arguments": arguments,
            "observation": observation, "prompt_tokens": response.usage.prompt_tokens,
            "answer_tokens": response.usage.completion_tokens, "seconds": seconds}


# trace -> one row per llm call (several tool calls in one step share the same call)
def trace_calls(trace):
    calls, seen = [], set()
    for row in trace:
        if row["step"] not in seen:
            seen.add(row["step"])
            calls.append(row)
    return calls


# trace -> the tool results the agent read
def observations(trace):
    return [row["observation"] for row in trace if row["observation"]]


# question + trace -> one result row (answer, counts, tokens, cost, grounding)
def finish(question, answer, trace, stopped_by, start):
    labels, grounded = grounding(answer, observations(trace))
    tokens_in = sum(row["prompt_tokens"] for row in trace_calls(trace))
    tokens_out = sum(row["answer_tokens"] for row in trace_calls(trace))
    return {
        "question": question, "answer": (answer or "").strip(), "stopped_by": stopped_by,
        "iterations": len(trace_calls(trace)), "tool_calls": sum(1 for row in trace if row["tool"]),
        "tools_used": [row["tool"] for row in trace if row["tool"]],
        "tokens_in": tokens_in, "tokens_out": tokens_out,
        "cost_local_usd": 0.0, "cost_gpt4o_mini_usd": cost_gpt4o_mini(tokens_in, tokens_out),
        "citations": len(labels), "citations_grounded": len(grounded), "seconds": round(time.time() - start, 1),
        "trace": trace,
    }


# tool call -> key for the repeat guard (same tool + same arguments)
def call_key(name, arguments):
    try:
        return name, json.dumps(json.loads(arguments), sort_keys=True)
    except (json.JSONDecodeError, TypeError):
        return name, str(arguments)


# tool call + calls so far -> tool result, or a "you already have this" note
def guarded_tool(name, arguments, seen_calls):
    key = call_key(name, arguments)
    if key in seen_calls:
        return f"You already called {name} with these arguments; the result is above. Use another tool or write the final answer."
    if name == "get_filing_list" and any(previous[0] == "get_filing_list" for previous in seen_calls):
        return "You already have the filing list above. Next: get_section, compare_sections or search_filings."
    seen_calls.add(key)
    return tools.run_tool(name, arguments)


# answer + trace -> problem text for the citation guard ("" = fine)
def citation_problem(answer, trace):
    labels, grounded = grounding(answer, observations(trace))
    missing = [label for label in labels if label not in grounded]
    if missing:
        return "these source labels are not in any tool result: " + ", ".join(missing) + "."
    if not labels and trace and any(row["tool"] for row in trace):
        return "it has no source labels."
    return ""


# llm call -> response (+ seconds)
def call_llm(messages, use_tools):
    start = time.time()
    response = STATE["llm"].chat.completions.create(model=rag.LLM_MODEL, messages=messages, temperature=rag.TEMPERATURE,
                                                    seed=rag.SEED, max_tokens=900,
                                                    tools=tools.TOOL_SCHEMAS if use_tools else None)
    return response, round(time.time() - start, 1)


# final answer -> one citation-guard retry if it cites unseen labels or nothing at all
def guard_answer(messages, answer, trace, step):
    problem = citation_problem(answer, trace)
    if not problem:
        return answer, False
    messages.append({"role": "assistant", "content": answer})
    messages.append({"role": "user", "content": CITATION_GUARD.format(problem=problem)})
    response, seconds = call_llm(messages, use_tools=False)
    retry = clean_final(response.choices[0].message.content)
    trace.append(log_step(step + 1, "citation guard: " + problem, None, None, None, response, seconds))
    return retry, True


# question -> react loop v2 (steps left in every result, repeat guard, clean answer, citation guard)
def run_agent_v2(question, max_steps=MAX_STEPS):
    messages = [{"role": "system", "content": AGENT_PROMPT_V2}, {"role": "user", "content": question}]
    trace, seen_calls, start = [], set(), time.time()
    for step in range(1, max_steps + 1):
        force_answer = step == max_steps or (trace and trace[-1]["prompt_tokens"] > TOKEN_LIMIT)
        if force_answer:
            messages.append({"role": "user", "content": FINAL_NUDGE})
        response, seconds = call_llm(messages, use_tools=not force_answer)
        message = response.choices[0].message
        calls = [] if force_answer else [{"id": call.id, "name": call.function.name, "arguments": call.function.arguments}
                                         for call in (message.tool_calls or [])]
        as_text = not calls and not force_answer
        if as_text:   # fallback -> tool call written as text
            calls = [dict(call, id=None) for call in text_tool_calls(message.content)]
        if calls:
            messages.append(assistant_entry(message) if not as_text else {"role": "assistant", "content": message.content})
            for call in calls:
                observation = guarded_tool(call["name"], call["arguments"], seen_calls) + f"\n\n[steps left: {max_steps - step}]"
                if call["id"]:
                    messages.append({"role": "tool", "tool_call_id": call["id"], "content": observation})
                else:
                    messages.append({"role": "user", "content": f"Tool result ({call['name']}):\n{observation}"})
                trace.append(log_step(step, message.content, call["name"], call["arguments"], observation, response, seconds))
            continue
        trace.append(log_step(step, message.content, None, None, None, response, seconds))
        answer, retried = guard_answer(messages, clean_final(message.content), trace, step)
        result = finish(question, answer, trace, "forced answer" if force_answer else "answer", start)
        result["citation_retry"] = retried
        return result
    result = finish(question, "", trace, "max steps", start)
    result["citation_retry"] = False
    return result

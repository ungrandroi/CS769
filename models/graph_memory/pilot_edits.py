"""Complete-interaction deletion for a bounded graph-edit pilot.

All three representations use the registered builders. Removing source evidence
also rebuilds derived state/facts; this is explicitly NOT arbitrary node deletion.
No task answers, future turns, or rollout outcomes enter this module.
"""
from copy import deepcopy
import hashlib
import json

from cs769.models.builders import evidence, semantic
from cs769.models.qwen_transport import chat_messages
from cs769.runtime.history import balanced, normalize


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def as_chat(history):
    if any(m.get("role") == "tool" or "tool_calls" in m for m in history):
        return deepcopy(history)
    return chat_messages(history)


def build_version(history, kind, count, *, user_layout="legacy"):
    """Preserve user text verbatim outside the editable tool-history graph."""
    native = as_chat(history)
    users = [deepcopy(m) for m in native if m.get("role") == "user"]
    visible = [deepcopy(m) for m in native
               if m.get("role") not in ("system", "developer")]
    if user_layout not in ("legacy", "single_copy_v1"):
        raise ValueError("Unknown user-request layout")
    if user_layout == "single_copy_v1":
        number = 0
        for message in visible:
            if message.get("role") == "user":
                number += 1
                message["content"] = f"[User request u{number}; text in seen_user_requests]"
    norm, _ = normalize(visible)
    if not balanced(norm):
        raise ValueError("Cannot build a graph from an incomplete tool batch")
    if kind == "evidence":
        memory = evidence(norm, visible, "openai", None, {}, count)
    else:
        memory = semantic(norm, visible, "openai", None,
                          {"kind": kind, "semantics": "mixed", "codec": "original",
                           "explanation": "minimal"}, count)
    task_text = compact({"seen_user_requests": users,
                         "current_user_request": users[-1] if users else None})
    if user_layout == "single_copy_v1":
        task_text = compact({"seen_user_requests": [dict(id=f"u{i}", **m) for i, m in enumerate(users, 1)],
                             "current_user_request_ref": f"u{len(users)}" if users else None})
    text = ("Saved working memory. Continue the current user request. "
            "Only retained observations are represented; omitted facts are unknown.\n"
            + task_text + "\n" + memory.render(memory.graph))
    return {"graph_kind": kind, "graph": memory.graph, "memory_text": text,
            "memory_tokens": count(text), "history": deepcopy(native),
            "seen_user_requests": users, "graph_sha256": digest(memory.graph),
            "builder_audits": memory.audits, "user_layout": user_layout}


def editable_history(history):
    """Source denominator includes assistant statements and complete tool history."""
    return [deepcopy(m) for m in as_chat(history)
            if m.get("role") not in ("system", "developer", "user")
            and (m.get("role") == "tool" or m.get("content") or m.get("tool_calls"))]


def retention_metrics(original, remaining, memory_tokens, count):
    tools, editable = tool_history(original), editable_history(original)
    left = editable_history(remaining)
    tool_tokens = count(compact(tools)) if tools else 0
    editable_tokens = count(compact(editable)) if editable else 0
    left_tokens = count(compact(left)) if left else 0
    return {"original_tool_tokens": tool_tokens, "initial_editable_history_tokens": editable_tokens,
            "remaining_editable_history_tokens": left_tokens,
            "original_retention": memory_tokens / tool_tokens if tool_tokens else None,
            "editable_history_retention": left_tokens / editable_tokens if editable_tokens else None}


def empty_endpoint(history, kind, count):
    retained = [deepcopy(m) for m in as_chat(history)
                if m.get("role") in ("system", "developer", "user")]
    result = build_version(retained, kind, count, user_layout="single_copy_v1")
    result.update(retention_metrics(history, retained, result["memory_tokens"], count))
    result["endpoint_operation"] = "remove_all_editable_source_history_and_rebuild"
    return result


def tool_history(history):
    """Count only original tool calls and returns, with a fixed JSON encoding."""
    items = []
    for message in as_chat(history):
        if message.get("role") == "tool":
            items.append(deepcopy(message))
        elif message.get("tool_calls"):
            items.append({"role": "assistant", "tool_calls": deepcopy(message["tool_calls"])})
    return items


def graph_ids(graph, call_id):
    if "evidence_view" in graph:
        return [n["id"] for n in graph["evidence_view"]["nodes"]
                if n.get("call_id") == call_id]
    # Source-table references are real IDs in the delivered semantic graph.
    messages = {key for key, row in graph.get("source_messages", {}).items()
                if call_id in row}
    ids = sorted(messages)
    ids += [key for key, edge in graph.get("tool_call_edges", {}).items()
            if edge.get("input_message") in messages]
    ids += [key for key, row in graph.get("events", {}).items()
            if len(row) > 2 and row[2] in messages]
    return ids


def candidates(version, count, *, include_assistant_statements=False):
    history = version["history"]
    results = {m.get("tool_call_id") for m in history if m.get("role") == "tool"}
    actions = []
    for message in history:
        for call in message.get("tool_calls", []):
            if call["id"] not in results:
                continue
            action = {"operation": "delete_interaction_and_rebuild_derived_graph",
                      "call_id": call["id"], "tool": call["function"]["name"],
                      "graph_ids": graph_ids(version["graph"], call["id"]),
                      "source_graph_sha256": version["graph_sha256"]}
            edited = apply(version, action, count)
            if edited["memory_tokens"] < version["memory_tokens"]:
                action["resulting_memory_tokens"] = edited["memory_tokens"]
                actions.append(action)
    # Opt-in for the new cohort. Historical 151 callers retain their original
    # complete-tool-interaction-only candidate set.
    if include_assistant_statements:
        for index, message in enumerate(history):
            if message.get("role") != "assistant" or not message.get("content"):
                continue
            action = {"operation": "delete_assistant_statement_and_rebuild_derived_graph",
                      "message_index": index, "statement": deepcopy(message["content"]),
                      "statement_sha256": digest(message["content"]),
                      "source_history_sha256": digest(history),
                      "source_graph_sha256": version["graph_sha256"]}
            edited = apply(version, action, count)
            if edited["memory_tokens"] < version["memory_tokens"]:
                action["resulting_memory_tokens"] = edited["memory_tokens"]
                actions.append(action)
    return actions


def apply(version, action, count):
    if action["source_graph_sha256"] != version["graph_sha256"]:
        raise ValueError("Stale graph edit")
    if action["operation"] == "delete_assistant_statement_and_rebuild_derived_graph":
        return _delete_statement(version, action, count)
    if action["operation"] != "delete_interaction_and_rebuild_derived_graph":
        raise ValueError("Unsupported pilot edit")
    source = deepcopy(version["history"])
    wanted = action["call_id"]
    calls = sum(c["id"] == wanted for m in source for c in m.get("tool_calls", []))
    returns = sum(m.get("role") == "tool" and m.get("tool_call_id") == wanted for m in source)
    if calls != 1 or returns != 1:
        raise ValueError("Edit must identify one complete interaction")
    after = []
    for message in source:
        if message.get("role") == "tool" and message.get("tool_call_id") == wanted:
            continue
        if message.get("tool_calls"):
            message["tool_calls"] = [c for c in message["tool_calls"] if c["id"] != wanted]
            if not message["tool_calls"]:
                del message["tool_calls"]
                if not message.get("content"):
                    continue
        after.append(message)
    result = build_version(after, version["graph_kind"], count, user_layout=version.get("user_layout", "legacy"))
    if result["seen_user_requests"] != version["seen_user_requests"]:
        raise AssertionError("Task text changed")
    result["edit"] = deepcopy(action)
    result["edit_audit"] = {"operation": action["operation"],
                            "before_graph_sha256": version["graph_sha256"],
                            "after_graph_sha256": result["graph_sha256"],
                            "removed_call_id": wanted, "removed_tool_calls": 1,
                            "removed_tool_results": 1, "task_text_preserved": True,
                            "derived_graph_rebuilt": True,
                            "memory_tokens_before": version["memory_tokens"],
                            "memory_tokens_after": result["memory_tokens"]}
    return result


def _delete_statement(version, action, count):
    source = deepcopy(version["history"])
    if action.get("source_history_sha256") != digest(source):
        raise ValueError("Stale history edit")
    index = action["message_index"]
    if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(source):
        raise ValueError("Invalid statement index")
    message = source[index]
    if message.get("role") != "assistant" or not message.get("content"):
        raise ValueError("Only a nonempty historical assistant statement can be deleted")
    if action["statement_sha256"] != digest(message["content"]):
        raise ValueError("Statement changed")
    if message.get("tool_calls"):
        # Keep calls and their results when text shares an assistant message.
        message["content"] = None
    else:
        source.pop(index)
    result = build_version(source, version["graph_kind"], count, user_layout=version.get("user_layout", "legacy"))
    if result["seen_user_requests"] != version["seen_user_requests"]:
        raise AssertionError("Task text changed")
    if tool_history(source) != tool_history(version["history"]):
        raise AssertionError("Deleting a statement changed tool interactions")
    result["edit"] = deepcopy(action)
    result["edit_audit"] = {"operation": action["operation"],
                            "before_graph_sha256": version["graph_sha256"],
                            "after_graph_sha256": result["graph_sha256"],
                            "removed_statement_index": index,
                            "removed_statement_sha256": action["statement_sha256"],
                            "removed_tool_calls": 0, "removed_tool_results": 0,
                            "task_text_preserved": True, "derived_graph_rebuilt": True,
                            "memory_tokens_before": version["memory_tokens"],
                            "memory_tokens_after": result["memory_tokens"]}
    return result

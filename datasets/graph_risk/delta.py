"""Cumulative visible-history differences, independent of rebuilt graph IDs.

The scored deletion paths rebuild each graph from ``history``. Compare the two
visible histories, never the editor rationale, previous step, or continuation.
"""
import json
from difflib import SequenceMatcher


def history_atoms(history):
    """Keep observed text/calls/results; ignore empty assistant containers."""
    atoms, turn = [], 0
    for message in history:
        role = message["role"]
        if role == "user":
            turn += 1
            atoms.append({"kind": "user_request", "turn": turn, "content": message["content"]})
        elif role == "assistant":
            if message.get("content"):
                atoms.append({"kind": "assistant_statement", "turn": turn, "content": message["content"]})
            for call in message.get("tool_calls", []):
                if call.get("type") != "function":
                    raise ValueError("Unsupported historical tool-call type")
                atoms.append({"kind": "tool_call", "turn": turn, "call_id": call["id"],
                              "name": call["function"]["name"], "arguments": call["function"]["arguments"]})
        elif role == "tool":
            atoms.append({"kind": "tool_result", "turn": turn,
                          "call_id": message["tool_call_id"], "content": message["content"]})
        else:
            raise ValueError(f"Unsupported visible history role: {role}")
    return atoms


def cumulative_delta(original, candidate):
    """Lossless atom-level edits against the unedited same-boundary history.

    IDs of calls are retained because they belong to observed evidence. Derived
    graph node IDs are not used: rebuilding a graph renumbers unchanged nodes.
    User turns must remain intact. Sequence alignment preserves multiplicity.
    """
    if original["graph_kind"] != candidate["graph_kind"]:
        raise ValueError("Reference and candidate graph kinds differ")
    before, after = history_atoms(original["history"]), history_atoms(candidate["history"])
    users = lambda atoms: [a for a in atoms if a["kind"] == "user_request"]
    if (users(before) != users(after) or
            original["seen_user_requests"] != candidate["seen_user_requests"]):
        raise ValueError("Reference and candidate have different visible user requests")
    key = lambda atom: json.dumps(atom, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    matcher = SequenceMatcher(None, list(map(key, before)), list(map(key, after)), autojunk=False)
    changes, reconstructed = [], []
    for operation, left, right, start, stop in matcher.get_opcodes():
        if operation == "equal":
            reconstructed.extend(before[left:right])
            continue
        change = {"operation": {"delete": "remove", "insert": "add", "replace": "replace"}[operation]}
        if left != right:
            change["before"] = before[left:right]
        if start != stop:
            change["after"] = after[start:stop]
        changes.append(change)
        reconstructed.extend(after[start:stop])
    if reconstructed != after:
        raise ValueError("Cumulative difference cannot reconstruct candidate history")
    return changes


def render_delta(original, candidate):
    changes = cumulative_delta(original, candidate)
    return (
        "\n<cumulative_history_changes>\n"
        "Changes from the unedited memory at the SAME boundary to this candidate, "
        "not just the latest edit. before contains removed/replaced observations; "
        "after contains added/replacement observations. turn refers to the seen user request number. "
        "Tool call_id links calls and results. Empty assistant containers and rebuilt node renumbering "
        "are omitted. Removed information is visible to you for comparison, NOT available to the solver "
        "in its candidate memory. Assistant statements remain unverified.\n" +
        json.dumps(changes, ensure_ascii=False, separators=(",", ":")) +
        "\n</cumulative_history_changes>"
    )

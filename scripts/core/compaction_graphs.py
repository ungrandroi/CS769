"""Three graph representations of a completed, visible BFCL tool history."""
from core.compact_graph_view import pack_graph
from core.event_graph_view import event_payload
from core.g9_memory import build_g9_memory
from core.graph_operation_adapters import adapt
from core.mixed_event_graph import MixedEventGraph
from core.mixed_state_graph import MixedStateGraph
from core.qwen_transport import chat_messages
from workflows.work1000_task import all_paired


def build_compaction_graphs(history):
    """Return (adapted graph, model payload) per method for a Responses input."""
    if not all_paired(history):
        raise ValueError("Expected completed tool calls with matching returns")
    episode = [item for item in history if item.get("role") == "user" or
               item.get("type") in ("function_call", "function_call_output")]
    users = [item["content"] for item in episode if item.get("role") == "user"]
    if not users:
        raise ValueError("Expected at least one visible user request")

    native = {
        "state": MixedStateGraph().build(episode),
        "event": MixedEventGraph().build(episode),
        "evidence": build_g9_memory(episode, chat_messages(episode))["graph"],
    }
    result = {}
    for method, source in native.items():
        graph = adapt(source, method)
        if method == "event":
            payload = event_payload(graph, users)
        else:
            payload = {"user_requests": users, "current_request_index": len(users) - 1}
        payload["graph"] = pack_graph(graph)
        result[method] = graph, payload
    return result

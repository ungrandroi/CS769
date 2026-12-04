"""目的和主要功能：正式计算前诊断输入、配置和固定运行依赖。

适用范围：离线图记忆任务，官方 BFCL 回放、模型续跑、前缀和评分。
"""

from pathlib import Path
from tempfile import TemporaryDirectory

from cs769.datasets.conversation_history import load_history
from cs769.runtime.files import counter, read
from cs769.runtime.config import ExperimentConfig, load_config
from cs769.runtime.history import balanced, dumps, normalize


def function_calling(task, category, *, config=None, turn_limit=None):
    """Resolve the exact official problem before the worker starts a trajectory."""
    from cs769.datasets.function_calling import limited_entry, load_entry

    if config is not None:
        config.validate()
        if turn_limit is not None and config.delivery["mode"] != "native":
            raise ValueError("Prefix collection must use native identity")
    try:
        entry = load_entry(task, category)
    except StopIteration as error:
        raise ValueError(f"BFCL task {task!r} is unavailable in category {category!r}") from error
    if turn_limit is not None:
        limited_entry(entry, turn_limit)
    return entry


def memory(config, history, count, *, native_history=None, native_context=None,
           next_messages=None, counter_name="caller_supplied"):
    """Check one bounded conversation prefix and reopen its preparation files."""
    from cs769.tasks.memory import prepare, write_preparation

    config.validate()
    for name, value in (("History", history), ("Native history", native_history),
                        ("Next messages", next_messages)):
        if value is not None and (not isinstance(value, list)
                                  or any(not isinstance(item, dict) for item in value[:12])):
            raise ValueError(f"{name} must be a list of message objects")
    if history is None:
        raise ValueError("History is required")
    if config.memory.get("options", {}).get("semantics") == "mixed":
        from cs769.runtime.execution.bootstrap import ensure_bfcl
        ensure_bfcl()

    if len(history) <= 12 and len(native_history or ()) <= 12:
        sample, native_sample = history, native_history
    else:
        # A shorter history can be sampled only at a closed tool exchange.
        sample = history[:12]
        provider = config.model["provider"] if native_history is None else "openai"
        provider = "openai" if provider == "qwen" else provider
        while sample and not balanced(normalize(sample, provider)[0]):
            sample.pop()
        # Native and normalized histories may use different numbers of records.
        # Check the selected counter without assuming they share a cut point.
        if native_history is not None or config.edits or config.memory.get("options", {}).get("render") == "query_layout":
            count(next((item for item in (msg.get("content") for msg in sample)
                        if isinstance(item, str)), ""))
            return {"samples_checked": 1, "mode": "counter"}
        native_sample = None

    result = prepare(sample, config, count, native_history=native_sample,
                     native_context=native_context, next_messages=next_messages,
                     counter_name=counter_name)
    with TemporaryDirectory() as temporary:
        output = Path(temporary) / "artifacts"
        write_preparation(output, result)
        for filename, key in (("graph.json", "graph"), ("messages.json", "messages"),
                              ("config.json", "config")):
            if dumps(read(output / filename)) != dumps(result[key]):
                raise ValueError(f"Preparation precheck could not read back {filename}")
        if (output / "memory.txt").read_text() != result["memory_text"]:
            raise ValueError("Preparation precheck could not read back memory.txt")
    return {"samples_checked": 1, "mode": "preparation"}


def preparation_inputs(config, history, *, counter_name, native_history=None,
                       context=None, next_messages=None):
    """Read the chosen files and return the checked arguments for preparation."""
    cfg = config if isinstance(config, ExperimentConfig) else load_config(config)
    arguments = dict(
        history=load_history(history), config=cfg, count=counter(counter_name),
        native_history=load_history(native_history), native_context=load_history(context),
        next_messages=load_history(next_messages), counter_name=counter_name,
    )
    return arguments, memory(**arguments)


def paired_report(rows, normalize_rows, baseline, candidate):
    """Check one logical input condition using the actual report calculator."""
    if not isinstance(rows, list):
        raise ValueError("Paired reporting requires a JSON array of result rows")
    if rows:
        from cs769.runtime.metrics import paired

        if not isinstance(rows[0], dict):
            raise ValueError("Each result row must be a JSON object")
        paired(normalize_rows(rows[:1]), baseline, candidate)

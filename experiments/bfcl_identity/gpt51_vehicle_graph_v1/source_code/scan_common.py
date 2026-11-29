#!/usr/bin/env python3
"""Shared helpers for the private BFCL vehicle token scan."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import stat
import tempfile
from copy import deepcopy
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlsplit

import tiktoken


ROOT = Path(__file__).resolve().parents[1]
SECRET_PATH = ROOT / "secrets" / "api.json"
RUNS_DIR = ROOT / "runs"
REPORTS_DIR = ROOT / "reports"
BFCL_SOURCE = ROOT / "vendor" / "gorilla" / "berkeley-function-call-leaderboard"

EXPECTED_SCENARIO_IDS = tuple(range(50, 100))
CATEGORIES = ("multi_turn_base", "multi_turn_long_context")
MAX_TOOL_STEPS_PER_TRAJECTORY = 20
SOURCE_COMMIT = "6ea57973c7a6097fd7c5915698c54c17c5b1b6c8"

GORILLA_TO_OPENAPI = {
    "integer": "integer",
    "number": "number",
    "float": "number",
    "string": "string",
    "boolean": "boolean",
    "bool": "boolean",
    "array": "array",
    "list": "array",
    "dict": "object",
    "object": "object",
    "tuple": "array",
    "any": "string",
    "byte": "integer",
    "short": "integer",
    "long": "integer",
    "double": "number",
    "char": "string",
    "ArrayList": "array",
    "Array": "array",
    "HashMap": "object",
    "Hashtable": "object",
    "Queue": "array",
    "Stack": "array",
    "Any": "string",
    "String": "string",
    "Bigint": "integer",
}


def canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )


def sha256_json(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def endpoint_label(base_url: str) -> str:
    parsed = urlsplit(base_url)
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path.rstrip('/')}"


def load_secret_config() -> dict[str, Any]:
    if not SECRET_PATH.exists():
        raise FileNotFoundError(
            "API config not found. Run configure_api.py in the private environment first."
        )
    if SECRET_PATH.is_symlink():
        raise PermissionError("Refusing to read a symlinked API config")
    info = SECRET_PATH.stat()
    if info.st_uid != os.getuid():
        raise PermissionError("API config is not owned by the current user")
    if stat.S_IMODE(info.st_mode) & 0o077:
        raise PermissionError("API config must not be readable or writable by group/other")
    with SECRET_PATH.open(encoding="utf-8") as handle:
        config = json.load(handle)
    required = {"base_url", "model", "api_style", "api_key"}
    missing = sorted(required - set(config))
    if missing:
        raise ValueError(f"API config is missing fields: {', '.join(missing)}")
    if config["api_style"] not in {"chat_completions", "responses"}:
        raise ValueError("api_style must be chat_completions or responses")
    return config


def key_fingerprint(api_key: str) -> str:
    return "sha256:" + hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:12]


def redact(value: Any, secrets: Iterable[str]) -> Any:
    """Recursively redact exact secret strings before anything is persisted."""
    secret_values = [item for item in secrets if item]
    if isinstance(value, str):
        result = value
        for secret in secret_values:
            result = result.replace(secret, "<redacted>")
        return result
    if isinstance(value, dict):
        return {str(key): redact(item, secret_values) for key, item in value.items()}
    if isinstance(value, list):
        return [redact(item, secret_values) for item in value]
    if isinstance(value, tuple):
        return [redact(item, secret_values) for item in value]
    return value


def atomic_write_json_gz(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)
    fd, temporary_name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    temporary_path = Path(temporary_name)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as raw:
            with gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as compressed:
                payload = json.dumps(
                    value,
                    ensure_ascii=False,
                    sort_keys=True,
                    indent=2,
                    default=str,
                ).encode("utf-8")
                compressed.write(payload)
            raw.flush()
            os.fsync(raw.fileno())
        os.replace(temporary_path, path)
        os.chmod(path, 0o600)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def load_json_gz(path: Path) -> Any:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return json.load(handle)


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)
    fd, temporary_name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    temporary_path = Path(temporary_name)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, path)
        os.chmod(path, 0o600)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


class LocalTokenCounter:
    """Local component counter; provider usage remains authoritative for full input."""

    def __init__(self, model: str) -> None:
        candidates = [model, model.rsplit("/", 1)[-1], "gpt-5.1"]
        self.encoding = None
        for candidate in candidates:
            try:
                self.encoding = tiktoken.encoding_for_model(candidate)
                break
            except KeyError:
                continue
        if self.encoding is None:
            self.encoding = tiktoken.get_encoding("o200k_base")
        self.encoding_name = self.encoding.name

    def text(self, value: str | None) -> int:
        if not value:
            return 0
        return len(self.encoding.encode(value))

    def json(self, value: Any) -> int:
        return self.text(canonical_json(value))


def _cast_properties(properties: dict[str, Any]) -> dict[str, Any]:
    for key, value in properties.items():
        if "type" not in value:
            value["type"] = "string"
        else:
            original_type = value["type"]
            if original_type == "float":
                value["format"] = "float"
                value["description"] = (
                    value.get("description", "") + " This is a float type value."
                ).strip()
            value["type"] = GORILLA_TO_OPENAPI.get(original_type, "string")

        if value["type"] in {"array", "object"}:
            if "properties" in value:
                value["properties"] = _cast_properties(value["properties"])
            elif "items" in value and "type" in value["items"]:
                item_type = value["items"]["type"]
                value["items"]["type"] = GORILLA_TO_OPENAPI.get(item_type, "string")
                if value["items"]["type"] == "array" and "items" in value["items"]:
                    nested = value["items"]["items"]
                    if "type" in nested:
                        nested["type"] = GORILLA_TO_OPENAPI.get(
                            nested["type"], "string"
                        )
                elif (
                    value["items"]["type"] == "object"
                    and "properties" in value["items"]
                ):
                    value["items"]["properties"] = _cast_properties(
                        value["items"]["properties"]
                    )
    return properties


def compile_tools(functions: list[dict[str, Any]], api_style: str) -> list[dict[str, Any]]:
    """Mirror BFCL's OpenAI tool conversion without importing every model backend."""
    result: list[dict[str, Any]] = []
    for source in deepcopy(functions):
        source["name"] = source["name"].replace(".", "_")
        source["parameters"]["type"] = "object"
        source["parameters"]["properties"] = _cast_properties(
            source["parameters"].get("properties", {})
        )
        if api_style == "responses":
            source["type"] = "function"
            result.append(source)
        else:
            result.append({"type": "function", "function": source})
    return result


def content_text(item: dict[str, Any]) -> str:
    content = item.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        pieces: list[str] = []
        for part in content:
            if isinstance(part, str):
                pieces.append(part)
            elif isinstance(part, dict):
                for key in ("text", "input_text", "output_text"):
                    if isinstance(part.get(key), str):
                        pieces.append(part[key])
                        break
        return "\n".join(pieces)
    return ""


def request_component_metrics(
    items: list[dict[str, Any]],
    item_meta: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    counter: LocalTokenCounter,
    api_style: str,
    active_turn: int,
) -> dict[str, Any]:
    if len(items) != len(item_meta):
        raise ValueError("Input items and metadata have different lengths")

    buckets: dict[str, list[dict[str, Any]]] = {
        "system": [],
        "current_user": [],
        "prior_user": [],
        "assistant_tool_call": [],
        "tool_output": [],
        "assistant_text": [],
        "assistant_reasoning": [],
        "other": [],
    }
    for item, meta in zip(items, item_meta):
        kind = meta.get("kind", "other")
        if kind == "user":
            turn_index = int(meta.get("turn_index", -1))
            bucket = "current_user" if turn_index == active_turn else "prior_user"
        elif kind in buckets:
            bucket = kind
        else:
            bucket = "other"
        buckets[bucket].append(item)

    token_counts = {
        f"{name}_json_tokens": sum(counter.json(item) for item in values)
        for name, values in buckets.items()
    }
    system_content_tokens = sum(
        counter.text(content_text(item)) for item in buckets["system"]
    )
    current_user_content_tokens = sum(
        counter.text(content_text(item)) for item in buckets["current_user"]
    )
    prior_user_content_tokens = sum(
        counter.text(content_text(item)) for item in buckets["prior_user"]
    )
    tool_history_tokens = (
        token_counts["assistant_tool_call_json_tokens"]
        + token_counts["tool_output_json_tokens"]
    )
    conversation_history_tokens = (
        token_counts["prior_user_json_tokens"]
        + token_counts["assistant_tool_call_json_tokens"]
        + token_counts["tool_output_json_tokens"]
        + token_counts["assistant_text_json_tokens"]
        + token_counts["assistant_reasoning_json_tokens"]
        + token_counts["other_json_tokens"]
    )
    task_text_tokens = (
        token_counts["current_user_json_tokens"] + token_counts["prior_user_json_tokens"]
    )
    payload_key = "input" if api_style == "responses" else "messages"
    payload = {payload_key: items, "tools": tools}

    return {
        **token_counts,
        "system_content_tokens": system_content_tokens,
        "current_user_content_tokens": current_user_content_tokens,
        "prior_user_content_tokens": prior_user_content_tokens,
        "tool_schema_json_tokens": counter.json(tools),
        "tool_history_json_tokens": tool_history_tokens,
        "conversation_history_json_tokens": conversation_history_tokens,
        "task_text_json_tokens": task_text_tokens,
        "local_full_payload_json_tokens": counter.json(payload),
        "input_item_count": len(items),
        "system_message_count": len(buckets["system"]),
        "tool_count": len(tools),
        "local_tokenizer": counter.encoding_name,
        "component_counting_method": (
            "tiktoken over canonical compact JSON for each visible component; "
            "not an exact reconstruction of provider chat framing"
        ),
    }


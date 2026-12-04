"""Locate the CS769 checkout, packaged profiles and experiment outputs."""

from datetime import datetime, timezone
import os
from pathlib import Path
from uuid import uuid4

import cs769

SOURCE_PACKAGE = Path("base/research_runtime")


def package_root():
    return Path(cs769.__file__).resolve().parent


def _is_workspace(path):
    return all((path / marker).is_file() for marker in (
        "pyproject.toml", "conf/config.json", SOURCE_PACKAGE / "__main__.py",
    ))


def source_root():
    package = package_root()
    candidate = package.parent.parent
    if package == candidate / SOURCE_PACKAGE and _is_workspace(candidate):
        return candidate


def workspace_root():
    checkout = source_root()
    configured = os.environ.get("CS769_WORKSPACE")
    if configured:
        candidate = Path(configured).expanduser().resolve()
        if not _is_workspace(candidate):
            raise ValueError(f"CS769_WORKSPACE must point to a CS769 checkout: {candidate}")
        if checkout is not None and candidate != checkout:
            raise ValueError(f"CS769_WORKSPACE must match the loaded CS769 checkout: {checkout}")
        return candidate
    if checkout is not None:
        return checkout
    current = Path.cwd()
    return next((path for path in (current, *current.parents) if _is_workspace(path)), None)


def project_root():
    root = workspace_root()
    if root is None:
        raise RuntimeError("A CS769 checkout is required. Set CS769_WORKSPACE to its path.")
    return root


def config_catalog():
    checkout = source_root()
    candidate = checkout / "conf/config.json" if checkout else package_root() / "_profiles/config.json"
    if candidate.is_file():
        return candidate
    raise FileNotFoundError(f"CS769 configuration catalog is missing: {candidate}")


def output_identity(command, config):
    if command == "prepare":
        return {"dataset": "conversation_history", "model": "graph_memory", "task": "memory"}, "graph_preparation"
    provider = {"openai": "providers", "anthropic": "providers/anthropic", "qwen": "providers/qwen_provider"}
    task, purpose = {"run": ("run", "model_continuation"),
                     "prefix-source": ("prefix", "completed_prefix")}[command]
    return {"dataset": "function_calling", "model": provider[config.model["provider"]], "task": task}, purpose


def new_output(command, config):
    root = workspace_root()
    if root is None:
        raise ValueError("Default output needs a CS769 checkout. Use --output or set CS769_WORKSPACE.")
    components, purpose = output_identity(command, config)
    path = Path(components["dataset"], components["model"], components["task"], purpose)
    execution = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex
    return root / "experiment" / path / "executions" / execution / "artifacts"

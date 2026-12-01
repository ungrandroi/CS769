#!/usr/bin/env python3
"""Securely store API settings for the private BFCL token scan."""

from __future__ import annotations

import getpass
import hashlib
import json
import os
from pathlib import Path


ROOT = Path(__file__).resolve().parent
SECRET_PATH = ROOT / "secrets" / "api.json"


def ask(prompt: str, default: str | None = None) -> str:
    suffix = f" [{default}]" if default else ""
    value = input(f"{prompt}{suffix}: ").strip()
    return value or (default or "")


def main() -> None:
    os.umask(0o077)
    print("The API key will be hidden and stored only in the private secrets directory.")
    base_url = ask("OpenAI API base URL", "https://api.openai.com/v1")
    model = ask("Model ID", "gpt-5.1")
    api_style = ask("API style (chat_completions or responses)", "responses")
    if api_style not in {"chat_completions", "responses"}:
        raise SystemExit("API style must be chat_completions or responses")
    api_key = getpass.getpass("API key (hidden): ").strip()
    if not base_url:
        raise SystemExit("Base URL is required")
    if not api_key:
        raise SystemExit("API key is required")

    payload = {
        "base_url": base_url.rstrip("/"),
        "model": model,
        "api_style": api_style,
        "api_key": api_key,
    }
    SECRET_PATH.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(SECRET_PATH, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    os.chmod(SECRET_PATH, 0o600)

    fingerprint = hashlib.sha256(api_key.encode()).hexdigest()[:12]
    print(f"Saved: {SECRET_PATH}")
    print(f"Model: {model}")
    print(f"API style: {api_style}")
    print(f"Key fingerprint: sha256:{fingerprint}")


if __name__ == "__main__":
    main()

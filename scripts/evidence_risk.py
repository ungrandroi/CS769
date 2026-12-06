#!/usr/bin/env python3
"""Run the four-domain Evidence experiment with its pinned ToolCallMemory implementation."""

import os
from pathlib import Path
import sys


def main():
    root = Path(__file__).resolve().parents[1]
    project = root / 'vendor/toolcallmemory'
    entry = project / 'scripts/risk_model_training.py'
    if not entry.is_file():
        raise SystemExit('Initialize the method checkout: git submodule update --init --recursive vendor/toolcallmemory')
    if len(sys.argv) > 1 and sys.argv[1] == 'restore':
        entry = project / 'scripts/evidence_handoff.py'
    elif len(sys.argv) == 1 or sys.argv[1] not in ('--help', '-h', 'status') and not sys.argv[1].startswith('joint-'):
        raise SystemExit('Use restore, joint-prepare, joint-precheck, joint-train, joint-test, joint-run or status.')
    os.execv(sys.executable, [sys.executable, '-B', str(entry), *sys.argv[1:]])


if __name__ == '__main__':
    main()

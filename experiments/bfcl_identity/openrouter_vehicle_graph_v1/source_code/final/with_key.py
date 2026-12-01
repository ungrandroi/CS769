"""Load the user's private environment config without executing shell code."""

import os
import shlex
import sys
from pathlib import Path

path = Path('/home/sliang85/.config/openrouter/env.sh')
if not os.environ.get('OPENROUTER_API_KEY') and path.is_file():
    for line in path.read_text().splitlines():
        parts = shlex.split(line, comments=True)
        if parts and parts[0] == 'export':
            parts = parts[1:]
        if len(parts) == 1 and parts[0].startswith('OPENROUTER_API_KEY='):
            os.environ['OPENROUTER_API_KEY'] = parts[0].partition('=')[2]
if not os.environ.get('OPENROUTER_API_KEY'):
    print('export OPENROUTER_API_KEY="sk-or-v1-..."')
    raise SystemExit(1)
if len(sys.argv) < 2:
    raise SystemExit('Usage: with_key.py SCRIPT [ARGS]')
os.execv(sys.executable, [sys.executable, *sys.argv[1:]])

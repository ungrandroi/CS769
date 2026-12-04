"""Run the offline state-oracle and operation-imitation contracts."""
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import patch
sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'base'))
from source_package import load_checkout
load_checkout()
suite = unittest.defaultTestLoader.discover(str(ROOT / 'tests/product'), pattern='test_*.py')
with patch.object(socket.socket, 'connect', side_effect=AssertionError('Offline tests must not use the network')):
    result = unittest.TextTestRunner(verbosity=2).run(suite)
raise SystemExit(0 if result.wasSuccessful() else 1)

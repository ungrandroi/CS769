"""Public namespace for the state-oracle/risk-model study."""
from pathlib import Path
from cs769.runtime.paths import source_root
checkout = source_root()
if checkout is not None:
    __path__.append(str(checkout))
__path__.append(str(Path(__file__).parent / 'interfaces'))
from cs769.runtime.config import ExperimentConfig, load_config

# Reuse this repository's existing, pinned BFCL submodule.
import os
if checkout is not None:
    vendor = checkout / 'vendor/gorilla/berkeley-function-call-leaderboard/bfcl_eval'
    if vendor.is_dir():
        os.environ.setdefault('CS769_BFCL_ROOT', str(vendor))

"""Read state-risk configuration/results and invoke the study entry points."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'base'))
from source_package import load_checkout
load_checkout()
from cs769.command import main
if __name__ == '__main__':
    raise SystemExit(main())

#!/usr/bin/env python3
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'base'))
from source_package import load_checkout
load_checkout()
from cs769.tasks.risk_model_training.state_oracle_improvement import main
if __name__ == '__main__':
    main()

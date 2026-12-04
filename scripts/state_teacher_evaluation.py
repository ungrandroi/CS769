#!/usr/bin/env python3
"""Evaluate the existing constrained state teacher on the frozen travel test set."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'base'))
from source_package import load_checkout
load_checkout()
from cs769.tasks.risk_model_training.oracle_evaluation import main

if __name__ == '__main__':
    main()

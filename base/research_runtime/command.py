"""Dispatch the published state-risk commands without legacy CLI dependencies."""
import argparse
import json
import sys
from cs769.runtime.paths import project_root

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['config', 'status', 'training', 'teacher'])
    args = parser.parse_args(sys.argv[1:2])
    remaining = sys.argv[2:]
    if args.command == 'config':
        parser.parse_args()
        path = project_root() / 'conf/tasks/risk_model_training/config.json'
        print(json.dumps(json.loads(path.read_text()), indent=2))
        return 0
    if args.command == 'status':
        parser.parse_args()
        path = project_root() / 'experiment/graph_risk/risk_model/risk_model_training/travel_summary/executions/travel_fifty/reports/results.json'
        print(path.read_text())
        return 0
    sys.argv = [sys.argv[0], *remaining]
    if args.command == 'training':
        from cs769.tasks.risk_model_training.state_checkpoint_training import main as run
    else:
        from cs769.tasks.risk_model_training.state_checkpoint_evaluation import main as run
    run()
    return 0

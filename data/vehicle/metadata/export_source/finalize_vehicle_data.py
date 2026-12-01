"""Freeze vehicle export provenance and file hashes, without inference."""

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / 'data/vehicle'


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def main():
    snapshot = DATA / 'metadata/export_source'
    snapshot.mkdir(parents=True, exist_ok=True)
    paths = [ROOT / 'scripts/workflows' / name for name in [
        'export_vehicle_data.py', 'vehicle_history_counter.py', 'verify_vehicle_data.py', 'finalize_vehicle_data.py']]
    paths.append(ROOT / 'tests/test_vehicle_data_export.py')
    for path in paths:
        shutil.copy2(path, snapshot / path.name)
    (snapshot / 'sha256.json').write_text(json.dumps({p.name:sha(p) for p in sorted(snapshot.glob('*.py'))},indent=2)+'\n')
    existing_provenance = DATA / 'metadata/export_provenance.json'
    original_reference = json.loads(existing_provenance.read_text()).get('format_reference_commit') if existing_provenance.exists() else None
    provenance = {
        'destination': 'https://github.com/ungrandroi/CS769/tree/main/data/vehicle',
        'format_reference': 'data/travel',
        'format_reference_commit': original_reference or subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        'format_reference_tree': subprocess.check_output(['git','rev-parse','HEAD:data/travel'],cwd=ROOT,text=True).strip(),
        'models': ['gpt-5.1','meta/muse-glimmer-30b','qwen/qwen3.8-27b','google/gemini-3-flash-preview','anthropic/claude-sonnet-4.5'],
        'new_api_calls':0, 'new_cost_usd':0, 'model_weights_downloaded':False,
        'selected_quota':None, 'selection_scope':'all eligible unique model/task/condition representatives',
        'source_identity_runs':600, 'pre_correction_openrouter_runs_retained':480,
        'source_archive':'source_records/raw_export',
        'token_counter_calibration':'32 travel full histories and 32 travel boundary histories match exactly',
        'native_inputs_preserved':True,
        'api_view_note':'Derived analysis request alongside native_request; full native GPT response envelopes were not originally retained.',
        'schema':'selected-trajectory-v1'}
    (DATA / 'metadata/export_provenance.json').write_text(json.dumps(provenance,indent=2)+'\n')
    files = {str(path.relative_to(DATA)):sha(path) for path in sorted(DATA.rglob('*'))
             if path.is_file() and path.name not in {'verification.json','manifest.json'} }
    # Bundle manifest.json files are themselves evidence and must be included.
    for path in DATA.rglob('manifest.json'):
        if path.parent != DATA:
            files[str(path.relative_to(DATA))] = sha(path)
    for path in DATA.rglob('verification.json'):
        if path.parent != DATA:
            files[str(path.relative_to(DATA))] = sha(path)
    manifest = {'schema_version':'vehicle-export-manifest-v1','selected_trajectories':len(json.loads((DATA/'index.json').read_text())),
                'candidate_runs':600,'files':dict(sorted(files.items())),
                'manifest_excludes':['manifest.json','verification.json'], 'new_api_calls':0}
    (DATA / 'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print(json.dumps({'published_file_hashes':len(files),'selected':manifest['selected_trajectories']}),flush=True)


if __name__ == '__main__':
    main()

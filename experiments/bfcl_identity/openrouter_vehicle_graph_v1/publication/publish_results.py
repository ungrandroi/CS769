"""Export existing, audited evidence into the Git repository without inference."""

import argparse
import gzip
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

LOCAL = Path('/home/sliang85/openrouter_comparison')
ORIGINAL = LOCAL / 'results/vehicle_graph_v1'
CORRECTED = LOCAL / 'results/vehicle_graph_v1_corrected'
REPOSITORY = Path('/home/sliang85/workzone/cs769_sliang85_gpt51_vehicle')
DESTINATION = REPOSITORY / 'experiments/bfcl_identity/openrouter_vehicle_graph_v1'
INDEX = LOCAL / '.publication_source_index.json'


def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def export():
    audit = json.loads((CORRECTED / 'audit.json').read_text())
    if not audit['complete'] or audit['errors'] or audit['missing']:
        raise RuntimeError('Only the fully audited run can be published')
    DESTINATION.mkdir(parents=True, exist_ok=True)
    records = {}

    def include(source, target_relative, role, source_relative):
        target = DESTINATION / target_relative
        target.parent.mkdir(parents=True, exist_ok=True)
        transformation = 'identity'
        if source.suffix == '.jsonl':
            target = target.with_name(target.name + '.gz')
            with source.open('rb') as reader, target.open('wb') as writer:
                with gzip.GzipFile(filename='', mode='wb', fileobj=writer, mtime=0, compresslevel=9) as compressed:
                    shutil.copyfileobj(reader, compressed)
            transformation = 'gzip_lossless'
        elif source == CORRECTED / 'report.html':
            content = source.read_text().replace('.jsonl"', '.jsonl.gz"')
            target.write_text(content)
            transformation = 'html_download_links_to_gzip'
        else:
            shutil.copy2(source, target)
        records[str(target.relative_to(DESTINATION))] = {
            'source_role': role, 'source_relative_path': str(source_relative),
            'source_sha256': digest(source), 'source_bytes': source.stat().st_size,
            'transformation': transformation}

    for source in sorted(CORRECTED.rglob('*')):
        if not source.is_file():
            continue
        relative = source.relative_to(CORRECTED)
        if relative == Path('key_usage_final.json'):
            continue  # Account limit/remaining metadata is private; expense totals are public.
        include(source, relative, 'corrected_run', relative)
    for alias in audit['models']:
        directory = ORIGINAL / 'models' / alias['alias'] / 'identity'
        for source in sorted(directory.glob('*/rep_*.json.gz')):
            relative = source.relative_to(ORIGINAL)
            include(source, Path('original_run') / relative, 'original_run', relative)
    for name in ['requests', 'source_code', 'recoveries', 'pilot']:
        for source in sorted((ORIGINAL / name).rglob('*')):
            if source.is_file():
                relative = source.relative_to(ORIGINAL)
                include(source, Path('original_run') / relative, 'original_run', relative)
    for name in ['audit.json', 'environment_diagnosis.json', 'manifest.json', 'approval.json']:
        source = ORIGINAL / name
        include(source, Path('original_run') / name, 'original_run', Path(name))
    for source in sorted((LOCAL / 'results').glob('smoke_*/*')):
        if source.is_file():
            relative = Path('smoke') / source.name
            include(source, relative, 'greeting_test', source.name)
    helper = DESTINATION / 'publication/publish_results.py'
    helper.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(Path(__file__), helper)
    INDEX.write_text(json.dumps(records, indent=2) + '\n')
    print(json.dumps({'exported_source_files': len(records), 'destination': str(DESTINATION),
                      'published_megabytes': sum(p.stat().st_size for p in DESTINATION.rglob('*') if p.is_file()) / 1024**2}), flush=True)


def finalize():
    records = json.loads(INDEX.read_text())
    files = {}
    listed = subprocess.run(['git', 'ls-files', '--cached', '--others', '--exclude-standard', '-z', '--',
                             str(DESTINATION.relative_to(REPOSITORY))], cwd=REPOSITORY,
                            check=True, capture_output=True).stdout.decode().split('\0')
    for path in sorted({REPOSITORY / name for name in listed if name}):
        if not path.is_file() or path.name in {'publication_manifest.json', 'publication_validation.json'}:
            continue
        relative = str(path.relative_to(DESTINATION))
        provenance = dict(records.get(relative, {}))
        if relative == 'report.html':
            provenance['transformation'] = 'html_publication_data_availability_links'
        files[relative] = {'sha256': digest(path), 'bytes': path.stat().st_size, **provenance}
    availability = json.loads((DESTINATION / 'data_manifest.json').read_text())
    manifest = {
        'schema_version': 1, 'files': files,
        'canonical_run': 'corrected_run',
        'publication_scope': 'reports_figures_tables_and_source_only',
        'full_data_location_status': availability['status'],
        'full_data_url': availability['remote_url'],
        'source_run_locations': {'corrected_run': str(CORRECTED), 'original_run': str(ORIGINAL),
                                 'gpt_baseline': str(REPOSITORY / 'experiments/bfcl_identity/gpt51_vehicle_graph_v1')},
        'notes': [
            'No model inference was performed while publishing.',
            'Frozen Python snapshots are copied byte for byte.',
            'Full trajectory/graph/API data is hosted at the destination recorded in data_manifest.json.',
            'data_manifest.json inventories the separately retained data, including losslessly compressed JSONL.',
            'HTML download links point to DATA.md for the full-data location.',
            'All 480 original and 480 corrected Identity trajectories remain preserved locally.',
            'original_run/audit.json is the superseded, failed pre-correction audit; audit.json is the passing final audit.',
            'Original absolute paths are provenance; full-data audit requires the separate dataset and runtime.',
            'Raw API-key/account administration receipts and private environment files remain local.',
        ]}
    (DESTINATION / 'publication_manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(json.dumps({'manifest_files': len(files), 'total_megabytes': sum(v['bytes'] for v in files.values()) / 1024**2}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['export', 'finalize'])
    globals()[parser.parse_args().command]()

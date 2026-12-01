"""Verify published reports offline; optionally verify separately hosted data."""

import argparse
import csv
import gzip
import hashlib
import json
import math
import os
import re
import statistics
from collections import Counter, defaultdict
from html.parser import HTMLParser
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def digest(path, decompress=False):
    h = hashlib.sha256()
    opener = gzip.open if decompress else open
    with opener(path, 'rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def read_json(name):
    return json.loads((ROOT / name).read_text())


def read_csv(name):
    with (ROOT / name).open() as handle:
        return list(csv.DictReader(handle))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-root', type=Path)
    parser.add_argument('--write-report', action='store_true')
    args = parser.parse_args()
    checks = Counter()

    def require(condition, message):
        checks['assertions'] += 1
        if not condition:
            raise RuntimeError(message)

    manifest = read_json('publication_manifest.json')
    private_key = os.environ.get('OPENROUTER_API_KEY', '').encode()
    literal_key = re.compile(rb'(?:sk-or-v1-|sk-proj-)[A-Za-z0-9_-]{24,}')
    for name, info in manifest['files'].items():
        path = ROOT / name
        require(path.is_file() and path.resolve().is_relative_to(ROOT), f'Missing/invalid file: {name}')
        require(path.stat().st_size == info['bytes'] and digest(path) == info['sha256'], f'Published hash differs: {name}')
        if info.get('transformation') == 'identity':
            require(info['sha256'] == info['source_sha256'], f'Frozen source differs: {name}')
        content = path.read_bytes()
        require(not literal_key.search(content), f'API key literal in publication: {name}')
        if private_key:
            require(private_key not in content, f'Credential in publication: {name}')
        if path.suffix == '.zip':
            with ZipFile(path) as archive:
                require(archive.testzip() is None, f'Corrupt figure ZIP: {name}')
                for member in archive.namelist():
                    value = archive.read(member)
                    require(not literal_key.search(value) and (not private_key or private_key not in value),
                            f'Credential in figure ZIP: {name}')
        checks['published_files'] += 1
    for index in list((ROOT / 'source_code').rglob('sha256.json')) + list((ROOT / 'original_run/source_code').rglob('sha256.json')):
        for name, expected in json.loads(index.read_text()).items():
            path = index.parent / name
            require(path.is_file() and digest(path) == expected, f'Frozen snapshot differs: {path.relative_to(ROOT)}')
            checks['frozen_source_hashes'] += 1
    audit, summary = read_json('audit.json'), read_json('final_summary.json')
    require(audit['complete'] and not audit['errors'] and not audit['missing'], 'Final audit is incomplete')
    require(summary['complete'] and summary['new_gpt_api_calls'] == 0, 'Summary scope differs')
    require(audit['checks']['full_trajectory_replays'] == 600, 'Full-data replay audit coverage differs')
    scores = read_csv('per_run_results.csv')
    require(len(scores) == 600, 'Expected 600 per-run results')
    actual = defaultdict(Counter)
    for row in scores:
        actual[row['alias']]['n'] += 1
        actual[row['alias']]['passes'] += row['official_pass'] == 'True'
    for row in [audit['gpt_baseline'], *audit['models']]:
        require(actual[row['alias']]['n'] == 120 and actual[row['alias']]['passes'] == row['official_passes'],
                f'Score mismatch: {row["alias"]}')
    require(len(read_csv('per_question_comparison.csv')) == 40, 'Expected 40 input comparisons')
    require(len(read_csv('graph_metrics.csv')) == 600, 'Expected 600 graph measurements')
    require(len(read_csv('graph_size_summary.csv')) == 15, 'Expected 15 graph summaries')
    usage = read_csv('request_usage.csv')
    require(sum(int(r['api_attempts']) for r in usage) == sum(r['api_calls'] for r in audit['models']),
            'HTTP attempt count differs')
    cost = math.fsum(float(r['api_reported_cost_usd'] or 0) for r in usage) + summary['actual_test_cost_usd']
    require(abs(cost - summary['actual_total_usd']) < 1e-6 and cost <= 50, 'Cost totals/limit differ')
    require(abs(cost - summary['provider_key_usage_usd']) < 1e-6, 'Provider cost reconciliation differs')
    figures = read_json('history_tokens/validation.json')
    measurements = read_csv('history_tokens/trajectory_token_maxima.csv')
    plotted = [r for r in measurements if r['included_in_plot'] == 'True']
    require(figures['complete'] and len(measurements) == 480 and len(plotted) == 468, 'Plot coverage differs')
    groups = defaultdict(list)
    for row in plotted:
        groups[(row['alias'], row['variant'])].append(int(row['max_tool_history_json_tokens']))
    for row in read_csv('history_tokens/distribution_summary.csv'):
        values = groups[(row['alias'], row['variant'])]
        require(len(values) == int(row['plotted_trajectories']), 'Plot sample count differs')
        require(statistics.median(values) == float(row['p50']) and max(values) == float(row['p100']), 'Plot percentiles differ')
    for name, expected in read_json('history_tokens/artifact_sha256.json').items():
        require(digest(ROOT / 'history_tokens' / name) == expected, f'Original plot artifact differs: {name}')

    class Links(HTMLParser):
        def handle_starttag(self, tag, attributes):
            for key, value in attributes:
                if key in {'href', 'src'} and value and not value.startswith(('http:', 'https:', '#')):
                    require((ROOT / value.split('#')[0]).exists(), f'Broken HTML link: {value}')
    Links().feed((ROOT / 'report.html').read_text())
    for document in ('README.md', 'DATA.md'):
        for target in re.findall(r'\]\(([^)]+)\)', (ROOT / document).read_text()):
            if not target.startswith(('https:', 'http:', '#')):
                if target == 'publication_validation.json' and args.write_report:
                    continue  # This invocation creates the linked verification report.
                require((ROOT / target.split('#')[0]).exists(), f'Broken Markdown link: {target}')
    data = read_json('data_manifest.json')
    require(data['status'] in {'awaiting_user_data_destination','published'}, 'Data availability differs')
    if data['status'] == 'published':
        require(data['remote_url'] == 'https://github.com/ungrandroi/CS769/tree/main/data/vehicle/source_records/raw_export',
                'Unexpected published data destination')
    else:
        require(data['remote_url'] is None, 'Pending data has a destination')
    require(sum('/identity/' in name and name.startswith('models/') for name in data['files']) == 480, 'Final data inventory differs')
    require(sum('/identity/' in name and name.startswith('original_run/models/') for name in data['files']) == 480,
            'Original data inventory differs')
    if args.data_root:
        for name, info in data['files'].items():
            path = args.data_root / name
            require(path.is_file() and digest(path) == info['sha256'], f'Data hash differs: {name}')
            if info['transformation'] == 'gzip_lossless':
                require(digest(path, decompress=True) == info['source_sha256'], f'JSONL source hash differs: {name}')
            else:
                require(info['sha256'] == info['source_sha256'], f'Copied data source hash differs: {name}')
            checks['separate_data_files_verified'] += 1
    report = {'complete': True, 'scope': 'published_reports_tables_figures_and_frozen_source',
              'checks': dict(checks), 'full_data_in_git': data['status']=='published',
              'full_data_in_report_branch': False, 'full_data_url': data['remote_url'],
              'separate_data_verified': bool(args.data_root), 'new_model_api_calls': 0,
              'actual_total_usd': cost, 'historical_full_data_audit_complete': True}
    if args.write_report:
        (ROOT / 'publication_validation.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    main()

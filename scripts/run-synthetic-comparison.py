"""Run repeated baseline and reviewed synthetic investigations and evaluate frozen traces."""

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DISCOVERY = ROOT / 'scripts/run-ont-hypothesis-loop.py'


def invoke(command):
    started = time.monotonic()
    try:
        process = subprocess.run(command, capture_output=True, text=True, check=False)
        return {'returncode': process.returncode, 'stdout': process.stdout,
                'stderr': process.stderr, 'elapsed_seconds': time.monotonic() - started}
    except OSError as exc:
        return {'returncode': None, 'stdout': '', 'stderr': f'{type(exc).__name__}: {exc}',
                'elapsed_seconds': time.monotonic() - started}


def trace_details(path, evaluation):
    """Read only bytes that still match the independently verified trace."""
    try:
        content = Path(path).read_bytes()
        if hashlib.sha256(content).hexdigest() != evaluation.get('trace_sha256'):
            return None
        trace = json.loads(content)
        calls = [call for round_ in trace['rounds'] for call in round_['calls']]
        roles = {}
        for role in ('analyst', 'reviewer'):
            selected = [call for call in calls if call.get('role') == role]
            times = [call.get('elapsed_seconds') for call in selected]
            roles[role] = {'calls': len(selected), 'elapsed_seconds':
                           sum(times) if all(isinstance(value, (int, float))
                                             and not isinstance(value, bool) for value in times)
                           else 'unknown'}
        return {'configuration': (trace.get('model'), trace.get('thinking'), trace.get('limits')),
                'call_resources': roles}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def run_comparison(run, output, repetitions):
    if repetitions < 1:
        raise ValueError('repetitions must be positive')
    run, output = Path(run).resolve(), Path(output).resolve()
    # An exclusive directory prevents a rerun from replacing traces or scorecards.
    output.mkdir(parents=True, exist_ok=False)
    runs = []
    for index in range(repetitions):
        # Alternate order to avoid systematically favoring either variant.
        variants = ('baseline', 'reviewed') if index % 2 == 0 else ('reviewed', 'baseline')
        for variant in variants:
            name = f'{index + 1:03d}-{variant}'
            trace, freeze = output / f'{name}.trace.json', output / f'{name}.freeze.json'
            execution = invoke([sys.executable, str(DISCOVERY), '--run', str(run),
                                '--output', str(trace), '--variant', variant])
            item = {'repetition': index + 1, 'variant': variant, 'trace': str(trace),
                    'freeze': str(freeze), 'execution': execution}
            if trace.is_file():
                item['freezing'] = invoke([sys.executable, '-m', 'discovery_agent.research_evaluation',
                                           'freeze', str(trace), str(freeze)])
            else:
                item['freezing'] = {'returncode': None, 'stderr': 'trace unavailable'}
            runs.append(item)

    # Every available trace is frozen before any evaluator is invoked.
    for item in runs:
        if item['freezing']['returncode'] != 0:
            item['evaluation'] = {'status': 'not_evaluated', 'reason': 'freeze unavailable'}
            continue
        scorecard = output / f"{item['repetition']:03d}-{item['variant']}.evaluation.json"
        evaluation = invoke([sys.executable, '-m', 'discovery_agent.research_evaluation',
                             'evaluate', item['trace'], item['freeze'], '--output', str(scorecard)])
        item['evaluation_process'] = evaluation
        if evaluation['returncode'] != 0:
            item['evaluation'] = {'status': 'evaluation_failed', 'error': evaluation['stderr']}
            continue
        try:
            item['evaluation'] = json.loads(scorecard.read_text(encoding='utf-8'))
        except (OSError, ValueError) as exc:
            item['evaluation'] = {'status': 'evaluation_failed', 'error': str(exc)}
    configurations = []
    for item in runs:
        details = trace_details(item['trace'], item['evaluation'])
        if details is not None:
            configurations.append(details['configuration'])
            item['call_resources'] = details['call_resources']

    summary = {}
    for variant in ('baseline', 'reviewed'):
        group = [item for item in runs if item['variant'] == variant]
        evaluations = [item['evaluation'] for item in group]
        summary[variant] = {
            'reliability': {
                'attempted': len(group),
                'discovery_process_success': sum(item['execution']['returncode'] == 0 for item in group),
                'stopped': sum(result.get('status') == 'stopped' for result in evaluations),
                'failed': sum(result.get('status') == 'failed' for result in evaluations),
                'evaluation_failed_or_unavailable': sum(result.get('status') in
                    ('evaluation_failed', 'not_evaluated') for result in evaluations),
                'recovery': 'not_measured',
            },
            'result_quality': {'per_run': [result for result in evaluations],
                               'claim_entailment': 'not_measured'},
            'memory': 'not_measured',
            'resources': {'discovery_wall_seconds': [item['execution']['elapsed_seconds'] for item in group],
                          'evaluation_wall_seconds': [item.get('evaluation_process', {}).get('elapsed_seconds')
                                                      for item in group],
                          'model_calls_by_role': [item.get('call_resources', 'unknown')
                                                  for item in group],
                          'tokens': 'unknown', 'cost': 'unknown', 'peak_ram': 'unknown'},
            'review_effect_on_quality': 'not_measured',
        }
    fixtures = [item['evaluation'].get('fixture_sha256') for item in runs]
    # Configuration must match as well as the input; a failed preflight may have no fixture.
    comparable = (len(configurations) == len(runs) and all(fixtures)
                  and len(set(fixtures)) == 1 and all(configurations[0] == value for value in configurations)
                  and all(item['evaluation'].get('status') == 'stopped' for item in runs))
    report = {'schema_version': 1, 'exploratory': True, 'repetitions_per_variant': repetitions,
              'same_fixture_and_configuration': bool(comparable), 'runs': runs, 'dimensions': summary,
              'limitations': ['Stopped is not a quality or task-success verdict.',
                              'Review attribution and scientific claim entailment require independent assessment.',
                              'Wall times include process startup; unreported provider resources are unknown.']}
    with (output / 'comparison.json').open('x', encoding='utf-8') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True, help='preflighted synthetic pilot run')
    parser.add_argument('--output', type=Path, required=True, help='new comparison directory')
    parser.add_argument('--repetitions', type=int, default=3)
    args = parser.parse_args(argv)
    try:
        report = run_comparison(args.run, args.output, args.repetitions)
    except (OSError, ValueError) as exc:
        print(f'comparison failed: {exc}', file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if all(item['execution']['returncode'] == 0
                    and item['evaluation'].get('status') == 'stopped' for item in report['runs']) else 1


if __name__ == '__main__':
    raise SystemExit(main())

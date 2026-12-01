"""Run a bounded, model-backed investigation of the allowlisted synthetic FASTQ."""

import argparse
import hashlib
import json
import os
import signal
import subprocess
import sys
import threading
import time
from collections import Counter
from pathlib import Path

from discovery_agent.pilot import DUMMY, preflight, save

MODEL = 'openai-codex/gpt-6.2-sol'
MAX_ROUNDS = 3
MAX_CALLS = 6
CALL_TIMEOUT = 90
CALL_COST_USD = '0.25'
MAX_ITEMS = 6
MAX_TEXT = 600


def synthetic_evidence():
    """Compute observations from the fixed bytes, without executing a model-proposed test."""
    fastq = DUMMY.decode('ascii')
    lines = fastq.splitlines()
    records = []
    complement = str.maketrans('ACGT', 'TGCA')
    for index in range(0, len(lines), 4):
        header, sequence, _, quality = lines[index:index + 4]
        gc_count = sum(base in 'GC' for base in sequence)
        records.append({
            'id': header[1:],
            'sequence': sequence,
            'length': len(sequence),
            'quality': quality,
            'phred_scores': [ord(char) - 33 for char in quality],
            'gc_count': gc_count,
            'gc_fraction': gc_count / len(sequence),
            'reverse_complement': sequence.translate(complement)[::-1],
        })
    counts = Counter(record['sequence'] for record in records)
    return {
        'fastq': fastq,
        'sha256': hashlib.sha256(DUMMY).hexdigest(),
        'source': 'allowlisted synthetic fixture; not biological reads',
        'computed_by': 'host Python deterministic inspection of the fixed fixture',
        'records': records,
        'sequence_counts': dict(counts),
        'duplicate_sequence_counts': {seq: count for seq, count in counts.items() if count > 1},
        'read_count': len(records),
        'total_bases': sum(record['length'] for record in records),
    }


def text(value):
    return isinstance(value, str) and 0 < len(value.strip()) <= MAX_TEXT


def parse_response(raw, role, evidence_ids=(), claim_ids=()):
    if len(raw) > 16000:
        raise ValueError('response exceeds size limit')
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError('response must be a JSON object')
    if role == 'analyst':
        if set(value) != {'hypotheses', 'checks', 'claims', 'unresolved_questions', 'decision'}:
            raise ValueError('invalid analyst response')
        hypotheses, checks, claims = (value[key] for key in ('hypotheses', 'checks', 'claims'))
        if any(not isinstance(items, list) or len(items) > MAX_ITEMS
               for items in (hypotheses, checks, claims, value['unresolved_questions'])):
            raise ValueError('invalid analyst items')
        if (any(not text(item) for item in hypotheses + value['unresolved_questions'])
                or value['decision'] not in ('continue', 'evidence_sufficient', 'scientist_input')):
            raise ValueError('invalid analyst response')
        if any(not isinstance(check, dict) for check in checks):
            raise ValueError('invalid checks')
        ids = []
        for claim in claims:
            if (not isinstance(claim, dict)
                    or set(claim) != {'id', 'statement', 'kind', 'evidence_ids', 'consequential'}
                    or not text(claim['id']) or not text(claim['statement'])
                    or claim['kind'] not in ('observation', 'interpretation')
                    or type(claim['consequential']) is not bool
                    or not isinstance(claim['evidence_ids'], list)
                    or not claim['evidence_ids']
                    or any(not isinstance(eid, str) or eid not in evidence_ids
                           for eid in claim['evidence_ids'])):
                raise ValueError('invalid claim or evidence citation')
            ids.append(claim['id'])
        if len(ids) != len(set(ids)):
            raise ValueError('duplicate claim IDs')
    elif role == 'reviewer':
        if set(value) != {'verdicts', 'followup_checks'}:
            raise ValueError('invalid reviewer response')
        verdicts, checks = value['verdicts'], value['followup_checks']
        if (not isinstance(verdicts, list) or not isinstance(checks, list)
                or len(checks) > MAX_ITEMS or any(not isinstance(c, dict) for c in checks)):
            raise ValueError('invalid reviewer response')
        ids = []
        for verdict in verdicts:
            if (not isinstance(verdict, dict)
                    or set(verdict) != {'id', 'verdict', 'reasoning'}
                    or not text(verdict['id']) or not text(verdict['reasoning'])
                    or verdict['verdict'] not in ('supported', 'contradicted', 'uncertain')):
                raise ValueError('invalid reviewer verdict')
            ids.append(verdict['id'])
        if len(ids) != len(set(ids)) or set(ids) != set(claim_ids):
            raise ValueError('verdicts must cover exactly the reviewed claims')
    else:
        raise ValueError('unknown model role')
    return value


def execute_check(check, fixture):
    """Validate a bounded request and compute its result using host-owned code."""
    operation = check.get('operation')
    records = fixture['records']
    by_id = {record['id']: record for record in records}
    if operation == 'list_reads' and set(check) == {'operation'}:
        return [{'id': record['id'], 'sequence': record['sequence']} for record in records]
    if operation == 'sequence_count' and set(check) == {'operation', 'sequence'}:
        sequence = check['sequence']
        if isinstance(sequence, str) and 0 < len(sequence) <= 100 and set(sequence) <= set('ACGT'):
            return {'sequence': sequence, 'count': fixture['sequence_counts'].get(sequence, 0)}
    if operation == 'read_stats' and set(check) == {'operation', 'read_id'}:
        read_id = check['read_id']
        if isinstance(read_id, str) and read_id in by_id:
            return by_id[read_id]
    if operation == 'compare_reads' and set(check) == {'operation', 'read_ids'}:
        ids = check['read_ids']
        if (isinstance(ids, list) and len(ids) == 2
                and all(isinstance(item, str) and item in by_id for item in ids)):
            a, b = (by_id[item] for item in ids)
            return {'read_ids': ids, 'same_sequence': a['sequence'] == b['sequence'],
                    'reverse_complements': a['sequence'] == b['reverse_complement']}
    raise ValueError('invalid or unsupported evidence check')


def process_tree_rss(pid):
    """Sample summed resident bytes for the live Linux process tree."""
    pending = [pid]
    seen = set()
    total = 0
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        try:
            status = Path(f'/proc/{current}/status').read_text()
            rss = next(line for line in status.splitlines() if line.startswith('VmRSS:'))
            total += int(rss.split()[1]) * 1024
            for task in Path(f'/proc/{current}/task').iterdir():
                try:
                    pending.extend(int(child) for child in (task / 'children').read_text().split())
                except (OSError, ValueError):
                    continue
        except (OSError, StopIteration, ValueError):
            if current == pid:
                return None
    return total


def run_measured(command, call):
    proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            start_new_session=True)
    stop = threading.Event()
    peak = None

    def sample():
        nonlocal peak
        while not stop.is_set():
            rss = process_tree_rss(proc.pid)
            if rss is not None:
                peak = rss if peak is None else max(peak, rss)
            stop.wait(0.02)

    monitor = threading.Thread(target=sample, daemon=True)
    monitor.start()
    try:
        try:
            stdout, stderr = proc.communicate(timeout=CALL_TIMEOUT)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            stdout, stderr = proc.communicate()
            raise subprocess.TimeoutExpired(command, CALL_TIMEOUT, output=stdout, stderr=stderr)
        return subprocess.CompletedProcess(command, proc.returncode, stdout, stderr)
    finally:
        stop.set()
        monitor.join()
        if peak is not None:
            call['peak_ram'] = peak
            call['peak_ram_unit'] = 'bytes'
            call['peak_ram_method'] = 'sampled Linux process-tree RSS, 20ms interval'


def decode_events(raw):
    """Extract final assistant text and reported usage from OMP JSON-lines events."""
    messages = []
    for line in (raw or '').splitlines():
        try:
            event = json.loads(line)
        except (ValueError, TypeError):
            continue
        if not isinstance(event, dict) or event.get('type') != 'message_end':
            continue
        message = event.get('message')
        if isinstance(message, dict) and message.get('role') == 'assistant':
            messages.append(message)
    texts = []
    usages = []
    for message in messages:
        for block in message.get('content', []):
            if isinstance(block, dict) and block.get('type') == 'text':
                texts.append(block.get('text', ''))
        usage = message.get('usage')
        if isinstance(usage, dict) and usage:
            usages.append(usage)
    return '\n'.join(texts), usages


def model_call(role, prompt, round_record, output, trace, evidence_ids=(), claim_ids=()):
    call = {'role': role, 'model': MODEL, 'thinking': 'low', 'prompt': prompt,
            'status': 'started', 'usage': 'not_reported', 'peak_ram': 'not_measured'}
    round_record['calls'].append(call)
    save(output, trace)
    command = ['omp', '--model', MODEL, '--thinking', 'low', '--no-tools',
               '--no-extensions', '--no-skills', '--no-rules', '--no-context-files',
               '--no-session', '--no-title', '--mode', 'json', '--max-time', f'{CALL_TIMEOUT}s',
               '--max-cost', CALL_COST_USD, '-p', prompt]
    started = time.monotonic()
    try:
        proc = run_measured(command, call)
        response, usage = decode_events(proc.stdout)
        call.update(returncode=proc.returncode, stdout=response, stderr=proc.stderr,
                    events=proc.stdout)
        if usage:
            call['usage'] = usage
        if proc.returncode:
            raise RuntimeError(f'OMP exited with status {proc.returncode}')
        result = parse_response(response, role, evidence_ids, claim_ids)
        call.update(status='complete', result=result)
        return result
    except (OSError, subprocess.TimeoutExpired, ValueError, TypeError, RuntimeError) as exc:
        if isinstance(exc, subprocess.TimeoutExpired):
            def decode(value):
                return value.decode('utf-8', errors='replace') if isinstance(value, bytes) else value
            events = decode(exc.stdout)
            response, usage = decode_events(events)
            call.update(stdout=response or events, stderr=decode(exc.stderr), events=events)
            if usage:
                call['usage'] = usage
        call.update(status='failed', error=f'{type(exc).__name__}: {exc}')
        raise
    finally:
        call['elapsed_seconds'] = time.monotonic() - started
        save(output, trace)


def investigate(run, output, variant='baseline'):
    if variant not in ('baseline', 'reviewed'):
        raise ValueError('unknown variant')
    trace = {'status': 'running', 'variant': variant, 'model': MODEL, 'thinking': 'low',
             'limits': {'rounds': MAX_ROUNDS, 'calls': MAX_CALLS, 'checks_per_round': MAX_ITEMS,
                        'seconds_per_call': CALL_TIMEOUT, 'usd_per_call': CALL_COST_USD,
                        'cost_note': 'OMP limits subsequent requests; an in-flight request may exceed its limit'},
             'data_class': 'synthetic', 'tool_use': 'host-validated checks only', 'rounds': [],
             'evidence': [], 'claims': [], 'revisions': [], 'unresolved_questions': [],
             'discovery': 'not established; organism identity unresolved'}
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('x', encoding='utf-8') as f:
        json.dump(trace, f)
    try:
        preflight(run, 'public-dummy-hosted')
        fixture = synthetic_evidence()
        trace['fixture'] = {'sha256': fixture['sha256'], 'source': fixture['source']}
        seen_checks = set()
        pending_checks = []
        calls = 0
        for number in range(1, MAX_ROUNDS + 1):
            record = {'round': number, 'calls': [], 'checks': []}
            trace['rounds'].append(record)
            context = {'fixture': trace['fixture'], 'evidence': trace['evidence'],
                       'claims': trace['claims'], 'review': trace.get('review'),
                       'pending_review_checks': pending_checks,
                       'unresolved_questions': trace['unresolved_questions']}
            prompt = (
                'Investigate only the allowlisted synthetic FASTQ, not biology or organism identity. '
                'You have no tools. Request useful host checks; do not invent evidence. '
                'Available checks: {"operation":"list_reads"}, '
                '{"operation":"sequence_count","sequence":"ACGT"}, '
                '{"operation":"read_stats","read_id":"id"}, '
                '{"operation":"compare_reads","read_ids":["id1","id2"]}. '
                'Checks run after your response; cite only evidence IDs already in context. '
                'Return a complete current claim list (replacing the previous one) as JSON with '
                'exactly: {"hypotheses":["testable statement"],"checks":[check],'
                '"claims":[{"id":"id","statement":"statement","kind":"observation|interpretation",'
                '"evidence_ids":["evidence id"],"consequential":false}],'
                '"unresolved_questions":["question"],'
                '"decision":"continue|evidence_sufficient|scientist_input"}. '
                'Choose a stop decision when evidence is sufficient or scientist input is needed. '
                'Do not assert claims beyond the synthetic input. At most 6 items per list. Context: '
                + json.dumps(context))
            analyst = model_call('analyst', prompt, record, output, trace,
                                 {item['id'] for item in trace['evidence']})
            calls += 1
            record['hypotheses'] = analyst['hypotheses']
            old_claims = trace['claims']
            trace['claims'] = analyst['claims']
            trace['unresolved_questions'] = analyst['unresolved_questions']
            if old_claims != trace['claims']:
                trace['revisions'].append({'round': number, 'before': old_claims,
                                           'after': trace['claims']})
            # Review cannot edit claims or evidence; its verdicts are attributed separately.
            review_claims = [claim for claim in trace['claims']
                             if claim['consequential'] or claim['kind'] == 'interpretation']
            pending_checks = []
            if variant == 'reviewed' and review_claims and calls < MAX_CALLS:
                review_prompt = (
                    'Review these draft claims only against their cited host evidence. '
                    'Do not infer biological identity or change evidence. Return JSON exactly '
                    '{"verdicts":[{"id":"claim id","verdict":"supported|contradicted|uncertain",'
                    '"reasoning":"reason"}],"followup_checks":[check]}. '
                    'Give one verdict per claim. Follow-up checks use the same operations: '
                    'list_reads, sequence_count, read_stats, compare_reads. Context: '
                    + json.dumps({'claims': review_claims, 'evidence': trace['evidence']}))
                review = model_call('reviewer', review_prompt, record, output, trace,
                                    claim_ids=[claim['id'] for claim in review_claims])
                calls += 1
                record['review'] = review
                trace['review'] = review
                pending_checks = review['followup_checks']
            else:
                trace.pop('review', None)
            requests = analyst['checks'] + pending_checks
            for index, check in enumerate(requests):
                entry = {'request': check}
                record['checks'].append(entry)
                if index >= MAX_ITEMS:
                    entry.update(status='failed', error='per-round check budget exceeded')
                    continue
                try:
                    key = json.dumps(check, sort_keys=True)
                    if key in seen_checks:
                        raise ValueError('check already performed')
                    result = execute_check(check, fixture)
                    seen_checks.add(key)
                    evidence = {'id': f'E{len(trace["evidence"]) + 1}', 'request': check,
                                'result': result, 'source': 'host computation on synthetic fixture'}
                    trace['evidence'].append(evidence)
                    entry.update(status='complete', evidence_id=evidence['id'])
                except (ValueError, TypeError) as exc:
                    entry.update(status='failed', error=str(exc))
            save(output, trace)
            if analyst['decision'] != 'continue' and not requests:
                trace.update(status='stopped', stop_reason=analyst['decision'])
                break
            if not requests:
                trace.update(status='stopped', stop_reason='no_useful_check')
                break
            if not any(item['status'] == 'complete' for item in record['checks']):
                trace.update(status='stopped', stop_reason='no_useful_check')
                break
            if calls >= MAX_CALLS:
                trace.update(status='stopped', stop_reason='call_budget_exhausted')
                break
        else:
            trace.update(status='stopped', stop_reason='round_budget_exhausted')
        save(output, trace)
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, RuntimeError) as exc:
        trace.update(status='failed', error=f'{type(exc).__name__}: {exc}')
        save(output, trace)
        return 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True, help='new JSON trace file')
    parser.add_argument('--variant', choices=('baseline', 'reviewed'), default='baseline')
    args = parser.parse_args()
    try:
        return investigate(args.run.resolve(), args.output.resolve(), args.variant)
    except OSError as exc:
        print(f'Unable to create trace: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())

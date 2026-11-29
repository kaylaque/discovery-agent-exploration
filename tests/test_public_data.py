import gzip
import hashlib
import json
import subprocess
import sys


def run(*args):
    return subprocess.run([sys.executable, '-m', 'discovery_agent.public_data', *map(str, args)],
                          text=True, capture_output=True)


def test_admission_and_sampling_reproducible_without_header_leak(tmp_path):
    source = tmp_path / 'source.fastq.gz'
    with gzip.open(source, 'wt') as f:
        for i in range(10):
            f.write(f'@sensitive-name-{i}\nACGT\n+\nIIII\n')
    digest = hashlib.md5(source.read_bytes()).hexdigest()
    for suffix in ('a', 'b'):
        result = run('sample', '--input', source, '--md5', digest, '--size', source.stat().st_size,
                     '--reads', 4, '--seed', 3152364, '--output', tmp_path / f'{suffix}.fastq.gz',
                     '--evaluator-output', tmp_path / f'{suffix}.json')
        assert result.returncode == 0, result.stderr
    first = (tmp_path / 'a.fastq.gz').read_bytes()
    assert first == (tmp_path / 'b.fastq.gz').read_bytes()
    text = gzip.decompress(first).decode()
    assert 'sensitive' not in text
    assert text.count('@read-') == 4
    a = json.loads((tmp_path / 'a.json').read_text())
    assert a['selected_indices'] == [1, 3, 5, 9]
    b = json.loads((tmp_path / 'b.json').read_text())
    assert a['selected_indices'] == b['selected_indices']
    assert a['source_reads'] == 10
    assert a['source_bases'] == 40


def test_checksum_or_truncation_fails_without_outputs(tmp_path):
    source = tmp_path / 'source.fastq.gz'
    with gzip.open(source, 'wt') as f:
        f.write('@name\nACGT\n+\nIII\n')
    output = tmp_path / 'out.fastq.gz'
    labels = tmp_path / 'labels.json'
    digest = hashlib.md5(source.read_bytes()).hexdigest()
    for md5 in ('0' * 32, digest):
        result = run('sample', '--input', source, '--md5', md5, '--size', source.stat().st_size,
                     '--reads', 1, '--seed', 1, '--output', output, '--evaluator-output', labels)
        assert result.returncode != 0
        assert not output.exists()
        assert not labels.exists()

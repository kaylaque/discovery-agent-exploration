"""Checksum-verified, neutralized reservoir sampling of public FASTQ inputs.

This preparatory tool does not provide process isolation or biological identification.
"""

import argparse
import gzip
import hashlib
import json
import os
import random
import sqlite3
import sys
import tempfile
from pathlib import Path


def file_hashes(path):
    md5 = hashlib.md5(usedforsecurity=False)
    sha256 = hashlib.sha256()
    count = 0
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            count += len(block)
            md5.update(block)
            sha256.update(block)
    return count, md5.hexdigest(), sha256.hexdigest()


def sample(source, expected_md5, expected_size, sample_size, seed, output, evaluator_output):
    source = source.resolve(strict=True)
    output = output.absolute()
    evaluator_output = evaluator_output.absolute()
    if sample_size <= 0 or expected_size <= 0:
        raise ValueError('sample size and source size must be positive')
    if source in (output, evaluator_output) or output == evaluator_output:
        raise ValueError('source and output paths must differ')
    if output.exists() or evaluator_output.exists():
        raise ValueError('output already exists')
    if not output.parent.is_dir() or not evaluator_output.parent.is_dir():
        raise ValueError('output parent directories must exist')
    size, md5, sha256 = file_hashes(source)
    if size != expected_size or md5.lower() != expected_md5.lower():
        raise ValueError('source size or MD5 mismatch')
    rng = random.Random(seed)
    tmp_paths = []
    published = []
    try:
        with tempfile.NamedTemporaryFile(dir=evaluator_output.parent, delete=False) as temp:
            db_path = temp.name
            tmp_paths.append(db_path)
        db = sqlite3.connect(db_path)
        try:
            db.execute('CREATE TABLE selected (slot INTEGER PRIMARY KEY, idx INTEGER, header TEXT, seq TEXT, qual TEXT)')
            source_reads = source_bases = 0
            with gzip.open(source, 'rt', encoding='ascii', newline=None) as stream:
                while header := stream.readline():
                    seq, plus, qual = stream.readline(), stream.readline(), stream.readline()
                    if not seq or not plus or not qual:
                        raise ValueError('truncated FASTQ record')
                    header, seq, plus, qual = (x.rstrip('\r\n') for x in (header, seq, plus, qual))
                    if (not header.startswith('@') or not plus.startswith('+') or not seq or
                        len(seq) != len(qual) or any(not 33 <= ord(c) <= 126 for c in qual)):
                        raise ValueError('invalid FASTQ record')
                    index = source_reads
                    source_reads += 1
                    source_bases += len(seq)
                    slot = index if index < sample_size else rng.randrange(index + 1)
                    if slot < sample_size:
                        db.execute('INSERT OR REPLACE INTO selected VALUES (?, ?, ?, ?, ?)',
                                   (slot, index, header[1:], seq, qual))
            if source_reads < sample_size:
                raise ValueError('source has fewer reads than requested')
            db.commit()
            with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as temp:
                sample_path = temp.name
                tmp_paths.append(sample_path)
                selected_indices, original_headers = [], []
                sampled_bases = 0
                with gzip.GzipFile(fileobj=temp, mode='wb', filename='', mtime=0) as gz:
                    for number, (index, header, seq, qual) in enumerate(
                            db.execute('SELECT idx, header, seq, qual FROM selected ORDER BY idx'), 1):
                        gz.write(f'@read-{number:09d}\n{seq}\n+\n{qual}\n'.encode('ascii'))
                        selected_indices.append(index)
                        original_headers.append(header)
                        sampled_bases += len(seq)
        finally:
            db.close()
        _, _, sample_sha256 = file_hashes(Path(sample_path))
        record = {'schema_version': 1, 'sampler': 'python-random-algorithm-r-v1',
                  'python_version': sys.version.split()[0], 'source_bytes': size,
                  'source_md5': md5, 'source_sha256': sha256, 'source_reads': source_reads,
                  'source_bases': source_bases, 'seed': seed, 'sample_reads': sample_size,
                  'sample_bases': sampled_bases, 'sample_sha256': sample_sha256,
                  'selected_indices': selected_indices, 'original_headers': original_headers}
        with tempfile.NamedTemporaryFile(mode='w', dir=evaluator_output.parent, delete=False) as temp:
            tmp_paths.append(temp.name)
            json.dump(record, temp)
            temp.write('\n')
            labels_path = temp.name
        os.link(sample_path, output)
        published.append(output)
        os.link(labels_path, evaluator_output)
        published.append(evaluator_output)
        return {key: record[key] for key in ('source_reads', 'source_bases', 'sample_reads',
                                              'sample_bases', 'sample_sha256')}
    except BaseException:
        for path in published:
            path.unlink(missing_ok=True)
        raise
    finally:
        for path in tmp_paths:
            Path(path).unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('sample')
    p.add_argument('--input', type=Path, required=True)
    p.add_argument('--md5', required=True)
    p.add_argument('--size', type=int, required=True)
    p.add_argument('--reads', type=int, required=True)
    p.add_argument('--seed', type=int, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--evaluator-output', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = sample(args.input, args.md5, args.size, args.reads, args.seed,
                        args.output, args.evaluator_output)
        print(json.dumps(result))
        return 0
    except (OSError, ValueError, UnicodeError, sqlite3.Error, EOFError) as exc:
        print(json.dumps({'status': 'failed', 'error': str(exc)}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())

#!/usr/bin/env python3
"""Offline acceptance check for streamed search and retry behavior.

Only loopback-free mocked ``requests.Session.get`` calls are made. Each CLI
process receives an isolated HOME and dummy credentials. The test intentionally
holds the S2 response while a second, unpatched reader CLI inspects the OA data.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

W = Path(__file__).resolve().parents[1]
SCRIPTS = W / 'scripts'
RESEARCH = SCRIPTS / 'research.py'
LOG_DIR = W / 'tests' / 'logs'

OA_WORK = {
    'id': 'https://openalex.org/W999000001',
    'doi': 'https://doi.org/10.5555/stream-test',
    'title': 'Offline streaming acceptance paper',
    'authorships': [],
    'abstract_inverted_index': {'Offline': [0], 'streaming': [1], 'acceptance': [2]},
    'publication_date': '2025-01-01',
    'primary_location': {'source': {'display_name': 'Offline Test Journal'}},
    'open_access': {'is_oa': False},
    'locations': [],
    'referenced_works': [],
    'cited_by_count': 0,
    'is_retracted': False,
    'updated_date': '2025-01-02',
    'type': 'article',
    'relevance_score': 0.91,
    'rerank_score': 0.88,
}

# This bootstrap is run in a separate interpreter for each networked CLI. It
# replaces Session.get before importing research, so no socket can be opened.
BOOTSTRAP = r'''
import json, os, sys, time
from pathlib import Path
import requests
sys.path.insert(0, os.environ['STREAM_TEST_SCRIPTS'])
oa = {'meta': {'count': 1, 'next_cursor': None, 'reranked': True},
      'results': [json.loads(os.environ['STREAM_TEST_OA_WORK'])]}
s2paper = {'paperId': 'S999000001', 'title': 'Offline streaming S2 paper',
           'year': 2024, 'authors': [], 'abstract': 'Mock S2 result',
           'externalIds': {'DOI': '10.5555/stream-test-s2'}, 'venue': 'Offline S2 Journal'}
mode = os.environ.get('STREAM_TEST_MODE', '')
gate = Path(os.environ['STREAM_TEST_GATE'])
class Response:
    def __init__(self, status, data=None, body='', headers=None, url=''):
        self.status_code=status; self._data=data; self.text=body
        self.headers=headers or {}; self.url=url; self.ok=(200 <= status < 300)
        self.is_redirect=False; self.content=json.dumps(data if data is not None else {}).encode()
    def json(self): return self._data
def fake_get(self, url, params=None, **kwargs):
    params=params or {}
    if 'api.openalex.org' in url:
        return Response(200, oa, url=url)
    if 'semanticscholar.org' in url:
        if mode == 'review':
            deadline=time.monotonic()+20
            while not gate.exists() and time.monotonic()<deadline: time.sleep(.025)
            return Response(429, body='rate limited', headers={'Retry-After':'0.15'}, url=url)
        if mode == 'retry':
            return Response(200, {'total':1, 'offset':0, 'data':[s2paper]}, url=url)
        if mode.startswith('probe-'):
            query=params.get('query','')
            if query == 'empty': return Response(200, {'total':0,'offset':0,'data':[]}, url=url)
            if query == 'limited': return Response(429, body='rate limited', headers={'Retry-After':'17'}, url=url)
            if query == 'budget': return Response(429, body='daily_budget exceeded', headers={'Retry-After':'3600'}, url=url)
        raise AssertionError('unexpected S2 request: '+str(params))
    raise AssertionError('unexpected mocked request host '+url)
requests.Session.get=fake_get
if mode.startswith('probe-'):
    from pathlib import Path
    import sources
    label=mode.removeprefix('probe-')
    root=Path.home()/'probe'; run=root/'runs'/'probe'; run.mkdir(parents=True)
    sources.DATA=root/'pacing'; client=sources.Client(root,run,ttl=0)
    client.get_many([(label,sources.S2+'graph/v1/paper/search',
                      {'query':label,'limit':1,'fields':'title'}, {})])
    print(json.dumps([json.loads(x) for x in (run/'calls.jsonl').read_text().splitlines()]))
    sys.exit(0)
import research
sys.argv=['research']+json.loads(os.environ['STREAM_TEST_ARGV'])
research.main()
'''


def run_cli(home: Path, argv: list[str], *, mode: str = '', gate: Path | None = None,
            timeout: float = 40) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.update({
        'HOME': str(home),
        'LITERATURE_HOME': str(home / 'library'),
        'OPENALEX_API_KEY': 'DUMMY_OFFLINE_TEST_KEY',
        'SEMANTIC_SCHOLAR_API_KEY': 'DUMMY_OFFLINE_TEST_KEY',
        'STREAM_TEST_SCRIPTS': str(SCRIPTS),
        'STREAM_TEST_OA_WORK': json.dumps(OA_WORK),
        'STREAM_TEST_MODE': mode,
        'STREAM_TEST_GATE': str(gate or home / 'release_s2'),
        'STREAM_TEST_ARGV': json.dumps(argv),
        'PYTHONDONTWRITEBYTECODE': '1',
    })
    return subprocess.run([sys.executable, '-B', '-c', BOOTSTRAP], cwd=home,
                          env=env, text=True, capture_output=True, timeout=timeout)


def run_reader(home: Path, root: Path, run: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.update({'HOME': str(home), 'LITERATURE_HOME': str(home / 'library'),
                'OPENALEX_API_KEY': 'DUMMY_OFFLINE_TEST_KEY',
                'PYTHONDONTWRITEBYTECODE': '1'})
    return subprocess.run([sys.executable, '-B', str(RESEARCH), 'read', '--root',
                           str(root), '--run', run, '--batch', '5'], cwd=home,
                          env=env, text=True, capture_output=True, timeout=15)


def check(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> int:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime('%Y%m%dT%H%M%S')
    log_path = LOG_DIR / f'stream-test-{stamp}.log'
    output: list[str] = []
    with tempfile.TemporaryDirectory(prefix='openalex-stream-test-') as temp:
        home = Path(temp) / 'home'
        home.mkdir(mode=0o700)
        root = home / 'library'
        gate = home / 'release_s2'
        profile = home / 'profile.json'
        profile.write_text(json.dumps({
            'project': 'stream-test', 'start': 2020, 'end': 2026,
            'queries': [['streaming acceptance', 'streaming acceptance']],
            'directions': ['streaming'], 'rerank': True, 'fusion': 'auto',
            'crossref': False, 's2_limit': 5,
        }), encoding='utf-8')

        # Leave S2 blocked; wait until the OA record has become readable from
        # SQLite, then run the real reader CLI in another process.
        review = subprocess.Popen(
            [sys.executable, '-B', '-c', BOOTSTRAP], cwd=home,
            env={**os.environ, 'HOME': str(home), 'LITERATURE_HOME': str(root),
                 'OPENALEX_API_KEY': 'DUMMY_OFFLINE_TEST_KEY',
                 'SEMANTIC_SCHOLAR_API_KEY': 'DUMMY_OFFLINE_TEST_KEY',
                 'STREAM_TEST_SCRIPTS': str(SCRIPTS),
                 'STREAM_TEST_OA_WORK': json.dumps(OA_WORK),
                 'STREAM_TEST_MODE': 'review', 'STREAM_TEST_GATE': str(gate),
                 'STREAM_TEST_ARGV': json.dumps(['review', '--root', str(root),
                     '--config', str(profile), '--mode', 'quick', '--brief']),
                 'PYTHONDONTWRITEBYTECODE': '1'}, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        run_dir = None
        until = time.monotonic() + 15
        while time.monotonic() < until and review.poll() is None:
            candidates = list((root / 'runs').glob('*')) if (root / 'runs').exists() else []
            if candidates:
                run_dir = candidates[0]
                db_file = root / 'library.sqlite'
                if db_file.exists():
                    # Avoid sqlite3 access here: reader itself proves visibility.
                    # The run's raw OA cache is the transport-complete signal;
                    # give the streaming ingester a short window to commit it.
                    if list((root / 'raw').rglob('*.json.gz')):
                        reader = run_reader(home, root, run_dir.name)
                        output.append(f'concurrent reader rc={reader.returncode}\n{reader.stdout}{reader.stderr}')
                        if reader.returncode == 0 and 'Offline streaming acceptance paper' in reader.stdout:
                            break
            time.sleep(.03)
        gate.touch()
        try:
            stdout, stderr = review.communicate(timeout=25)
        except subprocess.TimeoutExpired:
            review.kill(); stdout, stderr = review.communicate()
            raise AssertionError('review process did not exit after S2 release')
        output.append(f'review rc={review.returncode}\n{stdout}{stderr}')
        if run_dir is None:
            output.append(f'review exited before run creation rc={review.returncode}\\n{stdout}{stderr}')
            raise AssertionError('review did not create a run')
        check(any('Offline streaming acceptance paper' in x for x in output),
              'OA paper was not readable while S2 was pending')
        check(review.returncode == 0, 'review failed')

        calls_path = run_dir / 'calls.jsonl'
        calls = [json.loads(line) for line in calls_path.read_text().splitlines()]
        check(any(c['name'].endswith('-oa') and c.get('raw') for c in calls),
              'review did not persist OA response')
        check(any(c['name'].endswith('-s2') and c['status'] in ('429','rate_limited') for c in calls),
              'review did not record S2 rate limit')
        retry_wait = next(c.get('retry_after_s', 0) for c in reversed(calls)
                          if c['name'].endswith('-s2') and c['status'] in ('429','rate_limited'))
        check(retry_wait >= 0.15, f'Retry-After was not honored: {retry_wait}')
        oa_calls_before = sum(c['name'].endswith('-oa') for c in calls)

        # The client persists Retry-After plus its small jitter in calls.jsonl.
        # Wait for that recorded cooldown so the retry reaches S2, not a local
        # cooldown short-circuit.
        time.sleep(retry_wait + 0.08)
        retried = run_cli(home, ['continue', '--root', str(root), '--run', run_dir.name,
                                 '--retry', '--mode', 'quick', '--brief'], mode='retry')
        output.append(f'retry rc={retried.returncode}\n{retried.stdout}{retried.stderr}')
        check(retried.returncode == 0, 'continue --retry failed')
        calls = [json.loads(line) for line in calls_path.read_text().splitlines()]
        oa_calls_after = sum(c['name'].endswith('-oa') for c in calls)
        check(oa_calls_after == oa_calls_before, 'retry duplicated the completed OA request')
        check(any(c['name'].endswith('-s2') and c['status'] == '200' and c.get('raw') for c in calls),
              'retry did not resume the previously rate-limited S2 stream')

        # Exercise the three request outcomes through the same transport layer.
        for label, expected in (('empty','200'),('limited','429'),('budget','quota_exhausted')):
            probe_home = home / ('probe-home-' + label); probe_home.mkdir(mode=0o700)
            probe = run_cli(probe_home, ['_probe'], mode='probe-' + label)
            output.append(f'{label} probe rc={probe.returncode}\n{probe.stdout}{probe.stderr}')
            check(probe.returncode == 0, f'{label} classification probe failed')
            probe_rows = json.loads(probe.stdout.strip().splitlines()[-1])
            status = probe_rows[0]['status']
            check(status == expected, f'{label} response misclassified as {status}')
            if label == 'empty':
                check(probe_rows[0].get('matched') == 0 and probe_rows[0].get('returned') == 0,
                      f'empty response lacks zero-hit evidence: {probe_rows[0]}')

    log_path.write_text('\n'.join(output) + '\nPASS\n', encoding='utf-8')
    print(f'PASS; log: {log_path}')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as exc:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        fail = LOG_DIR / f'stream-test-failure-{time.strftime("%Y%m%dT%H%M%S")}.log'
        fail.write_text(f'{type(exc).__name__}: {exc}\n', encoding='utf-8')
        print(f'FAIL: {exc}; log: {fail}', file=sys.stderr)
        raise

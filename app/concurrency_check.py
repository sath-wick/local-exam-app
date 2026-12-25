#!/usr/bin/env python3
"""Exercise 12 concurrent duplicate submissions against a running LocalExam server.

Usage:
  python concurrency_check.py --base http://127.0.0.1:3000

The script creates a temporary checker student directly in SQLite, starts one
attempt over HTTP, then sends twelve simultaneous idempotent submit requests
for that same attempt. It fails on any HTTP error or SQLITE_BUSY response.
"""
from __future__ import annotations

import argparse
import json
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server


def request(base, path, payload):
    body = json.dumps(payload).encode()
    req = Request(base.rstrip('/') + path, data=body, headers={'Content-Type': 'application/json'}, method='POST')
    try:
        with urlopen(req, timeout=15) as response:
            return response.status, json.loads(response.read().decode())
    except HTTPError as error:
        raw = error.read().decode(errors='replace')
        return error.code, json.loads(raw) if raw.startswith('{') else {'error': raw}
    except URLError as error:
        return 0, {'error': str(error.reason)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--base', default='http://127.0.0.1:3000')
    args = parser.parse_args()
    server.init_db()
    marker = 'Concurrency Check ' + uuid.uuid4().hex[:8]
    with server.db_connect() as con:
        student_id = con.execute('INSERT INTO students(name,roll_no,created_at) VALUES(?,?,?)', (marker, 'LOAD', server.iso(server.utc_now()))).lastrowid
    started = request(args.base, '/api/student/start', {'student_id': student_id})
    if started[0] != 200:
        raise SystemExit(f'Could not start checker attempt: HTTP {started[0]} {started[1]}')
    attempt_id = started[1]['id']
    results = []
    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = [pool.submit(request, args.base, f'/api/attempt/{attempt_id}/submit', {'submit_reason': 'manual'}) for _ in range(12)]
        for future in as_completed(futures):
            results.append(future.result())
    errors = [item for item in results if item[0] != 200 or 'SQLITE_BUSY' in str(item[1]).upper()]
    statuses = sorted(set(item[1].get('status') for item in results if isinstance(item[1], dict)))
    with server.db_connect() as con:
        row = con.execute('SELECT status,submit_reason FROM attempts WHERE id=?', (attempt_id,)).fetchone()
        con.execute('DELETE FROM students WHERE id=?', (student_id,))
    print(f'12 concurrent submissions completed; statuses returned: {statuses}')
    print(f'Final database state: status={row["status"]}, reason={row["submit_reason"]}')
    if errors:
        print('Failures:')
        for error in errors:
            print(error)
        raise SystemExit(1)
    if row['status'] != 'submitted':
        raise SystemExit(f'Unexpected final status: {row["status"]}')
    print('PASS: no SQLITE_BUSY errors and duplicate submits were idempotent.')


if __name__ == '__main__':
    main()

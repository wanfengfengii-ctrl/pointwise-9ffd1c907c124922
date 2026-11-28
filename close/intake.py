import json
from dataclasses import asdict

from issue.lookup import find_issue, read_issued_segment
from issue.passbook import find_pass, record_pass_use
from protocol import Problem, body_at, dump, found
from station.history import parse_receipt


def initialize_intake_store(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS intake_receipts (
        issue_no TEXT NOT NULL REFERENCES issues(issue_no), station_id TEXT NOT NULL,
        request_no TEXT NOT NULL, seq INTEGER NOT NULL, body TEXT NOT NULL,
        PRIMARY KEY (issue_no, station_id, request_no), UNIQUE (issue_no, station_id, seq)
    )''')


def _check_pass(conn, issue, entry, pass_no):
    current = found(find_pass(conn, pass_no), 'pass_not_found')
    ticket = current['ticket']
    binding = ticket['bindings'].get(entry.station_id)
    if (current['issue_no'] != issue['issue_no']
            or ticket['issue_no'] != issue['issue_no'] or ticket['class_id'] != issue['class_id']):
        raise Problem(409, 'receipt_identity_mismatch')
    if binding is None or binding['segment_id'] != entry.segment_id:
        raise Problem(409, 'receipt_origin_mismatch')
    if dump(binding['origin']) != dump(entry.origin):
        raise Problem(409, 'receipt_origin_mismatch')
    if current['status'] == 'refunded':
        raise Problem(409, 'pass_refunded')


def intake(conn, issue_no, payload):
    issue = found(find_issue(conn, issue_no), 'issue_not_found')
    entry, pass_no = parse_receipt(payload)
    if (entry.class_id != issue['class_id'] or entry.issue_no != issue_no
            or entry.station_id not in issue['allocation']):
        raise Problem(409, 'receipt_identity_mismatch')
    origin = read_issued_segment(issue, entry.segment_id)
    if origin is None or dump(origin) != dump(entry.origin):
        raise Problem(409, 'receipt_origin_mismatch')
    if pass_no is not None:
        _check_pass(conn, issue, entry, pass_no)
    body = {'status': 'collected',
            'receipt': {**asdict(entry), **({'pass_no': pass_no} if pass_no is not None else {})}}
    key = (issue_no, entry.station_id, entry.request_no)
    previous = body_at(conn, 'SELECT body FROM intake_receipts WHERE issue_no = ? AND station_id = ? AND request_no = ?', key)
    if previous is not None:
        if dump(previous) != dump(body):
            raise Problem(409, 'intake_conflict')
        return previous
    if conn.execute('SELECT 1 FROM closures WHERE issue_no = ? AND body IS NOT NULL', (issue_no,)).fetchone():
        raise Problem(409, 'class_sealed')
    if conn.execute('SELECT 1 FROM intake_receipts WHERE issue_no = ? AND station_id = ? AND seq = ?',
                    (issue_no, entry.station_id, entry.seq)).fetchone():
        raise Problem(409, 'intake_sequence_conflict')
    conn.execute('INSERT INTO intake_receipts VALUES (?, ?, ?, ?, ?)', (*key, entry.seq, dump(body)))
    if pass_no is not None:
        record_pass_use(conn, pass_no, entry.station_id)
    return body


def list_intake_receipts(conn, issue_no, station_id):
    rows = conn.execute('SELECT body FROM intake_receipts WHERE issue_no = ? AND station_id = ? ORDER BY seq',
                        (issue_no, station_id))
    return [json.loads(row['body'])['receipt'] for row in rows]

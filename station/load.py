from dataclasses import asdict

from issue.allocation import validate_allocation
from issue.receipt import make_issue_receipt
from lesson.segments import order_segments, validate_segments
from protocol import Problem, body_at, dump, identity
from station.balance import open_balance


def initialize_station_store(conn, station_id):
    identity(station_id)
    conn.execute('''CREATE TABLE IF NOT EXISTS terminal_identity (
        slot INTEGER PRIMARY KEY CHECK (slot = 1), station_id TEXT NOT NULL
    )''')
    conn.execute('INSERT OR IGNORE INTO terminal_identity VALUES (1, ?)', (station_id,))
    if conn.execute('SELECT station_id FROM terminal_identity WHERE slot = 1').fetchone()[0] != station_id:
        raise Problem(409, 'station_store_mismatch')
    conn.execute('''CREATE TABLE IF NOT EXISTS loaded (
        class_id TEXT PRIMARY KEY, issue_no TEXT NOT NULL UNIQUE, body TEXT NOT NULL
    )''')
    conn.execute('''CREATE TABLE IF NOT EXISTS balances (
        class_id TEXT PRIMARY KEY REFERENCES loaded(class_id), available TEXT NOT NULL
    )''')
    conn.execute('''CREATE TABLE IF NOT EXISTS listens (
        class_id TEXT NOT NULL REFERENCES loaded(class_id), station_id TEXT NOT NULL,
        request_no TEXT NOT NULL, seq INTEGER NOT NULL CHECK (seq > 0), body TEXT NOT NULL,
        PRIMARY KEY (class_id, station_id, request_no), UNIQUE (class_id, station_id, seq)
    )''')
    conn.execute('''CREATE TABLE IF NOT EXISTS handoffs (
        class_id TEXT NOT NULL REFERENCES loaded(class_id), transfer_no TEXT NOT NULL,
        effect TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY (class_id, transfer_no)
    )''')
    conn.execute('''CREATE TABLE IF NOT EXISTS ends (
        class_id TEXT PRIMARY KEY REFERENCES loaded(class_id), body TEXT NOT NULL
    )''')


def get_loaded_issue(conn, class_id):
    return body_at(conn, 'SELECT body FROM loaded WHERE class_id = ?', (identity(class_id),))


def load(conn, station_id, issue):
    identity(station_id)
    keys = {'issue_no', 'class_id', 'edition_no', 'revision', 'total', 'allocation', 'segments', 'receipt'}
    if not isinstance(issue, dict) or issue.keys() != keys:
        raise Problem(400, 'invalid_issue')
    class_id = identity(issue['class_id'])
    issue_no = identity(issue['issue_no'])
    edition_no = identity(issue['edition_no'])
    identity(issue['revision'])
    allocation = validate_allocation(issue['total'], issue['allocation'])
    if station_id not in allocation:
        raise Problem(409, 'station_not_allocated')
    expected_receipt = make_issue_receipt(issue_no, class_id, edition_no, issue['total'], allocation)
    if dump(issue['receipt']) != dump(asdict(expected_receipt)):
        raise Problem(409, 'invalid_issue_receipt')
    ordered = order_segments(validate_segments(issue['segments']))
    if issue['segments'] != [asdict(part) for part in ordered]:
        raise Problem(400, 'unordered_issue')
    previous = get_loaded_issue(conn, class_id)
    if previous is None:
        if conn.execute('SELECT 1 FROM loaded WHERE issue_no = ?', (issue_no,)).fetchone():
            raise Problem(409, 'loaded_issue_conflict')
        conn.execute('INSERT INTO loaded VALUES (?, ?, ?)', (class_id, issue_no, dump(issue)))
        open_balance(conn, class_id, allocation[station_id])
    elif dump(previous) != dump(issue):
        raise Problem(409, 'loaded_issue_conflict')
    return {'status': 'loaded', 'class_id': class_id, 'issue_no': issue_no,
            'station_id': station_id, 'initial': allocation[station_id]}

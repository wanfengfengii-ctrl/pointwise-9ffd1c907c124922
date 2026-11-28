import json

from protocol import Problem, dump, found, identity
from station.balance import available_units, change_available_units, spend_one
from station.end import get_end_record
from station.history import append_receipt, receipt
from station.load import get_loaded_issue


TICKET_FIELDS = {'pass_no', 'issue_no', 'class_id', 'sponsor', 'bindings'}
BINDING_FIELDS = {'segment_id', 'origin'}


def initialize_pass_store(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS pass_locks (
        class_id TEXT NOT NULL REFERENCES loaded(class_id), pass_no TEXT NOT NULL, sponsor TEXT NOT NULL,
        stage TEXT NOT NULL CHECK (stage IN ('held', 'moot')), body TEXT NOT NULL,
        PRIMARY KEY (class_id, pass_no)
    )''')
    conn.execute('''CREATE TABLE IF NOT EXISTS pass_closed (
        class_id TEXT NOT NULL REFERENCES loaded(class_id), pass_no TEXT NOT NULL,
        station_id TEXT NOT NULL, PRIMARY KEY (class_id, pass_no, station_id)
    )''')
    conn.execute('''CREATE TABLE IF NOT EXISTS pass_uses (
        class_id TEXT NOT NULL REFERENCES loaded(class_id), pass_no TEXT NOT NULL,
        station_id TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY (class_id, pass_no, station_id)
    )''')


def _load(conn, ticket):
    if not isinstance(ticket, dict):
        raise Problem(400, 'invalid_pass_ticket')
    class_id = ticket.get('class_id')
    if not isinstance(class_id, str) or not class_id.strip():
        raise Problem(400, 'invalid_pass_ticket')
    return found(get_loaded_issue(conn, class_id), 'class_not_loaded')


def _binding(conn, station_id, ticket):
    issue = _load(conn, ticket)
    if ticket.keys() != TICKET_FIELDS:
        raise Problem(400, 'invalid_pass_ticket')
    for value in (ticket['pass_no'], ticket['issue_no'], ticket['class_id'], ticket['sponsor']):
        identity(value)
    if (ticket['issue_no'], ticket['class_id']) != (issue['issue_no'], issue['class_id']):
        raise Problem(409, 'pass_issue_mismatch')
    bindings = ticket['bindings']
    if not isinstance(bindings, dict) or bindings.keys() != issue['allocation'].keys():
        raise Problem(409, 'pass_issue_mismatch')
    for part in bindings.values():
        if not isinstance(part, dict) or part.keys() != BINDING_FIELDS or not isinstance(part['origin'], dict):
            raise Problem(400, 'invalid_pass_ticket')
        identity(part['segment_id'])
        origin = next((item for item in issue['segments'] if item['segment_id'] == part['segment_id']), None)
        if origin is None or dump(origin) != dump(part['origin']):
            raise Problem(409, 'pass_origin_mismatch')
    if station_id not in bindings:
        raise Problem(409, 'station_not_on_pass')
    return issue, bindings[station_id]


def _lock(conn, class_id, pass_no):
    return conn.execute('SELECT sponsor, stage, body FROM pass_locks WHERE class_id = ? AND pass_no = ?',
                        (class_id, pass_no)).fetchone()


def _closed(conn, class_id, pass_no, station_id):
    return conn.execute('SELECT 1 FROM pass_closed WHERE class_id = ? AND pass_no = ? AND station_id = ?',
                        (class_id, pass_no, station_id)).fetchone() is not None


def _use(conn, class_id, pass_no, station_id):
    row = conn.execute('SELECT body FROM pass_uses WHERE class_id = ? AND pass_no = ? AND station_id = ?',
                       (class_id, pass_no, station_id)).fetchone()
    return None if row is None else json.loads(row['body'])


def _any_use(conn, class_id, pass_no):
    return conn.execute('SELECT 1 FROM pass_uses WHERE class_id = ? AND pass_no = ?',
                        (class_id, pass_no)).fetchone() is not None


def _close_station(conn, class_id, pass_no, station_id):
    conn.execute('INSERT OR IGNORE INTO pass_closed VALUES (?, ?, ?)', (class_id, pass_no, station_id))


def hold_pass(conn, station_id, ticket):
    issue, _ = _binding(conn, station_id, ticket)
    if ticket['sponsor'] != station_id:
        raise Problem(409, 'not_pass_sponsor')
    class_id, pass_no = issue['class_id'], ticket['pass_no']
    row = _lock(conn, class_id, pass_no)
    if row is not None:
        if row['body'] != dump(ticket):
            raise Problem(409, 'pass_conflict')
        return {'ticket': ticket, 'effect': row['stage']}
    if _closed(conn, class_id, pass_no, station_id):
        return {'ticket': ticket, 'effect': 'moot'}
    if available_units(conn, class_id) < 1:
        return {'ticket': ticket, 'effect': 'rejected'}
    spend_one(conn, class_id)
    conn.execute('INSERT INTO pass_locks VALUES (?, ?, ?, ?, ?)',
                 (class_id, pass_no, station_id, 'held', dump(ticket)))
    return {'ticket': ticket, 'effect': 'held'}


def release_pass(conn, station_id, ticket):
    issue, _ = _binding(conn, station_id, ticket)
    class_id, pass_no = issue['class_id'], ticket['pass_no']
    if _any_use(conn, class_id, pass_no):
        return {'ticket': ticket, 'effect': 'spent'}
    row = _lock(conn, class_id, pass_no)
    if row is not None and row['body'] != dump(ticket):
        raise Problem(409, 'pass_conflict')
    if row is not None and row['stage'] == 'held' and ticket['sponsor'] == station_id:
        change_available_units(conn, class_id, 1)
        conn.execute("UPDATE pass_locks SET stage = 'moot' WHERE class_id = ? AND pass_no = ?",
                     (class_id, pass_no))
        _close_station(conn, class_id, pass_no, station_id)
        return {'ticket': ticket, 'effect': 'released'}
    _close_station(conn, class_id, pass_no, station_id)
    return {'ticket': ticket, 'effect': 'moot'}


def pass_state(conn, station_id, class_id, pass_no):
    found(get_loaded_issue(conn, class_id), 'class_not_loaded')
    identity(pass_no)
    use = _use(conn, class_id, pass_no, station_id)
    answer = {'class_id': class_id, 'pass_no': pass_no, 'station_id': station_id,
              'stage': 'absent', 'ended': get_end_record(conn, class_id) is not None}
    if use is not None:
        answer['stage'] = 'spent'
        answer['receipt'] = use
        return answer
    row = _lock(conn, class_id, pass_no)
    if row is not None:
        if row['stage'] == 'moot' or _closed(conn, class_id, pass_no, station_id):
            answer['stage'] = 'moot'
        elif row['sponsor'] == station_id:
            answer['stage'] = 'held'
    elif _closed(conn, class_id, pass_no, station_id):
        answer['stage'] = 'moot'
    return answer


def listen_pass(conn, station_id, ticket, request_no):
    identity(request_no)
    issue, binding = _binding(conn, station_id, ticket)
    class_id, pass_no = issue['class_id'], ticket['pass_no']
    previous = receipt(conn, class_id, station_id, request_no)
    if previous is not None:
        if previous.get('pass_no') != pass_no or previous['segment_id'] != binding['segment_id']:
            raise Problem(409, 'listen_conflict')
        return previous
    if get_end_record(conn, class_id) is not None:
        raise Problem(409, 'station_ended')
    if _use(conn, class_id, pass_no, station_id) is not None:
        raise Problem(409, 'pass_already_used')
    row = _lock(conn, class_id, pass_no)
    if row is not None and row['body'] != dump(ticket):
        raise Problem(409, 'pass_conflict')
    if _closed(conn, class_id, pass_no, station_id) or (row is not None and row['stage'] == 'moot'):
        raise Problem(409, 'pass_closed')
    if ticket['sponsor'] == station_id and row is None:
        # A sponsor listen without a prior hold still locks one unit.
        if available_units(conn, class_id) < 1:
            raise Problem(409, 'insufficient_units')
        spend_one(conn, class_id)
        conn.execute('INSERT INTO pass_locks VALUES (?, ?, ?, ?, ?)',
                     (class_id, pass_no, station_id, 'held', dump(ticket)))
    body = append_receipt(conn, issue, station_id, request_no, binding['origin'], pass_no)
    conn.execute('INSERT INTO pass_uses VALUES (?, ?, ?, ?)', (class_id, pass_no, station_id, dump(body)))
    if ticket['sponsor'] == station_id:
        conn.execute("UPDATE pass_locks SET stage = 'moot' WHERE class_id = ? AND pass_no = ?",
                     (class_id, pass_no))
    return body

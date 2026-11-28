import json

from issue.lookup import find_issue
from protocol import Problem, database, dump, found, identity


PASS_COLUMNS = 'pass_no, issue_no, class_id, sponsor, status, body, refund_no, refund_json, used_stations'


def initialize_pass_store(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS passes (
        pass_no TEXT PRIMARY KEY, issue_no TEXT NOT NULL REFERENCES issues(issue_no),
        class_id TEXT NOT NULL, sponsor TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('pending', 'open', 'used', 'refunded')),
        body TEXT NOT NULL, refund_no TEXT, refund_json TEXT,
        used_stations TEXT NOT NULL DEFAULT '[]'
    )''')


def _read(conn, pass_no):
    return conn.execute(f'SELECT {PASS_COLUMNS} FROM passes WHERE pass_no = ?', (identity(pass_no),)).fetchone()


def _decode(row):
    return {
        'pass_no': row['pass_no'], 'issue_no': row['issue_no'], 'class_id': row['class_id'],
        'sponsor': row['sponsor'], 'status': row['status'], 'ticket': json.loads(row['body']),
        'refund_no': row['refund_no'],
        'refund': None if row['refund_json'] is None else json.loads(row['refund_json']),
        'used_stations': json.loads(row['used_stations']),
    }


def find_pass(conn, pass_no):
    row = _read(conn, pass_no)
    return None if row is None else _decode(row)


def list_passes(conn, issue_no):
    rows = conn.execute(f'SELECT {PASS_COLUMNS} FROM passes WHERE issue_no = ? ORDER BY pass_no',
                        (identity(issue_no),))
    return [_decode(row) for row in rows]


def pass_receipts(conn, pass_no):
    rows = conn.execute('SELECT body FROM intake_receipts WHERE issue_no = ('
                        'SELECT issue_no FROM passes WHERE pass_no = ?)', (identity(pass_no),))
    collected = {}
    for row in rows:
        receipt = json.loads(row['body'])['receipt']
        if receipt.get('pass_no') == pass_no:
            collected[receipt['station_id']] = receipt
    return collected


def _ticket(issue, pass_no, sponsor, segments):
    bindings = {}
    for station, segment_id in segments.items():
        origin = next((part for part in issue['segments'] if part['segment_id'] == segment_id), None)
        if origin is None:
            raise Problem(409, 'segment_not_issued')
        bindings[station] = {'segment_id': segment_id, 'origin': origin}
    return {'pass_no': pass_no, 'issue_no': issue['issue_no'], 'class_id': issue['class_id'],
            'sponsor': sponsor, 'bindings': bindings}


def _ticket_matches(ticket, issue, pass_no, sponsor, segments):
    try:
        return dump(_ticket(issue, pass_no, sponsor, segments)) == dump(ticket)
    except Problem:
        return False


def open_pass(path, station_call, issue_no, pass_no, sponsor, segments):
    for value in (issue_no, pass_no, sponsor):
        identity(value)
    if not isinstance(segments, dict) or len(segments) != 2:
        raise Problem(400, 'expected_two_stations')
    for station, segment_id in segments.items():
        identity(station)
        identity(segment_id)
    with database(path) as conn:
        issue = found(find_issue(conn, issue_no), 'issue_not_found')
        if segments.keys() != issue['allocation'].keys() or sponsor not in segments:
            raise Problem(409, 'pass_station_mismatch')
        ticket = _ticket(issue, pass_no, sponsor, segments)
        previous = _read(conn, pass_no)
        if previous is not None:
            current = _decode(previous)
            if (current['issue_no'] != issue_no
                    or not _ticket_matches(current['ticket'], issue, pass_no, sponsor, segments)):
                raise Problem(409, 'pass_conflict')
            # Opening is replayable by the original number and parameters once it
            # has settled; the ticket value never changes after that.
            if current['status'] != 'pending':
                return {'status': 'open', 'pass_no': pass_no, 'ticket': current['ticket']}
        else:
            if conn.execute('SELECT 1 FROM passes WHERE issue_no = ?', (issue_no,)).fetchone():
                raise Problem(409, 'issue_pass_exists')
            if conn.execute('SELECT 1 FROM closures WHERE issue_no = ? AND body IS NOT NULL',
                            (issue_no,)).fetchone():
                raise Problem(409, 'class_sealed')
            conn.execute('INSERT INTO passes (pass_no, issue_no, class_id, sponsor, status, body) '
                         'VALUES (?, ?, ?, ?, ?, ?)',
                         (pass_no, issue_no, issue['class_id'], sponsor, 'pending', dump(ticket)))

    answer = station_call(sponsor, '/pass/hold', {'station_id': sponsor, 'ticket': ticket})
    if answer is None:
        return {'status': 'pending', 'pass_no': pass_no}
    if dump(answer.get('ticket')) != dump(ticket):
        raise Problem(502, 'pass_identity_mismatch')
    effect = answer.get('effect')
    if effect == 'rejected':
        with database(path, write=True) as conn:
            conn.execute("DELETE FROM passes WHERE pass_no = ? AND status = 'pending'", (pass_no,))
        raise Problem(409, 'insufficient_units')
    if effect != 'held':
        return {'status': 'pending', 'pass_no': pass_no}
    with database(path, write=True) as conn:
        conn.execute("UPDATE passes SET status = 'open' WHERE pass_no = ? AND status = 'pending'", (pass_no,))
        current = _decode(_read(conn, pass_no))
    return {'status': current['status'], 'pass_no': pass_no, 'ticket': current['ticket']}


def record_pass_use(conn, pass_no, station_id):
    row = _read(conn, pass_no)
    if row is None:
        raise Problem(409, 'pass_not_found')
    used = json.loads(row['used_stations'])
    if station_id not in used:
        used.append(station_id)
    status = 'used' if row['status'] != 'refunded' else 'refunded'
    conn.execute('UPDATE passes SET status = ?, used_stations = ? WHERE pass_no = ?',
                 (status, dump(used), pass_no))


def _read_state(station_call, station_id, ticket, class_id, pass_no):
    answer = station_call(station_id, '/pass/state',
                          {'station_id': station_id, 'class_id': class_id, 'pass_no': pass_no})
    if answer is None:
        return None
    if (answer.get('pass_no'), answer.get('class_id')) != (pass_no, class_id):
        return None
    return answer


def _verdict(states, bindings):
    spent = [station for station in bindings
             if states.get(station) and states[station].get('stage') == 'spent']
    if spent:
        return 'used', spent
    unknown = [station for station in bindings if states.get(station) is None]
    if unknown:
        return 'pending', {'unknown': unknown}
    live = [station for station in bindings
            if states[station].get('stage') in ('held', 'absent') and not states[station].get('ended')]
    if live:
        return 'pending', {'can_still_listen': live}
    return 'refundable', {}


def _reject(current, refund_no, reason):
    return {'status': 'rejected', 'pass_no': current['pass_no'], 'refund_no': refund_no, 'reason': reason}


def _finish(path, pass_no, status, refund_no, result):
    with database(path, write=True) as conn:
        conn.execute('UPDATE passes SET status = ?, refund_no = ?, refund_json = ? WHERE pass_no = ?',
                     (status, refund_no, dump(result), pass_no))
    return result


def _store_pending(path, pass_no, refund_no, result):
    with database(path, write=True) as conn:
        conn.execute('UPDATE passes SET refund_no = ?, refund_json = ? WHERE pass_no = ?',
                     (refund_no, dump(result), pass_no))
    return result


def refund_pass(path, station_call, pass_no, refund_no):
    for value in (pass_no, refund_no):
        identity(value)
    with database(path) as conn:
        row = _read(conn, pass_no)
        if row is None:
            raise Problem(404, 'pass_not_found')
        current = _decode(row)
        if current['refund_no'] is not None and current['refund_no'] != refund_no:
            raise Problem(409, 'refund_conflict')
        if current['status'] == 'refunded':
            return current['refund']
        collected = pass_receipts(conn, pass_no)
    # A known use (via verified intake or a prior confirmed refusal) settles the
    # refund immediately, even if the other station is unreachable.
    if current['status'] == 'used':
        return _finish(path, pass_no, 'used', refund_no, _reject(current, refund_no, 'pass_used'))
    if collected:
        with database(path, write=True) as conn:
            record_pass_use(conn, pass_no, next(iter(collected)))
        return _finish(path, pass_no, 'used', refund_no, _reject(current, refund_no, 'pass_used'))

    ticket = current['ticket']
    bindings = ticket['bindings']
    class_id = ticket['class_id']
    states = {station: _read_state(station_call, station, ticket, class_id, pass_no) for station in bindings}
    verdict, detail = _verdict(states, bindings)
    if verdict == 'used':
        with database(path, write=True) as conn:
            for station in detail:
                record_pass_use(conn, pass_no, station)
        return _finish(path, pass_no, 'used', refund_no, _reject(current, refund_no, 'pass_used'))
    if verdict == 'pending':
        return _store_pending(path, pass_no, refund_no,
                              {'status': 'pending', 'pass_no': pass_no, 'refund_no': refund_no,
                               'reason': 'evidence_incomplete', **detail})

    # Release the non-sponsor sides first so a partial failure never returns the
    # sponsor's unit while another station can still take a first listen. Stop at
    # the first unavailable station; the sponsor's lock stays in place.
    order = sorted(bindings, key=lambda station: station == ticket['sponsor'])
    effects = {}
    unavailable = None
    for station in order:
        answer = station_call(station, '/pass/release', {'station_id': station, 'ticket': ticket})
        effect = None if answer is None else answer.get('effect')
        if effect is None:
            unavailable = station
            break
        effects[station] = effect
    if unavailable is not None:
        return _store_pending(path, pass_no, refund_no,
                              {'status': 'pending', 'pass_no': pass_no, 'refund_no': refund_no,
                               'reason': 'release_unavailable', 'unknown': [unavailable]})
    if 'spent' in effects.values():
        with database(path, write=True) as conn:
            for station, effect in effects.items():
                if effect == 'spent':
                    record_pass_use(conn, pass_no, station)
        return _finish(path, pass_no, 'used', refund_no, _reject(current, refund_no, 'pass_used'))

    result = {'status': 'refunded', 'pass_no': pass_no, 'refund_no': refund_no,
              'sponsor': ticket['sponsor'], 'released': effects}
    return _finish(path, pass_no, 'refunded', refund_no, result)


def pass_status(conn, pass_no):
    row = found(_read(conn, pass_no), 'pass_not_found')
    current = _decode(row)
    receipts = pass_receipts(conn, pass_no)
    status = current['status']
    if status != 'refunded' and (receipts or status == 'used'):
        status = 'used'
    return {'pass_no': pass_no, 'issue_no': current['issue_no'], 'status': status, 'receipts': receipts}


def pass_close_views(conn, issue_no):
    """Return the single pass closing view for an issue, or a pending reason."""
    records = list_passes(conn, issue_no)
    if not records:
        return {'status': 'ready', 'pass': None}
    current = records[0]
    pass_no = current['pass_no']
    ticket = current['ticket']
    receipts = pass_receipts(conn, pass_no)
    stations = {}
    for station in ticket['bindings']:
        entry = receipts.get(station)
        if entry is not None:
            stations[station] = {'status': 'used', 'request_no': entry['request_no'], 'seq': entry['seq']}
        else:
            stations[station] = {'status': 'unused'}
    if receipts:
        status = 'used'
    elif current['status'] == 'refunded':
        status = 'refunded'
    else:
        return {'status': 'pending', 'reason': 'pass_unsettled', 'pass_no': pass_no}
    return {'status': 'ready',
            'pass': {'pass_no': pass_no, 'sponsor': current['sponsor'], 'status': status,
                     'stations': stations}}

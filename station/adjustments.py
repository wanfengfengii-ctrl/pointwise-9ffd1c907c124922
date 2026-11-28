from protocol import Problem, dump, found, identity, units
from station.balance import available_units, change_available_units
from station.load import get_loaded_issue


def _check(conn, station_id, transfer, role=None):
    fields = {'class_id', 'issue_no', 'transfer_no', 'source', 'target', 'units'}
    if not isinstance(transfer, dict) or transfer.keys() != fields:
        raise Problem(400, 'invalid_transfer')
    for field in fields - {'units'}:
        identity(transfer[field])
    units(transfer['units'], minimum=1)
    parties = {transfer['source'], transfer['target']}
    if station_id not in parties or (role is not None and station_id != transfer[role]):
        raise Problem(409, 'wrong_transfer_station')
    issue = found(get_loaded_issue(conn, transfer['class_id']), 'class_not_loaded')
    if len(parties) != 2 or parties != issue['allocation'].keys() or issue['issue_no'] != transfer['issue_no']:
        raise Problem(409, 'transfer_issue_mismatch')


def _key(transfer):
    return transfer['class_id'], transfer['transfer_no']


def _effect(conn, transfer):
    row = conn.execute('SELECT body, effect FROM handoffs WHERE class_id = ? AND transfer_no = ?',
                       _key(transfer)).fetchone()
    if row is None:
        return 'absent'
    if row['body'] != dump(transfer):
        raise Problem(409, 'handoff_conflict')
    return row['effect']


def _save(conn, transfer, effect):
    conn.execute('''INSERT INTO handoffs (class_id, transfer_no, effect, body) VALUES (?, ?, ?, ?)
        ON CONFLICT(class_id, transfer_no) DO UPDATE SET effect = excluded.effect''',
                 (*_key(transfer), effect, dump(transfer)))
    return _answer(transfer, effect)


def _answer(transfer, effect):
    return {'transfer': transfer, 'effect': effect}


def hold_transfer_units(conn, station_id, transfer):
    _check(conn, station_id, transfer, 'source')
    effect = _effect(conn, transfer)
    if effect != 'absent':
        return _answer(transfer, effect)
    class_id = transfer['class_id']
    amount = transfer['units']
    if available_units(conn, class_id) < amount:
        return _save(conn, transfer, 'rejected')
    change_available_units(conn, class_id, -amount)
    return _save(conn, transfer, 'held')


def apply_transfer_credit(conn, station_id, transfer):
    _check(conn, station_id, transfer, 'target')
    effect = _effect(conn, transfer)
    if effect != 'absent':
        return _answer(transfer, effect)
    change_available_units(conn, transfer['class_id'], transfer['units'])
    return _save(conn, transfer, 'credited')


def close_transfer_credit(conn, station_id, transfer):
    _check(conn, station_id, transfer, 'target')
    effect = _effect(conn, transfer)
    if effect == 'absent':
        return _save(conn, transfer, 'closed')
    return _answer(transfer, effect)


def return_transfer_units(conn, station_id, transfer):
    _check(conn, station_id, transfer, 'source')
    effect = _effect(conn, transfer)
    if effect == 'held':
        change_available_units(conn, transfer['class_id'], transfer['units'])
    elif effect != 'absent':
        return _answer(transfer, effect)
    # A return can arrive before a delayed hold. Record this outcome in both cases.
    return _save(conn, transfer, 'returned')


def read_transfer_effect(conn, station_id, transfer):
    _check(conn, station_id, transfer)
    return _answer(transfer, _effect(conn, transfer))

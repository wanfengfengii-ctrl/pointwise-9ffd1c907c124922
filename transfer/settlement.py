import json
from dataclasses import dataclass

from protocol import Problem, body_at, database, dump, found


@dataclass(frozen=True)
class TransferSettlement:
    transfer: dict
    status: str

    def move_view(self):
        return {**self.transfer, 'status': self.status}

    def withdrawal_view(self, withdraw_no):
        result = {'class_id': self.transfer['class_id'], 'transfer_no': self.transfer['transfer_no'],
                  'withdraw_no': withdraw_no, 'status': self.status}
        if self.status in ('moved', 'rejected'):
            result.update(status='conflict', reason=self.status)
        return result


def initialize_transfer_store(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS transfers (
        class_id TEXT NOT NULL REFERENCES sessions(class_id), transfer_no TEXT NOT NULL,
        body TEXT NOT NULL, status TEXT NOT NULL CHECK (status IN ('pending', 'moved', 'withdrawn', 'rejected')),
        PRIMARY KEY (class_id, transfer_no)
    )''')
    conn.execute('''CREATE TABLE IF NOT EXISTS withdrawals (
        class_id TEXT NOT NULL, withdraw_no TEXT NOT NULL, transfer_no TEXT NOT NULL,
        PRIMARY KEY (class_id, withdraw_no),
        FOREIGN KEY (class_id, transfer_no) REFERENCES transfers(class_id, transfer_no)
    )''')


def read_settlement(conn, class_id, transfer_no):
    row = conn.execute('SELECT body, status FROM transfers WHERE class_id = ? AND transfer_no = ?',
                       (class_id, transfer_no)).fetchone()
    return None if row is None else TransferSettlement(json.loads(row['body']), row['status'])


def read_withdrawal_target(conn, class_id, withdraw_no):
    row = conn.execute('SELECT transfer_no FROM withdrawals WHERE class_id = ? AND withdraw_no = ?',
                       (class_id, withdraw_no)).fetchone()
    return None if row is None else row['transfer_no']


def list_class_transfers(conn, class_id):
    rows = conn.execute('SELECT body, status FROM transfers WHERE class_id = ? ORDER BY transfer_no', (class_id,))
    return [TransferSettlement(json.loads(row['body']), row['status']) for row in rows]


def register_move(conn, class_id, transfer_no, source, target, amount):
    issue = found(body_at(conn, 'SELECT body FROM issues WHERE class_id = ?', (class_id,)), 'issue_not_found')
    if {source, target} != issue['allocation'].keys():
        raise Problem(409, 'transfer_station_mismatch')
    transfer = {'class_id': class_id, 'issue_no': issue['issue_no'], 'transfer_no': transfer_no,
                'source': source, 'target': target, 'units': amount}
    previous = read_settlement(conn, class_id, transfer_no)
    if previous is not None:
        if previous.transfer != transfer:
            raise Problem(409, 'transfer_conflict')
        return previous
    if read_withdrawal_target(conn, class_id, transfer_no) is not None:
        raise Problem(409, 'operation_no_conflict')
    if conn.execute('SELECT 1 FROM closures WHERE issue_no = ? AND body IS NOT NULL',
                    (issue['issue_no'],)).fetchone():
        raise Problem(409, 'class_sealed')
    conn.execute('INSERT INTO transfers VALUES (?, ?, ?, ?)', (class_id, transfer_no, dump(transfer), 'pending'))
    return TransferSettlement(transfer, 'pending')


def register_withdrawal(conn, class_id, transfer_no, withdraw_no):
    previous = read_withdrawal_target(conn, class_id, withdraw_no)
    if previous is not None:
        if previous != transfer_no:
            raise Problem(409, 'withdrawal_conflict')
        return
    if read_settlement(conn, class_id, withdraw_no) is not None:
        raise Problem(409, 'operation_no_conflict')
    found(read_settlement(conn, class_id, transfer_no), 'transfer_not_found')
    conn.execute('INSERT INTO withdrawals VALUES (?, ?, ?)', (class_id, withdraw_no, transfer_no))


def _reported_effect(station_call, station_id, action, transfer):
    answer = station_call(station_id, '/handoff/' + action, {'transfer': transfer})
    if answer is None:
        return None
    if dump(answer.get('transfer')) != dump(transfer):
        raise Problem(502, 'handoff_identity_mismatch')
    return answer['effect']


def _observe(station_call, transfer):
    target = _reported_effect(station_call, transfer['target'], 'effect', transfer)
    if target == 'credited':
        return 'moved'
    source = _reported_effect(station_call, transfer['source'], 'effect', transfer)
    if source == 'rejected':
        return 'rejected'
    if target == 'closed' and source == 'returned':
        return 'withdrawn'
    return 'pending'


def _deliver(station_call, transfer):
    held = _reported_effect(station_call, transfer['source'], 'hold', transfer)
    if held == 'rejected':
        return 'rejected'
    if held == 'held':
        effect = _reported_effect(station_call, transfer['target'], 'credit', transfer)
        if effect == 'credited':
            return 'moved'
    return 'pending'


def _withdraw(station_call, transfer):
    effect = _reported_effect(station_call, transfer['target'], 'close', transfer)
    if effect == 'credited':
        return 'moved'
    if effect == 'closed':
        source = _reported_effect(station_call, transfer['source'], 'return', transfer)
        if source == 'returned':
            return 'withdrawn'
        if source == 'rejected':
            return 'rejected'
    return 'pending'


def advance_transfer(path, station_call, class_id, transfer_no, *, observe=False):
    key = (class_id, transfer_no)
    with database(path) as conn:
        current = found(read_settlement(conn, *key), 'transfer_not_found')
        if current.status != 'pending':
            return current
        withdrawal = conn.execute('SELECT 1 FROM withdrawals WHERE class_id = ? AND transfer_no = ?', key).fetchone()
    # Peer operations commit before replying. The console keeps no write transaction during delivery.
    if observe:
        result = _observe(station_call, current.transfer)
    elif withdrawal is not None:
        result = _withdraw(station_call, current.transfer)
    else:
        result = _deliver(station_call, current.transfer)
    with database(path, write=True) as conn:
        if result != 'pending':
            conn.execute('UPDATE transfers SET status = ? WHERE class_id = ? AND transfer_no = ? AND status = ?',
                         (result, *key, 'pending'))
        return read_settlement(conn, *key)

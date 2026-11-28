import json
from dataclasses import asdict, dataclass

from protocol import Problem, body_at, dump, identity, units


RECEIPT_FIELDS = {'class_id', 'issue_no', 'station_id', 'request_no', 'segment_id', 'seq', 'origin'}


@dataclass(frozen=True)
class ListenReceipt:
    class_id: str
    issue_no: str
    station_id: str
    request_no: str
    segment_id: str
    seq: int
    origin: dict

    @classmethod
    def from_payload(cls, payload):
        return parse_receipt(payload)[0]


def parse_receipt(payload):
    """Parse an ordinary or pass listen receipt; return (receipt, pass_no)."""
    if (not isinstance(payload, dict) or not isinstance(payload.get('origin'), dict)
            or set(payload) not in (RECEIPT_FIELDS, RECEIPT_FIELDS | {'pass_no'})):
        raise Problem(400, 'invalid_listen_receipt')
    pass_no = payload.get('pass_no')
    if pass_no is not None:
        identity(pass_no)
    item = ListenReceipt(**{key: payload[key] for key in RECEIPT_FIELDS})
    for value in (item.class_id, item.issue_no, item.station_id, item.request_no, item.segment_id):
        identity(value)
    units(item.seq, minimum=1)
    return item, pass_no


def receipt(conn, class_id, station_id, request_no):
    return body_at(conn, 'SELECT body FROM listens WHERE class_id = ? AND station_id = ? AND request_no = ?',
                   (identity(class_id), identity(station_id), identity(request_no)))


def append_receipt(conn, issue, station_id, request_no, origin, pass_no=None):
    seq = conn.execute('SELECT COALESCE(MAX(seq), 0) + 1 FROM listens WHERE class_id = ? AND station_id = ?',
                       (issue['class_id'], station_id)).fetchone()[0]
    item = ListenReceipt(issue['class_id'], issue['issue_no'], station_id, request_no,
                         origin['segment_id'], seq, origin)
    body = asdict(item)
    if pass_no is not None:
        body['pass_no'] = pass_no
    conn.execute('INSERT INTO listens VALUES (?, ?, ?, ?, ?)',
                 (item.class_id, item.station_id, item.request_no, item.seq, dump(body)))
    return body


def list_receipts_in_order(conn, class_id, station_id):
    rows = conn.execute('SELECT body FROM listens WHERE class_id = ? AND station_id = ? ORDER BY seq',
                        (identity(class_id), identity(station_id)))
    return [json.loads(row['body']) for row in rows]

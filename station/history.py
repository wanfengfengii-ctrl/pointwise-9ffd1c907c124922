import json
from dataclasses import asdict, dataclass

from protocol import Problem, body_at, dump, identity, units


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
        fields = {'class_id', 'issue_no', 'station_id', 'request_no', 'segment_id', 'seq', 'origin'}
        if not isinstance(payload, dict) or payload.keys() != fields or not isinstance(payload['origin'], dict):
            raise Problem(400, 'invalid_listen_receipt')
        result = cls(**payload)
        for value in (result.class_id, result.issue_no, result.station_id, result.request_no, result.segment_id):
            identity(value)
        units(result.seq, minimum=1)
        return result


def receipt(conn, class_id, station_id, request_no):
    return body_at(conn, 'SELECT body FROM listens WHERE class_id = ? AND station_id = ? AND request_no = ?',
                   (identity(class_id), identity(station_id), identity(request_no)))


def append_receipt(conn, issue, station_id, request_no, origin):
    seq = conn.execute('SELECT COALESCE(MAX(seq), 0) + 1 FROM listens WHERE class_id = ? AND station_id = ?',
                       (issue['class_id'], station_id)).fetchone()[0]
    item = ListenReceipt(issue['class_id'], issue['issue_no'], station_id, request_no,
                         origin['segment_id'], seq, origin)
    body = asdict(item)
    conn.execute('INSERT INTO listens VALUES (?, ?, ?, ?, ?)',
                 (item.class_id, item.station_id, item.request_no, item.seq, dump(body)))
    return body


def list_receipts_in_order(conn, class_id, station_id):
    rows = conn.execute('SELECT body FROM listens WHERE class_id = ? AND station_id = ? ORDER BY seq',
                        (identity(class_id), identity(station_id)))
    return [json.loads(row['body']) for row in rows]

from dataclasses import asdict, dataclass

from protocol import Problem, body_at, dump, found, identity
from station.history import list_receipts_in_order
from station.load import get_loaded_issue


@dataclass(frozen=True)
class StationEndRecord:
    class_id: str
    issue_no: str
    station_id: str
    used: int
    index: list[dict]


def get_end_record(conn, class_id):
    return body_at(conn, 'SELECT body FROM ends WHERE class_id = ?', (identity(class_id),))


def end_station(conn, class_id, station_id, issue_no):
    identity(issue_no)
    issue = found(get_loaded_issue(conn, class_id), 'class_not_loaded')
    if issue['issue_no'] != issue_no or station_id not in issue['allocation']:
        raise Problem(409, 'end_issue_mismatch')
    previous = get_end_record(conn, class_id)
    if previous is not None:
        return previous
    receipts = list_receipts_in_order(conn, class_id, station_id)
    index = [{'request_no': entry['request_no'], 'seq': entry['seq']} for entry in receipts]
    body = asdict(StationEndRecord(class_id, issue_no, station_id, len(index), index))
    conn.execute('INSERT INTO ends VALUES (?, ?)', (class_id, dump(body)))
    return body

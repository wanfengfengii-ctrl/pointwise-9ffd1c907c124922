from issue.lookup import read_issued_segment
from protocol import Problem, found, identity
from station.balance import spend_one
from station.end import get_end_record
from station.history import append_receipt, receipt
from station.load import get_loaded_issue


def listen(conn, class_id, station_id, segment_id, request_no):
    identity(segment_id)
    previous = receipt(conn, class_id, station_id, request_no)
    if previous is not None:
        # A pass receipt is never replayable through the ordinary endpoint.
        if previous['segment_id'] != segment_id or 'pass_no' in previous:
            raise Problem(409, 'listen_conflict')
        return previous
    issue = found(get_loaded_issue(conn, class_id), 'class_not_loaded')
    if get_end_record(conn, class_id) is not None:
        raise Problem(409, 'station_ended')
    origin = found(read_issued_segment(issue, segment_id), 'segment_not_issued')
    spend_one(conn, class_id)
    return append_receipt(conn, issue, station_id, request_no, origin)

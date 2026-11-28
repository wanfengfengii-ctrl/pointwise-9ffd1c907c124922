from protocol import body_at, identity


def find_issue(conn, issue_no):
    return body_at(conn, 'SELECT body FROM issues WHERE issue_no = ?', (identity(issue_no),))


def read_issued_segment(issue, segment_id):
    identity(segment_id)
    return next((part for part in issue['segments'] if part['segment_id'] == segment_id), None)

from dataclasses import asdict

from issue.allocation import validate_allocation
from issue.lookup import find_issue
from issue.receipt import make_issue_receipt, matches_issue_request
from lesson.edition import get_edition
from protocol import Problem, dump, found, identity


def initialize_issue_store(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS issues (
        issue_no TEXT PRIMARY KEY, class_id TEXT NOT NULL UNIQUE REFERENCES sessions(class_id),
        body TEXT NOT NULL
    )''')


def publish_issue(conn, edition_no, issue_no, total, allocation):
    identity(edition_no)
    allocation = validate_allocation(total, allocation)
    previous = find_issue(conn, issue_no)
    if previous is not None:
        if not matches_issue_request(previous['receipt'], edition_no, total, allocation):
            raise Problem(409, 'issue_conflict')
        return previous
    edition = found(get_edition(conn, edition_no), 'edition_not_found')
    class_id = edition['class_id']
    if conn.execute('SELECT 1 FROM issues WHERE class_id = ?', (class_id,)).fetchone():
        raise Problem(409, 'class_already_issued')
    receipt = asdict(make_issue_receipt(issue_no, class_id, edition_no, total, allocation))
    body = {**receipt, 'revision': edition['revision'], 'segments': edition['segments'], 'receipt': receipt}
    conn.execute('INSERT INTO issues VALUES (?, ?, ?)', (issue_no, class_id, dump(body)))
    return body

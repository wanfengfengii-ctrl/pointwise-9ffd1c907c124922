from dataclasses import asdict

from close.lookup import CloseDocument, close_lookup
from close.reconcile import reconcile_class
from issue.lookup import find_issue
from protocol import Problem, database, dump, found, identity


def initialize_close_store(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS closures (
        close_no TEXT PRIMARY KEY, issue_no TEXT NOT NULL UNIQUE REFERENCES issues(issue_no),
        class_id TEXT NOT NULL REFERENCES sessions(class_id), body TEXT
    )''')


def seal(path, read_ends, class_id, issue_no, close_no):
    for value in (class_id, issue_no, close_no):
        identity(value)
    with database(path, write=True) as conn:
        issue = found(find_issue(conn, issue_no), 'issue_not_found')
        if issue['class_id'] != class_id:
            raise Problem(409, 'close_issue_mismatch')
        row = conn.execute('SELECT issue_no, class_id FROM closures WHERE close_no = ?', (close_no,)).fetchone()
        if row is None:
            if conn.execute('SELECT 1 FROM closures WHERE issue_no = ?', (issue_no,)).fetchone():
                raise Problem(409, 'issue_already_has_close_no')
            conn.execute('INSERT INTO closures VALUES (?, ?, ?, NULL)', (close_no, issue_no, class_id))
        elif (row['issue_no'], row['class_id']) != (issue_no, class_id):
            raise Problem(409, 'close_conflict')
        previous = close_lookup(conn, close_no)
        if previous is not None:
            return previous

    ends = read_ends(issue)
    with database(path, write=True) as conn:
        previous = close_lookup(conn, close_no)
        if previous is not None:
            return previous
        current_issue = found(find_issue(conn, issue_no), 'issue_not_found')
        report = reconcile_class(conn, current_issue, ends)
        if report['status'] == 'pending':
            return {**report, 'close_no': close_no}
        document = asdict(CloseDocument(close_no, class_id, issue_no, current_issue['edition_no'],
                                        report['totals'], report['transfers']))
        if report.get('pass') is not None:
            document['pass'] = report['pass']
        document['receipt'] = {'close_no': close_no, 'issue_no': issue_no, 'class_id': class_id}
        conn.execute('UPDATE closures SET body = ? WHERE close_no = ?', (dump(document), close_no))
        return document

from protocol import Problem, body_at, dump, found, identity
from lesson.sessions import get_session


def read_revision(conn, class_id, revision):
    return body_at(conn, 'SELECT body FROM revisions WHERE class_id = ? AND revision = ?',
                   (identity(class_id), identity(revision)))


def save_revision(conn, class_id, revision, segments):
    found(get_session(conn, class_id), 'session_not_found')
    identity(revision)
    if not isinstance(segments, list):
        raise Problem(400, 'expected_segments')
    body = {'class_id': class_id, 'revision': revision, 'segments': segments}
    previous = read_revision(conn, class_id, revision)
    if previous is not None:
        if dump(previous) == dump(body):
            return previous
        if conn.execute('SELECT 1 FROM editions WHERE class_id = ? AND revision = ?',
                        (class_id, revision)).fetchone():
            raise Problem(409, 'revision_frozen')
    conn.execute('''INSERT INTO revisions VALUES (?, ?, ?)
        ON CONFLICT(class_id, revision) DO UPDATE SET body = excluded.body''',
                 (class_id, revision, dump(body)))
    return body

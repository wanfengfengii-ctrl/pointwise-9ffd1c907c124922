from dataclasses import asdict

from lesson.revisions import read_revision
from lesson.segments import order_segments, validate_segments
from protocol import Problem, body_at, dump, found, identity


def get_edition(conn, edition_no):
    return body_at(conn, 'SELECT body FROM editions WHERE edition_no = ?', (identity(edition_no),))


def freeze_edition(conn, class_id, revision, edition_no):
    identity(class_id)
    identity(revision)
    previous = get_edition(conn, edition_no)
    if previous is not None:
        if (previous['class_id'], previous['revision']) != (class_id, revision):
            raise Problem(409, 'edition_conflict')
        return previous
    draft = found(read_revision(conn, class_id, revision), 'revision_not_found')
    ordered = order_segments(validate_segments(draft['segments']))
    body = {
        'class_id': class_id, 'revision': revision, 'edition_no': edition_no,
        'segments': [asdict(segment) for segment in ordered],
    }
    conn.execute('INSERT INTO editions VALUES (?, ?, ?, ?)', (edition_no, class_id, revision, dump(body)))
    return body

from protocol import Problem, identity


def initialize_lesson_store(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS sessions (
        class_id TEXT PRIMARY KEY, title TEXT NOT NULL
    )''')
    conn.execute('''CREATE TABLE IF NOT EXISTS revisions (
        class_id TEXT NOT NULL REFERENCES sessions(class_id), revision TEXT NOT NULL,
        body TEXT NOT NULL, PRIMARY KEY (class_id, revision)
    )''')
    conn.execute('''CREATE TABLE IF NOT EXISTS editions (
        edition_no TEXT PRIMARY KEY, class_id TEXT NOT NULL, revision TEXT NOT NULL,
        body TEXT NOT NULL, FOREIGN KEY (class_id, revision) REFERENCES revisions(class_id, revision)
    )''')


def get_session(conn, class_id):
    row = conn.execute(
        'SELECT class_id, title FROM sessions WHERE class_id = ?', (identity(class_id),)
    ).fetchone()
    return None if row is None else dict(row)


def create_session(conn, class_id, title):
    session = {'class_id': identity(class_id), 'title': identity(title)}
    existing = get_session(conn, class_id)
    if existing is not None:
        if session != existing:
            raise Problem(409, 'session_conflict')
        return existing
    conn.execute('INSERT INTO sessions VALUES (?, ?)', (class_id, title))
    return session

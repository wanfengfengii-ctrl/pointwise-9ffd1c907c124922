from protocol import Problem, identity, units


def open_balance(conn, class_id, initial):
    # Decimal text preserves integer amounts beyond SQLite's signed integer range.
    conn.execute('INSERT INTO balances VALUES (?, ?)', (identity(class_id), str(units(initial))))


def available_units(conn, class_id):
    row = conn.execute('SELECT available FROM balances WHERE class_id = ?', (identity(class_id),)).fetchone()
    if row is None:
        raise Problem(404, 'class_not_loaded')
    return int(row['available'])


def change_available_units(conn, class_id, delta):
    if type(delta) is not int:
        raise Problem(400, 'invalid_units')
    balance = available_units(conn, class_id) + delta
    if balance < 0:
        raise Problem(409, 'insufficient_units')
    conn.execute('UPDATE balances SET available = ? WHERE class_id = ?', (str(balance), class_id))
    return balance


def spend_one(conn, class_id):
    return change_available_units(conn, class_id, -1)

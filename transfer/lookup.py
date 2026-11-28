from protocol import database, found, identity
from transfer.settlement import advance_transfer, list_class_transfers, read_settlement, read_withdrawal_target


def move_lookup(path, station_call, class_id, operation_no):
    identity(class_id)
    identity(operation_no)
    with database(path) as conn:
        target = read_withdrawal_target(conn, class_id, operation_no)
        if target is None:
            found(read_settlement(conn, class_id, operation_no), 'operation_not_found')
    current = advance_transfer(path, station_call, class_id, target or operation_no, observe=True)
    if target is None:
        return current.move_view()
    return current.withdrawal_view(operation_no)


def read_class_settlements(conn, class_id):
    return [entry.move_view() for entry in list_class_transfers(conn, identity(class_id))]

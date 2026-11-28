from protocol import database, identity
from transfer.settlement import advance_transfer, register_withdrawal


def withdraw(path, station_call, class_id, transfer_no, withdraw_no):
    for value in (class_id, transfer_no, withdraw_no):
        identity(value)
    with database(path, write=True) as conn:
        register_withdrawal(conn, class_id, transfer_no, withdraw_no)
    result = advance_transfer(path, station_call, class_id, transfer_no)
    return result.withdrawal_view(withdraw_no)

from protocol import Problem, database, identity, units as validate_units
from transfer.settlement import advance_transfer, register_move


def move(path, station_call, class_id, transfer_no, source, target, units):
    for name in (class_id, transfer_no, source, target):
        identity(name)
    if source == target:
        raise Problem(400, 'same_transfer_station')
    validate_units(units, minimum=1)
    with database(path, write=True) as conn:
        register_move(conn, class_id, transfer_no, source, target, units)
    return advance_transfer(path, station_call, class_id, transfer_no).move_view()

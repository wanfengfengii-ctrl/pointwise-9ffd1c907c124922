from protocol import Problem, database, found, identity, json_server, route, stored
from station.adjustments import (
    apply_transfer_credit, close_transfer_credit, hold_transfer_units, read_transfer_effect, return_transfer_units,
)
from station.balance import available_units
from station.end import end_station, get_end_record
from station.history import list_receipts_in_order, receipt
from station.listen import listen
from station.load import get_loaded_issue, initialize_station_store, load
from station.passes import (
    hold_pass, initialize_pass_store, listen_pass, pass_state, release_pass,
)


def serve_terminal(path, station_id, port=0):
    with database(path, write=True) as conn:
        initialize_station_store(conn, station_id)
        initialize_pass_store(conn)

    def bound(operation, *fields, write=False):
        def invoke(conn, requested_station, *args):
            if identity(requested_station) != station_id:
                raise Problem(409, 'wrong_station')
            return operation(conn, *args)
        return route(stored(path, invoke, write=write), 'station_id', *fields)

    def handoff(operation, *, write=True):
        return route(stored(path, lambda conn, transfer: operation(conn, station_id, transfer), write=write),
                     'transfer')

    def pass_route(operation, *fields):
        return bound(lambda conn, *args: operation(conn, station_id, *args), *fields, write=True)

    routes = {
        '/load': bound(lambda conn, issue: load(conn, station_id, issue), 'issue', write=True),
        '/loaded': bound(lambda conn, cls: found(get_loaded_issue(conn, cls), 'class_not_loaded'), 'class_id'),
        '/balance': bound(lambda conn, cls: {'available': available_units(conn, cls)}, 'class_id'),
        '/listen': bound(lambda conn, cls, seg, no: listen(conn, cls, station_id, seg, no),
                         'class_id', 'segment_id', 'request_no', write=True),
        '/pass/listen': pass_route(listen_pass, 'ticket', 'request_no'),
        '/pass/hold': pass_route(hold_pass, 'ticket'),
        '/pass/release': pass_route(release_pass, 'ticket'),
        '/pass/state': bound(lambda conn, cls, no: pass_state(conn, station_id, cls, no),
                             'class_id', 'pass_no'),
        '/receipt': bound(lambda conn, cls, no: found(receipt(conn, cls, station_id, no), 'receipt_not_found'),
                          'class_id', 'request_no'),
        '/receipts': bound(lambda conn, cls: {'receipts': list_receipts_in_order(conn, cls, station_id)}, 'class_id'),
        '/end': bound(lambda conn, cls, no: end_station(conn, cls, station_id, no), 'class_id', 'issue_no', write=True),
        '/end/get': bound(lambda conn, cls: found(get_end_record(conn, cls), 'end_not_found'), 'class_id'),
        '/handoff/hold': handoff(hold_transfer_units),
        '/handoff/credit': handoff(apply_transfer_credit),
        '/handoff/close': handoff(close_transfer_credit),
        '/handoff/return': handoff(return_transfer_units),
        '/handoff/effect': handoff(read_transfer_effect, write=False),
    }
    return json_server(routes, port)

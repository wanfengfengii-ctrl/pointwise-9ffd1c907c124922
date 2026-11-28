from pathlib import Path
from urllib.parse import urlsplit

from close.intake import initialize_intake_store, intake
from close.lookup import close_lookup
from close.seal import initialize_close_store, seal
from issue.lookup import find_issue
from issue.passbook import (
    initialize_pass_store, open_pass, pass_status, refund_pass,
)
from issue.publish import initialize_issue_store, publish_issue
from lesson.edition import freeze_edition, get_edition
from lesson.revisions import read_revision, save_revision
from lesson.sessions import create_session, get_session, initialize_lesson_store
from protocol import Problem, Unavailable, database, decode, found, identity, json_server, request_json, route, stored
from transfer.lookup import move_lookup
from transfer.request import move
from transfer.settlement import initialize_transfer_store
from transfer.withdraw import withdraw


SAMPLE = Path(__file__).resolve().parents[1] / 'samples' / 'classroom.json'


def initialize_console(path, *, sample=False):
    with database(path, write=True) as conn:
        initialize_lesson_store(conn)
        initialize_issue_store(conn)
        initialize_pass_store(conn)
        initialize_transfer_store(conn)
        initialize_intake_store(conn)
        initialize_close_store(conn)
        if sample:
            data = decode(SAMPLE.read_bytes())
            class_id = data['session']['class_id']
            revision = data['revision']
            if get_session(conn, class_id) is None:
                create_session(conn, **data['session'])
            if read_revision(conn, class_id, revision['revision']) is None:
                save_revision(conn, class_id, **revision)


def call_station(stations, station_id, endpoint, payload):
    address = stations.get(station_id)
    if address is None:
        return None
    try:
        status, answer = request_json(address, endpoint, payload)
    except Unavailable:
        return None
    if status == 404:
        return None
    if status != 200:
        raise Problem(status, answer['error'])
    return answer


def serve_console(path, stations, port=0, *, sample=False):
    stations = dict(stations)
    for station_id, address in stations.items():
        identity(station_id)
        parsed = urlsplit(address)
        if (parsed.scheme != 'http' or parsed.hostname != '127.0.0.1' or not parsed.port
                or parsed.path or parsed.query or parsed.fragment or parsed.username is not None):
            raise ValueError('station addresses must be http://127.0.0.1:PORT')
    initialize_console(path, sample=sample)

    def station_call(station_id, endpoint, payload):
        return call_station(stations, station_id, endpoint, payload)

    def read(getter, code):
        def lookup(conn, *args):
            return found(getter(conn, *args), code)
        return stored(path, lookup)

    issued = read(find_issue, 'issue_not_found')

    def load_station(issue_no, station_id):
        issue = issued(issue_no)
        identity(station_id)
        if station_id not in issue['allocation']:
            raise Problem(409, 'station_not_allocated')
        loaded = station_call(station_id, '/load', {'station_id': station_id, 'issue': issue})
        if loaded is None:
            raise Problem(503, 'station_unavailable')
        return loaded

    def end_records(issue):
        return {
            station: station_call(station, '/end/get', {'station_id': station, 'class_id': issue['class_id']})
            for station in issue['allocation']
        }

    routes = {
        '/session': route(stored(path, create_session, write=True), 'class_id', 'title'),
        '/session/get': route(read(get_session, 'session_not_found'), 'class_id'),
        '/revision': route(stored(path, save_revision, write=True), 'class_id', 'revision', 'segments'),
        '/revision/get': route(read(read_revision, 'revision_not_found'), 'class_id', 'revision'),
        '/edition': route(stored(path, freeze_edition, write=True), 'class_id', 'revision', 'edition_no'),
        '/edition/get': route(read(get_edition, 'edition_not_found'), 'edition_no'),
        '/publish': route(stored(path, publish_issue, write=True), 'edition_no', 'issue_no', 'total', 'allocation'),
        '/issue': route(issued, 'issue_no'),
        '/load': route(load_station, 'issue_no', 'station_id'),
        '/move': route(lambda *args: move(path, station_call, *args),
                       'class_id', 'transfer_no', 'source', 'target', 'units'),
        '/withdraw': route(lambda *args: withdraw(path, station_call, *args),
                           'class_id', 'transfer_no', 'withdraw_no'),
        '/move/lookup': route(lambda *args: move_lookup(path, station_call, *args), 'class_id', 'operation_no'),
        '/intake': route(stored(path, intake, write=True), 'issue_no', 'receipt'),
        '/seal': route(lambda *args: seal(path, end_records, *args), 'class_id', 'issue_no', 'close_no'),
        '/close': route(read(close_lookup, 'close_not_found'), 'close_no'),
        '/pass/open': route(lambda *args: open_pass(path, station_call, *args),
                            'issue_no', 'pass_no', 'sponsor', 'segments'),
        '/pass/refund': route(lambda *args: refund_pass(path, station_call, *args), 'pass_no', 'refund_no'),
        '/pass/status': route(stored(path, pass_status, write=False), 'pass_no'),
    }
    return json_server(routes, port)

import http.client
import json
import sqlite3
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen


class Problem(Exception):
    def __init__(self, status, code):
        super().__init__(code)
        self.status = status
        self.code = code


class Unavailable(Exception):
    pass


def identity(value):
    if not isinstance(value, str) or not value.strip():
        raise Problem(400, 'invalid_identity')
    return value


def units(value, minimum=0):
    if type(value) is not int or value < minimum:
        raise Problem(400, 'invalid_units')
    return value


def found(value, code):
    if value is None:
        raise Problem(404, code)
    return value


def dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def decode(data):
    def invalid_constant(value):
        raise ValueError(value)

    return json.loads(data, parse_constant=invalid_constant)


def body_at(conn, sql, args):
    row = conn.execute(sql, args).fetchone()
    return None if row is None else json.loads(row['body'])


@contextmanager
def database(path, *, write=False):
    with closing(sqlite3.connect(path, timeout=5, isolation_level=None)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys = ON')
        with conn:
            conn.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            yield conn


def stored(path, operation, *, write=False):
    def invoke(*args):
        with database(path, write=write) as conn:
            return operation(conn, *args)

    return invoke


def route(operation, *fields):
    def invoke(data):
        if data.keys() != set(fields):
            raise Problem(400, 'invalid_fields')
        return operation(*(data[field] for field in fields))

    return invoke


class JsonHandler(BaseHTTPRequestHandler):
    def read_json(self):
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if length <= 0:
                raise ValueError(length)
            obj = decode(self.rfile.read(length))
        except (ValueError, UnicodeError):
            raise Problem(400, 'invalid_json') from None
        if not isinstance(obj, dict):
            raise Problem(400, 'expected_object')
        return obj

    def send_json(self, status, answer):
        payload = dump(answer).encode('utf-8')
        try:
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def log_message(self, format, *args):
        return


def json_server(routes, port):
    class Handler(JsonHandler):
        def do_POST(self):
            try:
                operation = found(routes.get(self.path), 'unknown_route')
                result = operation(self.read_json())
            except Problem as error:
                self.send_json(error.status, {'error': error.code})
            else:
                self.send_json(200, result)

    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


def request_json(base, path, data):
    request = Request(
        base + path,
        data=dump(data).encode('utf-8'),
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    try:
        try:
            response = urlopen(request, timeout=3)
        except HTTPError as error:
            response = error
        with response:
            return response.code, decode(response.read())
    except (OSError, http.client.HTTPException) as error:
        raise Unavailable(path) from error


@contextmanager
def running(server):
    thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02})
    thread.start()
    try:
        yield f'http://127.0.0.1:{server.server_port}'
    finally:
        server.shutdown()
        thread.join()
        server.server_close()

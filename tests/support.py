from contextlib import ExitStack
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from issue.console import SAMPLE, serve_console
from protocol import JsonHandler, decode, request_json, running
from station.terminal import serve_terminal


class StationLink:
    """A loopback relay used to control delivery and replies independently."""

    def __init__(self, terminal):
        self.terminal = terminal
        self.block = set()
        self.hold = set()
        self.drop_reply = set()
        self.queued = []
        self.submitted = []
        self.lock = Lock()

    def server(self):
        link = self

        class Relay(JsonHandler):
            def do_POST(self):
                path, payload = self.path, self.read_json()
                with link.lock:
                    if path in link.hold:
                        link.queued.append((path, payload))
                        self.close_connection = True
                        return
                    if path in link.block:
                        self.close_connection = True
                        return
                    drop = path in link.drop_reply
                status, response = request_json(link.terminal, path, payload)
                if drop:
                    with link.lock:
                        link.submitted.append((path, status, response))
                    self.close_connection = True
                else:
                    self.send_json(status, response)

        return ThreadingHTTPServer(('127.0.0.1', 0), Relay)

    def deliver(self):
        with self.lock:
            path, payload = self.queued.pop(0)
        return request_json(self.terminal, path, payload)


class Rig:
    def __init__(self, case, *, sample=False):
        self.case = case
        self.sample = sample
        self.data = decode(SAMPLE.read_bytes())
        self.owner = ExitStack()
        case.addCleanup(self.owner.close)
        self.directory = Path(self.owner.enter_context(TemporaryDirectory()))
        self.console_db = self.directory / 'console.sqlite'
        self.terminal_paths = {key: self.directory / f'{key}.sqlite' for key in ('A', 'B')}
        self.network = self.owner.enter_context(ExitStack())
        self.console_server = self.owner.enter_context(ExitStack())
        self.start()

    def start(self):
        self.terminals = {}
        self.links = {}
        addresses = {}
        for key, db in self.terminal_paths.items():
            self.terminals[key] = self.network.enter_context(running(serve_terminal(db, key)))
            self.links[key] = StationLink(self.terminals[key])
            addresses[key] = self.network.enter_context(running(self.links[key].server()))
        self.console = self.console_server.enter_context(
            running(serve_console(self.console_db, addresses, sample=self.sample))
        )

    def disconnect_console(self):
        self.console_server.close()
        self.console = None

    def reopen(self):
        self.disconnect_console()
        self.network.close()
        self.start()

    def ctl(self, path, expected=200, **payload):
        status, answer = request_json(self.console, path, payload)
        self.case.assertEqual(status, expected, (path, answer))
        return answer

    def terminal(self, station_id, path, expected=200, **payload):
        status, answer = request_json(self.terminals[station_id], path, {'station_id': station_id, **payload})
        self.case.assertEqual(status, expected, (station_id, path, answer))
        return answer

    def draft(self):
        return self.ctl('/session', **self.data['session'])

    def prepare(self, *, allocation=None, load=True):
        self.draft()
        self.ctl('/revision', class_id='C1', **self.data['revision'])
        edition = self.ctl('/edition', class_id='C1', revision='R1', edition_no='E1')
        args = dict(self.data['issue'])
        if allocation is not None:
            args['allocation'] = allocation
        issue = self.ctl('/publish', edition_no='E1', **args)
        if load:
            for station_id in ('A', 'B'):
                self.ctl('/load', issue_no='I1', station_id=station_id)
        return edition, issue

    def move(self, **changes):
        return self.ctl('/move', **{**self.data['move'], **changes})

    def withdraw(self, **changes):
        return self.ctl('/withdraw', **{'class_id': 'C1', 'transfer_no': 'T1', 'withdraw_no': 'W1', **changes})

    def lookup(self, operation_no):
        return self.ctl('/move/lookup', class_id='C1', operation_no=operation_no)

    def listen(self, station, no, segment_id='P1', expected=200):
        return self.terminal(station, '/listen', expected, class_id='C1', segment_id=segment_id, request_no=no)

    def balances(self):
        return {key: self.terminal(key, '/balance', class_id='C1')['available'] for key in ('A', 'B')}

    def exhaust(self, station, prefix):
        issued = []
        for n in range(1, 8):
            status, answer = request_json(self.terminals[station], '/listen',
                                          {'station_id': station, 'class_id': 'C1', 'segment_id': 'P1',
                                           'request_no': f'{prefix}{n}'})
            if status == 409:
                self.case.assertEqual(answer['error'], 'insufficient_units')
                return issued
            self.case.assertEqual(status, 200, answer)
            issued.append(answer)
        self.case.fail('LISTEN_UNIT_DIVERGENCE: terminal accepted seven new receipts')

    def end(self):
        return {key: self.terminal(key, '/end', class_id='C1', issue_no='I1') for key in ('A', 'B')}

    def collect(self, *receipts):
        return [self.ctl('/intake', issue_no='I1', receipt=receipt) for receipt in receipts]

    def seal(self, **changes):
        return self.ctl('/seal', **{'class_id': 'C1', 'issue_no': 'I1', 'close_no': 'K1', **changes})

    def open_pass(self, expected=200, **changes):
        return self.ctl('/pass/open', expected,
                        **{'issue_no': 'I1', 'pass_no': 'L1', 'sponsor': 'A',
                           'segments': {'A': 'P1', 'B': 'P2'}, **changes})

    def pass_listen(self, station, no, ticket=None, expected=200):
        return self.terminal(station, '/pass/listen', expected, ticket=ticket or self.ticket(), request_no=no)

    def ticket(self):
        return self.open_pass()['ticket']

    def refund(self, expected=200, **changes):
        return self.ctl('/pass/refund', expected, **{'pass_no': 'L1', 'refund_no': 'R1', **changes})

    def pass_status(self, pass_no='L1'):
        return self.ctl('/pass/status', pass_no=pass_no)

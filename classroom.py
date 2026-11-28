import argparse
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from issue.console import SAMPLE, serve_console
from protocol import decode, dump, request_json, running
from station.terminal import serve_terminal


def _successful(base, path, **payload):
    status, answer = request_json(base, path, payload)
    if status != 200:
        raise RuntimeError(f'{path}: HTTP {status}: {answer}')
    return answer


def workday(directory, *, emit=False):
    data = decode(SAMPLE.read_bytes())
    class_id = data['session']['class_id']
    issue_no = data['issue']['issue_no']
    close_no = data['close_no']
    directory = Path(directory)
    console_db = directory / 'console.sqlite'
    terminal_paths = {key: directory / f'{key}.sqlite' for key in data['issue']['allocation']}

    def start(stack):
        terminals = {key: stack.enter_context(running(serve_terminal(path, key)))
                     for key, path in terminal_paths.items()}
        return terminals, stack.enter_context(running(serve_console(console_db, terminals)))

    with ExitStack() as stack:
        terminals, console = start(stack)
        _successful(console, '/session', **data['session'])
        _successful(console, '/revision', class_id=class_id, **data['revision'])
        edition = _successful(console, '/edition', class_id=class_id, revision=data['revision']['revision'],
                              edition_no=data['edition_no'])
        issued = _successful(console, '/publish', edition_no=edition['edition_no'], **data['issue'])
        for station_id in terminals:
            _successful(console, '/load', issue_no=issue_no, station_id=station_id)

        def listen(station_id, segment_id, request_no):
            return _successful(terminals[station_id], '/listen', station_id=station_id, class_id=class_id,
                               segment_id=segment_id, request_no=request_no)

        listen('A', 'P1', 'A1')
        moved = _successful(console, '/move', **data['move'])
        query = _successful(console, '/move/lookup', class_id=class_id, operation_no='T1')
        if moved != query or query['status'] != 'moved':
            raise AssertionError((moved, query))
        listen('A', 'P2', 'A2')
        listen('B', 'P1', 'B1')
        for station_id, address in terminals.items():
            _successful(address, '/end', station_id=station_id, class_id=class_id, issue_no=issue_no)
            batch = _successful(address, '/receipts', station_id=station_id, class_id=class_id)
            for receipt in batch['receipts']:
                _successful(console, '/intake', issue_no=issue_no, receipt=receipt)
        document = _successful(console, '/seal', class_id=class_id, issue_no=issue_no, close_no=close_no)

    with ExitStack() as stack:
        _, console = start(stack)
        reopened = _successful(console, '/close', close_no=close_no)
    totals = document['totals']
    expected = {'order': ['P1', 'P2'], 'materials': ['M1', 'M2'], 'transfer': 'moved'}
    actual = {'order': [item['segment_id'] for item in issued['segments']],
              'materials': [item['material'] for item in issued['segments']], 'transfer': moved['status']}
    downstream_expected = {
        'used': 3, 'remaining': 2, 'station_remaining': {'A': 1, 'B': 1},
        'receipts': {'A': [['A1', 1, 'M1'], ['A2', 2, 'M2']], 'B': [['B1', 1, 'M1']]}, 'reopened': True,
    }
    downstream_actual = {
        'used': totals['used'], 'remaining': totals['remaining'],
        'station_remaining': {key: value['remaining'] for key, value in totals['stations'].items()},
        'receipts': {key: [[item['request_no'], item['seq'], item['origin']['material']] for item in value['receipts']]
                     for key, value in totals['stations'].items()},
        'reopened': reopened == document,
    }
    if (actual, downstream_actual) != (expected, downstream_expected):
        raise AssertionError({'actual': actual, 'close': downstream_actual})
    if emit:
        record = {'case_id': 'N7.workday', 'input': data, 'expected': expected, 'actual': actual,
                  'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
                  'code_paths': ['lesson/edition.py', 'issue/publish.py', 'station/listen.py', 'transfer/settlement.py',
                                 'close/reconcile.py', 'close/totals.py', 'close/seal.py'],
                  'oracle': '按起拍将 [2,6) 排在 [6,9) 前。甲 5−2−2＝1，乙 0＋2−1＝1。'
                  '台内原号按实际提交顺序核对，断开重开后比较整张结课单。'}
        print('POINTWISE_SCENARIO ' + dump(record))
    return document


def pass_workday(directory, *, emit=False):
    """Exercise one sponsored pass: two stations listen once, then close."""
    data = decode(SAMPLE.read_bytes())
    class_id = data['session']['class_id']
    directory = Path(directory)
    console_db = directory / 'console.sqlite'
    terminal_paths = {key: directory / f'{key}.sqlite' for key in ('A', 'B')}

    def start(stack):
        terminals = {key: stack.enter_context(running(serve_terminal(path, key)))
                     for key, path in terminal_paths.items()}
        return terminals, stack.enter_context(running(serve_console(console_db, terminals)))

    with ExitStack() as stack:
        terminals, console = start(stack)
        _successful(console, '/session', **data['session'])
        _successful(console, '/revision', class_id=class_id, **data['revision'])
        _successful(console, '/edition', class_id=class_id, revision=data['revision']['revision'], edition_no='E1')
        _successful(console, '/publish', edition_no='E1', issue_no='I1', total=1, allocation={'A': 1, 'B': 0})
        for station_id in terminals:
            _successful(console, '/load', issue_no='I1', station_id=station_id)
        opened = _successful(console, '/pass/open', issue_no='I1', pass_no='L1', sponsor='A',
                             segments={'A': 'P1', 'B': 'P2'})
        ticket = opened['ticket']

        def pass_listen(station_id, request_no):
            return _successful(terminals[station_id], '/pass/listen', station_id=station_id,
                               ticket=ticket, request_no=request_no)

        # B may go first; each station redeems its own frozen segment once.
        receipt_b = pass_listen('B', 'B1')
        receipt_a = pass_listen('A', 'A1')
        for station_id, address in terminals.items():
            _successful(address, '/end', station_id=station_id, class_id=class_id, issue_no='I1')
            batch = _successful(address, '/receipts', station_id=station_id, class_id=class_id)
            for receipt in batch['receipts']:
                _successful(console, '/intake', issue_no='I1', receipt=receipt)
        document = _successful(console, '/seal', class_id=class_id, issue_no='I1', close_no='K1')

    with ExitStack() as stack:
        _, console = start(stack)
        reopened = _successful(console, '/close', close_no='K1')
    record = {
        'case_id': 'DUAL_PASS.used',
        'opened': opened,
        'receipts': {'B': receipt_b, 'A': receipt_a},
        'pass': document['pass'],
        'charged': document['totals']['charged'],
        'used': document['totals']['used'],
        'reopened': reopened == document,
    }
    if emit:
        print('POINTWISE_PASS ' + dump(record))
    return document


def refund_workday(directory, *, emit=False):
    """Open a pass on a fresh library, prove a lost reply then refuse refund."""
    from protocol import Unavailable
    from tests.support import StationLink

    data = decode(SAMPLE.read_bytes())
    class_id = data['session']['class_id']
    directory = Path(directory)
    console_db = directory / 'console.sqlite'
    terminal_paths = {key: directory / f'{key}.sqlite' for key in ('A', 'B')}

    def start(stack):
        terminals = {key: stack.enter_context(running(serve_terminal(path, key)))
                     for key, path in terminal_paths.items()}
        return terminals, stack.enter_context(running(serve_console(console_db, terminals)))

    with ExitStack() as stack:
        terminals, console = start(stack)
        _successful(console, '/session', **data['session'])
        _successful(console, '/revision', class_id=class_id, **data['revision'])
        _successful(console, '/edition', class_id=class_id, revision=data['revision']['revision'], edition_no='E1')
        _successful(console, '/publish', edition_no='E1', issue_no='I1', total=1, allocation={'A': 1, 'B': 0})
        for station_id in terminals:
            _successful(console, '/load', issue_no='I1', station_id=station_id)
        opened = _successful(console, '/pass/open', issue_no='I1', pass_no='L1', sponsor='A',
                             segments={'A': 'P1', 'B': 'P2'})
        ticket = opened['ticket']
        relay = StationLink(terminals['B'])
        relay.drop_reply.add('/pass/listen')
        with running(relay.server()) as address:
            try:
                request_json(address, '/pass/listen',
                             {'station_id': 'B', 'ticket': ticket, 'request_no': 'B1'})
            except Unavailable:
                pass
        lost = _successful(terminals['B'], '/receipt', station_id='B', class_id=class_id, request_no='B1')
        replay = _successful(terminals['B'], '/pass/state', station_id='B', class_id=class_id, pass_no='L1')
        for station_id, address in terminals.items():
            _successful(address, '/end', station_id=station_id, class_id=class_id, issue_no='I1')
            batch = _successful(address, '/receipts', station_id=station_id, class_id=class_id)
            for receipt in batch['receipts']:
                _successful(console, '/intake', issue_no='I1', receipt=receipt)
        refusal = _successful(console, '/pass/refund', pass_no='L1', refund_no='R1')
        document = _successful(console, '/seal', class_id=class_id, issue_no='I1', close_no='K1')
    record = {
        'case_id': 'DUAL_PASS.lost_reply',
        'opened': opened,
        'lost_reply': lost,
        'replayed': replay,
        'refund': refusal,
        'pass': document['pass'],
        'charged': document['totals']['charged'],
        'used': document['totals']['used'],
    }
    if emit:
        print('POINTWISE_PASS ' + dump(record))
    return record


def zero_use_refund(directory, *, emit=False):
    """Open a pass, show missing-evidence pending, then refund after both end."""
    from tests.support import StationLink

    data = decode(SAMPLE.read_bytes())
    class_id = data['session']['class_id']
    directory = Path(directory)
    console_db = directory / 'console.sqlite'
    terminal_paths = {key: directory / f'{key}.sqlite' for key in ('A', 'B')}

    def start(stack):
        terminals = {key: stack.enter_context(running(serve_terminal(path, key)))
                     for key, path in terminal_paths.items()}
        links = {key: StationLink(terminal) for key, terminal in terminals.items()}
        addresses = {key: stack.enter_context(running(link.server())) for key, link in links.items()}
        return terminals, links, stack.enter_context(running(serve_console(console_db, addresses)))

    with ExitStack() as stack:
        terminals, links, console = start(stack)
        _successful(console, '/session', **data['session'])
        _successful(console, '/revision', class_id=class_id, **data['revision'])
        _successful(console, '/edition', class_id=class_id, revision=data['revision']['revision'], edition_no='E1')
        _successful(console, '/publish', edition_no='E1', issue_no='I1', total=1, allocation={'A': 1, 'B': 0})
        for station_id in terminals:
            _successful(console, '/load', issue_no='I1', station_id=station_id)
        opened = _successful(console, '/pass/open', issue_no='I1', pass_no='L1', sponsor='A',
                             segments={'A': 'P1', 'B': 'P2'})
        ticket = opened['ticket']
        # B's evidence cannot be collected yet: the request stays pending.
        links['B'].block.add('/pass/state')
        pending = _successful(console, '/pass/refund', pass_no='L1', refund_no='R1')
        links['B'].block.discard('/pass/state')
        # Both end unused, so neither can take a first listen any more.
        for station_id, address in terminals.items():
            _successful(address, '/end', station_id=station_id, class_id=class_id, issue_no='I1')
        refunded = _successful(console, '/pass/refund', pass_no='L1', refund_no='R1')
        late_b = request_json(terminals['B'], '/pass/listen',
                              {'station_id': 'B', 'ticket': ticket, 'request_no': 'B1'})
        late_a = request_json(terminals['A'], '/pass/listen',
                              {'station_id': 'A', 'ticket': ticket, 'request_no': 'A1'})
        balance = _successful(terminals['A'], '/balance', station_id='A', class_id=class_id)
        document = _successful(console, '/seal', class_id=class_id, issue_no='I1', close_no='K1')
    record = {
        'case_id': 'DUAL_PASS.zero_use_refund',
        'opened': opened,
        'pending_before_evidence': pending,
        'refund': refunded,
        'late_first_listen': {'B': late_b, 'A': late_a},
        'sponsor_balance': balance,
        'pass': document['pass'],
        'charged': document['totals']['charged'],
        'used': document['totals']['used'],
    }
    if emit:
        print('POINTWISE_PASS ' + dump(record))
    return record


def main():
    parser = argparse.ArgumentParser(description='榆巷社区配音教室试听服务')
    commands = parser.add_subparsers(dest='command', required=True)
    terminal = commands.add_parser('terminal')
    terminal.add_argument('station_id')
    terminal.add_argument('database', type=Path)
    terminal.add_argument('--port', type=int, required=True)
    console = commands.add_parser('console')
    console.add_argument('database', type=Path)
    console.add_argument('--port', type=int, required=True)
    console.add_argument('--station', action='append', required=True, metavar='ID=URL')
    console.add_argument('--sample', action='store_true')
    commands.add_parser('demo')
    commands.add_parser('pass-demo')
    args = parser.parse_args()
    if args.command == 'demo':
        with TemporaryDirectory() as directory:
            workday(directory, emit=True)
        with TemporaryDirectory() as directory:
            pass_workday(directory, emit=True)
        with TemporaryDirectory() as directory:
            refund_workday(directory, emit=True)
        with TemporaryDirectory() as directory:
            zero_use_refund(directory, emit=True)
        return
    if args.command == 'pass-demo':
        with TemporaryDirectory() as directory:
            pass_workday(directory, emit=True)
        with TemporaryDirectory() as directory:
            refund_workday(directory, emit=True)
        with TemporaryDirectory() as directory:
            zero_use_refund(directory, emit=True)
        return
    if args.command == 'terminal':
        server = serve_terminal(args.database, args.station_id, args.port)
    else:
        stations = {}
        for option in args.station:
            station_id, separator, address = option.partition('=')
            if not separator or not station_id or not address or station_id in stations:
                parser.error('--station requires a distinct ID=URL for each terminal')
            stations[station_id] = address
        server = serve_console(args.database, stations, args.port, sample=args.sample)
    with server:
        print(f'http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()

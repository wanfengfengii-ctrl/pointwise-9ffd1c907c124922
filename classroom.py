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
    args = parser.parse_args()
    if args.command == 'demo':
        with TemporaryDirectory() as directory:
            workday(directory, emit=True)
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

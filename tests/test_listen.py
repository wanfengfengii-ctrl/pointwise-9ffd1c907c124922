import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from protocol import request_json
from tests.support import Rig


class ListenTests(unittest.TestCase):
    def test_offline_original_receipt(self):
        rig = Rig(self)
        rig.prepare()
        rig.disconnect_console()
        original = rig.listen('A', 'A1')
        self.assertEqual((original['seq'], original['origin']['material']), (1, 'M1'))
        rig.reopen()
        rig.disconnect_console()
        self.assertEqual(rig.listen('A', 'A1'), original)
        self.assertEqual(rig.terminal('A', '/receipt', class_id='C1', request_no='A1'), original)
        self.assertEqual(rig.listen('A', 'A1', 'P2', expected=409)['error'], 'listen_conflict')
        self.assertEqual(rig.balances(), {'A': 4, 'B': 0})
        self.assertEqual(rig.listen('A', 'A2', 'P2')['seq'], 2)

    def test_local_rejections_leave_no_receipt(self):
        rig = Rig(self)
        rig.prepare()
        rig.disconnect_console()
        self.assertEqual(rig.listen('A', 'BAD', 'unknown', expected=404)['error'], 'segment_not_issued')
        self.assertEqual(rig.listen('B', 'EMPTY', expected=409)['error'], 'insufficient_units')
        for station, no in (('A', 'BAD'), ('B', 'EMPTY')):
            self.assertEqual(rig.terminal(station, '/receipt', 404, class_id='C1', request_no=no)['error'],
                             'receipt_not_found')
            self.assertEqual(rig.terminal(station, '/receipts', class_id='C1')['receipts'], [])
        self.assertEqual(rig.balances(), {'A': 5, 'B': 0})

    def test_concurrent_duplicate_has_one_debit_and_sequence(self):
        rig = Rig(self)
        rig.prepare(allocation={'A': 1, 'B': 4})
        barrier = Barrier(2, timeout=3)
        payload = {'station_id': 'A', 'class_id': 'C1', 'segment_id': 'P1', 'request_no': 'SAME'}

        def send():
            barrier.wait()
            return request_json(rig.terminals['A'], '/listen', payload)

        with ThreadPoolExecutor(max_workers=2) as executor:
            first, second = list(executor.map(lambda _: send(), range(2)))
        self.assertEqual(first, second)
        self.assertEqual(first[0], 200)
        self.assertEqual(first[1]['seq'], 1)
        self.assertEqual(rig.balances(), {'A': 0, 'B': 4})
        self.assertEqual(rig.terminal('A', '/receipts', class_id='C1')['receipts'], [first[1]])

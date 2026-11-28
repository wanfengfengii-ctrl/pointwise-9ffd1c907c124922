import unittest
from tempfile import TemporaryDirectory

from classroom import workday
from tests.support import Rig


class CloseTests(unittest.TestCase):
    def test_workday(self):
        with TemporaryDirectory() as directory:
            report = workday(directory, emit=True)
        self.assertEqual(report['status'], 'sealed')
        self.assertEqual(report['receipt'], {'close_no': 'K1', 'issue_no': 'I1', 'class_id': 'C1'})
        totals = report['totals']
        self.assertEqual((totals['used'], totals['remaining'], totals['total']), (3, 2, 5))
        a, b = totals['stations']['A'], totals['stations']['B']
        self.assertEqual((a['used'], a['remaining'], a['net_transfer']), (2, 1, -2))
        self.assertEqual((b['used'], b['remaining'], b['net_transfer']), (1, 1, 2))
        self.assertEqual([item['request_no'] for item in a['receipts']], ['A1', 'A2'])
        self.assertEqual([item['origin']['material'] for item in a['receipts']], ['M1', 'M2'])
        self.assertEqual([item['origin']['material'] for item in b['receipts']], ['M1'])

    def test_shared_receipt_no_and_wrong_origin(self):
        rig = Rig(self)
        rig.prepare(allocation={'A': 4, 'B': 1})
        a = rig.listen('A', 'SAME')
        b = rig.listen('B', 'SAME')
        revised = {**a['origin'], 'material': 'M3'}
        rig.ctl('/revision', class_id='C1', revision='R2', segments=[revised])
        rig.ctl('/edition', class_id='C1', revision='R2', edition_no='E2')
        rig.end()
        wrong = {**a, 'origin': revised}
        self.assertEqual(rig.ctl('/intake', 409, issue_no='I1', receipt=wrong)['error'], 'receipt_origin_mismatch')
        self.assertEqual(rig.seal()['missing'], [{'request_no': 'SAME', 'seq': 1}])
        collected = rig.collect(a, b)
        self.assertEqual([item['receipt'] for item in collected], [a, b])
        self.assertEqual(rig.collect(a, b), collected)
        sealed = rig.seal()
        self.assertEqual(sealed['totals']['stations']['A']['receipts'], [a])
        self.assertEqual(sealed['totals']['stations']['B']['receipts'], [b])
        self.assertEqual(sealed['totals']['used'], 2)
        rig.reopen()
        self.assertEqual(rig.ctl('/close', close_no='K1'), sealed)

    def test_zero_usage_requires_an_end_record(self):
        rig = Rig(self)
        rig.prepare()
        original = rig.listen('A', 'A1')
        rig.collect(original)
        rig.terminal('A', '/end', class_id='C1', issue_no='I1')
        pending = rig.seal()
        self.assertEqual((pending['reason'], pending['station_id']), ('end_missing', 'B'))
        rig.ctl('/close', 404, close_no='K1')
        b = rig.terminal('B', '/end', class_id='C1', issue_no='I1')
        self.assertEqual((b['used'], b['index']), (0, []))
        self.assertEqual(rig.terminal('B', '/end', class_id='C1', issue_no='I1'), b)
        self.assertEqual(rig.listen('A', 'A1'), original)
        self.assertEqual(rig.listen('A', 'A2', expected=409)['error'], 'station_ended')
        close = rig.seal()
        self.assertEqual(close['totals']['stations']['B'],
                         {'initial': 0, 'net_transfer': 0, 'used': 0, 'remaining': 0, 'receipts': []})

    def test_missing_receipt_can_resume_by_original_no(self):
        rig = Rig(self)
        rig.prepare()
        a1, a2 = rig.listen('A', 'A1'), rig.listen('A', 'A2', 'P2')
        ends = rig.end()
        self.assertEqual(ends['A']['index'], [{'request_no': 'A1', 'seq': 1}, {'request_no': 'A2', 'seq': 2}])
        original_intake = rig.collect(a2)[0]
        request = rig.seal()
        self.assertEqual((request['status'], request['reason'], request['missing']),
                         ('pending', 'receipts_mismatch', [{'request_no': 'A1', 'seq': 1}]))
        rig.ctl('/close', 404, close_no='K1')
        rig.reopen()
        self.assertEqual(rig.collect(a1, a2)[1], original_intake)
        close = rig.seal()
        self.assertEqual(close['totals']['stations']['A']['receipts'], [a1, a2])
        self.assertEqual((close['totals']['used'], close['totals']['remaining']), (2, 3))
        self.assertEqual(rig.seal(), close)
        self.assertEqual(rig.ctl('/close', close_no='K1'), close)
        rig.ctl('/seal', 409, close_no='K1', class_id='other', issue_no='I1')

    def test_pending_move_blocks_close_until_settled(self):
        rig = Rig(self)
        rig.prepare()
        a1 = rig.listen('A', 'A1')
        rig.links['B'].hold.add('/handoff/credit')
        self.assertEqual(rig.move()['status'], 'pending')
        rig.end()
        rig.collect(a1)
        pending = rig.seal()
        self.assertEqual((pending['reason'], pending['transfer_nos']), ('transfers_pending', ['T1']))
        rig.ctl('/close', 404, close_no='K1')
        delivered = rig.links['B'].deliver()
        self.assertEqual((delivered[0], delivered[1]['effect']), (200, 'credited'))
        self.assertEqual(rig.lookup('T1')['status'], 'moved')
        close = rig.seal()
        stations = close['totals']['stations']
        self.assertEqual((stations['A']['used'], stations['A']['remaining']), (1, 2))
        self.assertEqual((stations['B']['used'], stations['B']['remaining']), (0, 2))
        rig.ctl('/move', 409, **{**rig.data['move'], 'transfer_no': 'T2', 'units': 1})
        self.assertEqual(rig.seal(), close)

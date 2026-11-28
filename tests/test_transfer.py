import unittest

from tests.support import Rig


CREDIT = '/handoff/credit'
EFFECT = '/handoff/effect'
CLOSE = '/handoff/close'


class TransferTests(unittest.TestCase):
    def test_lost_reply(self):
        rig = Rig(self)
        rig.prepare()
        original = rig.listen('A', 'A1')
        link = rig.links['B']
        link.drop_reply.add(CREDIT)
        link.block.update((EFFECT, CLOSE))
        moved_while_unknown = rig.move()
        self.assertEqual(len(link.submitted), 1)
        self.assertEqual(link.submitted[0][0:2], (CREDIT, 200))
        self.assertEqual(rig.terminal('B', '/receipts', class_id='C1')['receipts'], [])
        unknown = rig.lookup('T1')
        withdrawal = rig.withdraw()
        rig.disconnect_console()
        first_balances = rig.balances()
        a = rig.exhaust('A', 'AA')
        b = rig.exhaust('B', 'BB')
        self.assertEqual((first_balances, len(a), len(b), len(a) + len(b) + 1),
                         ({'A': 2, 'B': 2}, 2, 2, 5), 'LISTEN_UNIT_DIVERGENCE')
        self.assertEqual([item['status'] for item in (moved_while_unknown, unknown, withdrawal)], ['pending'] * 3)
        self.assertEqual(link.submitted[0][2]['effect'], 'credited')
        rig.reopen()
        settled = rig.lookup('T1')
        self.assertEqual(settled['status'], 'moved')
        self.assertEqual(rig.move(), settled)
        rejected_withdrawal = rig.withdraw()
        self.assertEqual((rejected_withdrawal['status'], rejected_withdrawal['reason']), ('conflict', 'moved'))
        self.assertEqual(rig.lookup('W1'), rejected_withdrawal)
        self.assertEqual(rig.balances(), {'A': 0, 'B': 0})
        for item in [original, *a, *b]:
            same = rig.terminal(item['station_id'], '/receipt', class_id='C1', request_no=item['request_no'])
            self.assertEqual(same, item)

    def test_late_delivery(self):
        rig = Rig(self)
        rig.prepare()
        original = rig.listen('A', 'A1')
        link = rig.links['B']
        link.hold.add(CREDIT)
        self.assertEqual(rig.move()['status'], 'pending')
        self.assertEqual(len(link.queued), 1)
        withdrawn = rig.withdraw()
        a = rig.exhaust('A', 'AA')
        late_status, late = link.deliver()
        rig.reopen()
        b = rig.exhaust('B', 'BB')
        self.assertEqual((len(a), len(b), len(a) + len(b) + 1), (4, 0, 5), 'LISTEN_UNIT_DIVERGENCE')
        self.assertEqual(withdrawn['status'], 'withdrawn')
        self.assertEqual((late_status, late['effect']), (200, 'closed'))
        old_move = rig.lookup('T1')
        self.assertEqual(old_move['status'], 'withdrawn')
        self.assertEqual(rig.move(), old_move)
        self.assertEqual(rig.withdraw(), withdrawn)
        self.assertEqual(rig.lookup('W1'), withdrawn)
        rig.ctl('/move', 409, **{**rig.data['move'], 'units': 1})
        rig.ctl('/withdraw', 409, class_id='C1', transfer_no='elsewhere', withdraw_no='W1')
        rig.ctl('/move/lookup', 404, class_id='C1', operation_no='unknown')
        self.assertEqual(rig.terminal('A', '/receipt', class_id='C1', request_no='A1'), original)
        self.assertEqual(rig.balances(), {'A': 0, 'B': 0})

    def test_pending_shares(self):
        rig = Rig(self)
        rig.prepare()
        rig.listen('A', 'A1')
        rig.links['B'].hold.add(CREDIT)
        self.assertEqual(rig.move()['status'], 'pending')
        self.assertEqual(rig.lookup('T1')['status'], 'pending')
        rig.disconnect_console()
        self.assertEqual(rig.balances(), {'A': 2, 'B': 0})
        self.assertEqual(len(rig.exhaust('A', 'AA')), 2)
        self.assertEqual(len(rig.exhaust('B', 'BB')), 0)

    def test_used_units_are_unavailable_for_transfer(self):
        rig = Rig(self)
        rig.prepare()
        for seq in range(1, 5):
            self.assertEqual(rig.listen('A', f'A{seq}')['seq'], seq)
        self.assertEqual(rig.balances(), {'A': 1, 'B': 0})
        rejected = rig.move()
        self.assertEqual(rejected['status'], 'rejected')
        self.assertEqual(rig.lookup('T1'), rejected)
        self.assertEqual(rig.balances(), {'A': 1, 'B': 0})
        self.assertEqual(rig.listen('A', 'A5')['seq'], 5)
        rig.listen('B', 'B1', expected=409)
        rig.reopen()
        self.assertEqual(rig.move(), rejected)

    def test_move_can_resume_after_an_unavailable_source(self):
        rig = Rig(self)
        rig.prepare()
        rig.links['A'].block.add('/handoff/hold')
        self.assertEqual(rig.move()['status'], 'pending')
        self.assertEqual(rig.balances(), {'A': 5, 'B': 0})
        rig.reopen()
        moved = rig.move()
        self.assertEqual(moved['status'], 'moved')
        self.assertEqual(rig.move(), moved)
        self.assertEqual(rig.balances(), {'A': 3, 'B': 2})

    def test_withdrawal_waits_for_source_return(self):
        rig = Rig(self)
        rig.prepare()
        rig.links['B'].hold.add(CREDIT)
        self.assertEqual(rig.move()['status'], 'pending')
        rig.links['A'].drop_reply.add('/handoff/return')
        self.assertEqual(rig.withdraw()['status'], 'pending')
        self.assertEqual(rig.balances(), {'A': 5, 'B': 0})
        self.assertEqual(rig.links['B'].deliver()[1]['effect'], 'closed')
        rig.reopen()
        settled = rig.lookup('W1')
        self.assertEqual(settled['status'], 'withdrawn')
        self.assertEqual(rig.withdraw(), settled)
        self.assertEqual(rig.balances(), {'A': 5, 'B': 0})

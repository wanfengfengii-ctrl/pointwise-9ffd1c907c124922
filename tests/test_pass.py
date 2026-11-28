import unittest
from tempfile import TemporaryDirectory

from classroom import pass_workday, refund_workday, zero_use_refund
from protocol import Unavailable, dump, request_json, running
from tests.support import Rig, StationLink


def prepare_pass(rig, *, allocation=None, total=1):
    rig.draft()
    rig.ctl('/revision', class_id='C1', **rig.data['revision'])
    rig.ctl('/edition', class_id='C1', revision='R1', edition_no='E1')
    issue = rig.ctl('/publish', edition_no='E1', issue_no='I1', total=total,
                    allocation=allocation or {'A': 1, 'B': 0})
    for station in ('A', 'B'):
        rig.ctl('/load', issue_no='I1', station_id=station)
    return issue


class PassOpenTests(unittest.TestCase):
    def test_two_stations_one_charge(self):
        rig = Rig(self)
        prepare_pass(rig)
        opened = rig.open_pass()
        self.assertEqual(opened['status'], 'open')
        ticket = opened['ticket']
        self.assertEqual(ticket['sponsor'], 'A')
        self.assertEqual({key: part['segment_id'] for key, part in ticket['bindings'].items()},
                         {'A': 'P1', 'B': 'P2'})
        self.assertEqual(rig.open_pass()['ticket'], ticket)
        self.assertEqual(rig.balances(), {'A': 0, 'B': 0})

        first = rig.pass_listen('B', 'B1', ticket)
        self.assertEqual((first['segment_id'], first['origin']['material'], first['pass_no']),
                         ('P2', 'M2', 'L1'))
        second = rig.pass_listen('A', 'A1', ticket)
        self.assertEqual((second['segment_id'], second['origin']['material'], second['pass_no']),
                         ('P1', 'M1', 'L1'))
        self.assertEqual((first['seq'], second['seq']), (1, 1))
        self.assertEqual(rig.balances(), {'A': 0, 'B': 0})
        # Only verified intakes move the console's pass status to used.
        self.assertEqual(rig.pass_status()['receipts'], {})
        rig.end()
        rig.collect(first, second)
        status = rig.pass_status()
        self.assertEqual(status['status'], 'used')
        self.assertEqual(status['receipts'], {'B': first, 'A': second})

    def test_conflicts_and_replays(self):
        rig = Rig(self)
        prepare_pass(rig)
        ticket = rig.open_pass()['ticket']
        first = rig.pass_listen('B', 'B1', ticket)
        # Same number and parameters replays the original receipt.
        self.assertEqual(rig.pass_listen('B', 'B1', ticket), first)
        # Same number, changed segment conflicts.
        wrong = {**ticket, 'bindings': {**ticket['bindings'],
                                        'B': {**ticket['bindings']['B'], 'segment_id': 'P1'}}}
        self.assertEqual(rig.terminal('B', '/pass/listen', 409, ticket=wrong, request_no='B1')['error'],
                         'pass_origin_mismatch')
        # A second request number on an already-used station conflicts.
        self.assertEqual(rig.terminal('B', '/pass/listen', 409, ticket=ticket, request_no='B2')['error'],
                         'pass_already_used')

    def test_open_requires_sponsor_units_and_one_per_issue(self):
        rig = Rig(self)
        prepare_pass(rig, allocation={'A': 0, 'B': 1})
        self.assertEqual(rig.open_pass(409)['error'], 'insufficient_units')
        rig.ctl('/pass/status', 404, pass_no='L1')
        # Sponsoring from the funded station works and locks its only unit.
        opened = rig.open_pass(sponsor='B', segments={'A': 'P1', 'B': 'P2'})
        self.assertEqual(opened['status'], 'open')
        self.assertEqual(rig.balances(), {'A': 0, 'B': 0})

    def test_open_conflicts(self):
        rig = Rig(self)
        prepare_pass(rig)
        rig.open_pass()
        rig.open_pass(409, sponsor='B')
        rig.open_pass(409, segments={'A': 'P2', 'B': 'P1'})
        rig.open_pass(409, pass_no='L2')

    def test_open_lost_hold_reply_replays_without_double_lock(self):
        rig = Rig(self)
        prepare_pass(rig)
        rig.links['A'].drop_reply.add('/pass/hold')
        self.assertEqual(rig.open_pass()['status'], 'pending')
        self.assertEqual(rig.links['A'].submitted[0][0:2], ('/pass/hold', 200))
        self.assertEqual(rig.balances(), {'A': 0, 'B': 0})
        rig.reopen()
        opened = rig.open_pass()
        self.assertEqual(opened['status'], 'open')
        self.assertEqual(rig.balances(), {'A': 0, 'B': 0})

    def test_ordinary_listen_uses_unlocked_units(self):
        rig = Rig(self)
        prepare_pass(rig, allocation={'A': 2, 'B': 0}, total=2)
        ticket = rig.open_pass()['ticket']
        self.assertEqual(rig.balances(), {'A': 1, 'B': 0})
        # The pass locked one unit; the other is still ordinary listening.
        self.assertEqual(rig.listen('A', 'ORD')['seq'], 1)
        self.assertEqual(rig.balances(), {'A': 0, 'B': 0})
        self.assertEqual(rig.listen('A', 'ORD2', expected=409)['error'], 'insufficient_units')
        # The locked pass unit is still redeemable on both stations.
        self.assertEqual(rig.pass_listen('A', 'A1', ticket)['seq'], 2)
        self.assertEqual(rig.pass_listen('B', 'B1', ticket)['seq'], 1)

    def test_stations_can_redeem_while_console_is_off(self):
        rig = Rig(self)
        prepare_pass(rig)
        ticket = rig.open_pass()['ticket']
        rig.disconnect_console()
        first = rig.pass_listen('B', 'B1', ticket)
        second = rig.pass_listen('A', 'A1', ticket)
        self.assertEqual((first['segment_id'], second['segment_id']), ('P2', 'P1'))
        self.assertEqual(rig.pass_listen('B', 'B1', ticket), first)
        self.assertEqual(rig.balances(), {'A': 0, 'B': 0})

    def test_ticket_from_another_issue_is_rejected(self):
        rig = Rig(self)
        prepare_pass(rig)
        ticket = rig.open_pass()['ticket']
        forged = {**ticket, 'issue_no': 'OTHER'}
        self.assertEqual(rig.terminal('B', '/pass/listen', 409, ticket=forged, request_no='B1')['error'],
                         'pass_issue_mismatch')


class PassRefundTests(unittest.TestCase):
    def test_confirmed_use_rejects_refund(self):
        rig = Rig(self)
        prepare_pass(rig)
        ticket = rig.open_pass()['ticket']
        original = rig.pass_listen('B', 'B1', ticket)
        result = rig.refund()
        self.assertEqual((result['status'], result['reason']), ('rejected', 'pass_used'))
        self.assertEqual(rig.refund(), result)
        # The surviving station can still redeem.
        self.assertEqual(rig.pass_listen('A', 'A1', ticket)['segment_id'], 'P1')
        self.assertEqual(rig.balances(), {'A': 0, 'B': 0})
        self.assertEqual(rig.terminal('B', '/receipt', class_id='C1', request_no='B1'), original)

    def test_refund_needs_both_sides_unable(self):
        rig = Rig(self)
        prepare_pass(rig)
        ticket = rig.open_pass()['ticket']
        # Nothing used, but both can still listen: pending.
        pending = rig.refund()
        self.assertEqual(pending['status'], 'pending')
        self.assertEqual(pending['reason'], 'evidence_incomplete')
        # Ordinary listening still works while the pass is open; exhaust B's zero
        # allocation and A's locked unit is not ordinary spending.
        self.assertEqual(rig.listen('A', 'A9', expected=409)['error'], 'insufficient_units')

    def test_zero_use_refund_releases_sponsor_unit(self):
        rig = Rig(self)
        prepare_pass(rig)
        ticket = rig.open_pass()['ticket']
        # Close both stations without any use, then refund.
        rig.end()
        result = rig.refund()
        self.assertEqual(result['status'], 'refunded')
        self.assertEqual(result['pass_no'], 'L1')
        self.assertEqual(rig.refund(), result)
        self.assertEqual(rig.pass_status()['status'], 'refunded')
        # Late first listens are refused on both stations.
        self.assertEqual(rig.pass_listen('B', 'B1', ticket, expected=409)['error'], 'station_ended')
        self.assertEqual(rig.pass_listen('A', 'A1', ticket, expected=409)['error'], 'station_ended')

    def test_release_blocks_late_first_use(self):
        rig = Rig(self)
        prepare_pass(rig)
        ticket = rig.open_pass()['ticket']
        # Releasing both stations marks the pass closed; the sponsor unit returns
        # to the ordinary balance exactly once.
        self.assertEqual(rig.terminal('A', '/pass/release', ticket=ticket)['effect'], 'released')
        self.assertEqual(rig.terminal('A', '/pass/release', ticket=ticket)['effect'], 'moot')
        self.assertEqual(rig.terminal('B', '/pass/release', ticket=ticket)['effect'], 'moot')
        self.assertEqual(rig.balances(), {'A': 1, 'B': 0})
        self.assertEqual(rig.pass_listen('A', 'A1', ticket, expected=409)['error'], 'pass_closed')
        self.assertEqual(rig.pass_listen('B', 'B1', ticket, expected=409)['error'], 'pass_closed')
        self.assertEqual(rig.listen('A', 'A2')['seq'], 1)

    def test_refund_unavailable_station_stays_pending(self):
        rig = Rig(self)
        prepare_pass(rig)
        rig.open_pass()
        rig.end()
        rig.links['B'].block.add('/pass/state')
        pending = rig.refund()
        self.assertEqual(pending['status'], 'pending')
        self.assertEqual(pending['unknown'], ['B'])
        rig.reopen()
        settled = rig.refund()
        self.assertEqual(settled['status'], 'refunded')

    def test_partial_release_retries_without_returning_unit_early(self):
        rig = Rig(self)
        prepare_pass(rig)
        rig.open_pass()
        rig.end()
        # B cannot release, so the sponsor's unit must not come back yet.
        rig.links['B'].block.add('/pass/release')
        pending = rig.refund()
        self.assertEqual((pending['status'], pending['reason'], pending['unknown']),
                         ('pending', 'release_unavailable', ['B']))
        self.assertEqual(rig.balances(), {'A': 0, 'B': 0})
        rig.reopen()
        settled = rig.refund()
        self.assertEqual(settled['status'], 'refunded')
        self.assertEqual(rig.balances(), {'A': 1, 'B': 0})
        self.assertEqual(rig.refund(), settled)

    def test_lost_reply_replays_original(self):
        rig = Rig(self)
        prepare_pass(rig)
        ticket = rig.open_pass()['ticket']
        relay = StationLink(rig.terminals['B'])
        relay.drop_reply.add('/pass/listen')
        payload = {'station_id': 'B', 'ticket': ticket, 'request_no': 'B1'}
        rig.disconnect_console()
        with running(relay.server()) as address:
            with self.assertRaises(Unavailable):
                request_json(address, '/pass/listen', payload)
        receipt = rig.terminal('B', '/receipt', class_id='C1', request_no='B1')
        self.assertEqual(relay.submitted, [('/pass/listen', 200, receipt)])
        rig.reopen()
        self.assertEqual(rig.pass_listen('B', 'B1', ticket), receipt)
        # Confirmed by station state alone (no intake yet), the refund is rejected.
        refusal = rig.refund()
        self.assertEqual((refusal['status'], refusal['reason']), ('rejected', 'pass_used'))
        # The surviving station can still redeem its own segment.
        self.assertEqual(rig.pass_listen('A', 'A1', ticket)['segment_id'], 'P1')
        rig.end()
        rig.collect(receipt, rig.terminal('A', '/receipt', class_id='C1', request_no='A1'))
        self.assertEqual(rig.pass_status()['status'], 'used')


class PassCloseTests(unittest.TestCase):
    def test_close_records_pass_and_charge(self):
        rig = Rig(self)
        prepare_pass(rig)
        ticket = rig.open_pass()['ticket']
        b = rig.pass_listen('B', 'B1', ticket)
        a = rig.pass_listen('A', 'A1', ticket)
        rig.end()
        rig.collect(a)
        partial = rig.seal()
        self.assertEqual(partial['status'], 'pending')
        self.assertEqual([item['request_no'] for item in partial['missing']], ['B1'])
        rig.collect(b)
        sealed = rig.seal()
        self.assertEqual(sealed['totals']['used'], 2)
        self.assertEqual(sealed['totals']['charged'], 1)
        self.assertEqual(sealed['totals']['stations']['A']['charged'], 1)
        self.assertEqual(sealed['totals']['stations']['B']['charged'], 0)
        self.assertEqual(sealed['pass']['status'], 'used')
        self.assertEqual(sealed['pass']['stations'],
                         {'A': {'status': 'used', 'request_no': 'A1', 'seq': 1},
                          'B': {'status': 'used', 'request_no': 'B1', 'seq': 1}})
        rig.reopen()
        self.assertEqual(rig.ctl('/close', close_no='K1'), sealed)

    def test_refunded_zero_use_closes_with_unused_stations(self):
        rig = Rig(self)
        prepare_pass(rig)
        rig.open_pass()
        rig.end()
        self.assertEqual(rig.refund()['status'], 'refunded')
        sealed = rig.seal()
        self.assertEqual(sealed['totals']['used'], 0)
        self.assertEqual(sealed['totals']['charged'], 0)
        self.assertEqual(sealed['totals']['remaining'], 1)
        self.assertEqual(sealed['pass']['status'], 'refunded')
        self.assertEqual(sealed['pass']['stations'], {'A': {'status': 'unused'}, 'B': {'status': 'unused'}})

    def test_unsettled_pass_blocks_close(self):
        rig = Rig(self)
        prepare_pass(rig)
        rig.open_pass()
        rig.end()
        rig.collect()
        pending = rig.seal()
        self.assertEqual(pending['reason'], 'pass_unsettled')
        self.assertEqual(pending['pass_no'], 'L1')

    def test_intake_rejects_wrong_segment(self):
        rig = Rig(self)
        prepare_pass(rig, allocation={'A': 1, 'B': 1}, total=2)
        ticket = rig.open_pass()['ticket']
        receipt = rig.pass_listen('B', 'B1', ticket)
        rig.end()
        forged = {**receipt, 'segment_id': 'P1', 'origin': ticket['bindings']['A']['origin']}
        self.assertEqual(rig.ctl('/intake', 409, issue_no='I1', receipt=forged)['error'],
                         'receipt_origin_mismatch')


class PassDemoTests(unittest.TestCase):
    def test_pass_workday_demo(self):
        with TemporaryDirectory() as directory:
            document = pass_workday(directory)
        self.assertEqual((document['totals']['used'], document['totals']['charged']), (2, 1))
        self.assertEqual(document['pass']['status'], 'used')
        self.assertEqual({key: item['status'] for key, item in document['pass']['stations'].items()},
                         {'A': 'used', 'B': 'used'})

    def test_reply_loss_demo_rejects_refund(self):
        with TemporaryDirectory() as directory:
            record = refund_workday(directory)
        self.assertEqual(record['lost_reply']['segment_id'], 'P2')
        self.assertEqual(record['replayed']['stage'], 'spent')
        self.assertEqual((record['refund']['status'], record['refund']['reason']),
                         ('rejected', 'pass_used'))
        self.assertEqual(record['pass']['status'], 'used')

    def test_zero_use_refund_demo(self):
        with TemporaryDirectory() as directory:
            record = zero_use_refund(directory)
        self.assertEqual(record['pending_before_evidence']['status'], 'pending')
        self.assertEqual(record['refund']['status'], 'refunded')
        self.assertEqual(record['late_first_listen'], {'B': (409, {'error': 'station_ended'}),
                                                       'A': (409, {'error': 'station_ended'})})
        self.assertEqual(record['sponsor_balance'], {'available': 1})
        self.assertEqual(record['pass']['status'], 'refunded')
        self.assertEqual((record['used'], record['charged']), (0, 0))


if __name__ == '__main__':
    unittest.main()

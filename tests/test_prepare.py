import unittest

from issue.console import initialize_console
from tests.support import Rig


class PrepareTests(unittest.TestCase):
    def test_order_revision_and_reload(self):
        rig = Rig(self)
        edition, issue = rig.prepare(load=False)
        self.assertEqual([part['segment_id'] for part in edition['segments']], ['P1', 'P2'])
        before = edition['segments'][0]
        self.assertEqual((before['start'], before['end'], before['material']), (2, 6, 'M1'))
        changed = {**before, 'material': 'M3', 'line': '这是后来的示范。'}
        rig.ctl('/revision', class_id='C1', revision='R2', segments=[changed])
        newer = rig.ctl('/edition', class_id='C1', revision='R2', edition_no='E2')
        self.assertEqual(newer['segments'], [changed])
        rig.ctl('/revision', 409, class_id='C1', revision='R1', segments=[changed])
        self.assertEqual(rig.ctl('/edition/get', edition_no='E1'), edition)
        issued_again = rig.ctl('/publish', edition_no='E1', **rig.data['issue'])
        self.assertEqual(issued_again, issue)
        records = {key: rig.ctl('/load', issue_no='I1', station_id=key) for key in ('A', 'B')}
        self.assertEqual(rig.balances(), {'A': 5, 'B': 0})
        self.assertEqual(rig.terminal('A', '/loaded', class_id='C1')['segments'][0], before)
        rig.reopen()
        for key in ('A', 'B'):
            self.assertEqual(rig.ctl('/load', issue_no='I1', station_id=key), records[key])
        self.assertEqual(rig.balances(), {'A': 5, 'B': 0})

    def test_edition_uses_all_three_sort_keys(self):
        rig = Rig(self)
        rig.draft()
        template = rig.data['revision']['segments'][0]
        parts = [{**template, 'segment_id': key, 'start': start, 'end': end}
                 for key, start, end in [('D', 5, 8), ('B', 2, 4), ('C', 2, 6), ('A', 2, 4)]]
        rig.ctl('/revision', class_id='C1', revision='R1', segments=parts)
        edition = rig.ctl('/edition', class_id='C1', revision='R1', edition_no='E1')
        self.assertEqual([item['segment_id'] for item in edition['segments']], ['A', 'B', 'C', 'D'])

    def test_issue_retry_and_load_scope(self):
        rig = Rig(self)
        _, issue = rig.prepare(load=False)
        repeat = rig.ctl('/publish', edition_no='E1', issue_no='I1', total=5, allocation={'B': 0, 'A': 5})
        self.assertEqual(repeat, issue)
        self.assertEqual(rig.ctl('/publish', 409, edition_no='E1', issue_no='I1', total=5,
                                 allocation={'A': 4, 'B': 1})['error'], 'issue_conflict')
        rig.ctl('/load', 409, issue_no='I1', station_id='C')
        rig.terminal('A', '/load', 409, issue={**issue, 'allocation': {'C': 5, 'B': 0}})
        status = rig.terminal('A', '/loaded', 404, class_id='C1')
        self.assertEqual(status['error'], 'class_not_loaded')
        rig.terminal('A', '/balance', 404, class_id='C1')

    def test_reinitialize_preserves_edits_and_usage(self):
        rig = Rig(self, sample=True)
        _, issue = rig.prepare()
        rig.ctl('/session', class_id='C2', title='另一堂课')
        draft = [{'segment_id': 'P1', 'start': 3, 'end': 7, 'line': '人工改过的草稿。', 'material': 'M4'}]
        rig.ctl('/revision', class_id='C1', revision='R2', segments=draft)
        first = rig.listen('A', 'A1')
        initialize_console(rig.console_db, sample=True)
        rig.reopen()
        self.assertEqual(rig.ctl('/revision/get', class_id='C1', revision='R2')['segments'], draft)
        self.assertEqual(rig.ctl('/session/get', class_id='C2')['title'], '另一堂课')
        self.assertEqual(rig.ctl('/issue', issue_no='I1'), issue)
        rig.ctl('/load', issue_no='I1', station_id='A')
        self.assertEqual(rig.balances(), {'A': 4, 'B': 0})
        self.assertEqual(rig.terminal('A', '/receipt', class_id='C1', request_no='A1'), first)

    def test_sample_initialization_keeps_the_sample_revision_edit(self):
        rig = Rig(self, sample=True)
        draft = rig.ctl('/revision/get', class_id='C1', revision='R1')['segments']
        draft[0]['line'] = '老师改过的示范。'
        rig.ctl('/revision', class_id='C1', revision='R1', segments=draft)
        rig.reopen()
        self.assertEqual(rig.ctl('/revision/get', class_id='C1', revision='R1')['segments'], draft)

    def test_invalid_edition(self):
        rig = Rig(self)
        rig.draft()
        part = rig.data['revision']['segments'][0]
        no_start = {key: value for key, value in part.items() if key != 'start'}
        for segments, error in [
            ([{**part, 'start': 4, 'end': 4}], 'invalid_beat_range'),
            ([{**part, 'start': True}], 'invalid_beat_range'),
            ([{**part, 'start': 1.0}], 'invalid_beat_range'),
            ([no_start], 'invalid_segment_fields'),
            ([{**part, 'material': ''}], 'invalid_identity'),
            ([part, {**part, 'start': 1, 'end': 4}], 'duplicate_segment'),
        ]:
            with self.subTest(error=error, segments=segments):
                rig.ctl('/revision', class_id='C1', revision='R1', segments=segments)
                response = rig.ctl('/edition', 400, class_id='C1', revision='R1', edition_no='E1')
                self.assertEqual(response['error'], error)
                rig.ctl('/edition/get', 404, edition_no='E1')
                rig.ctl('/publish', 404, edition_no='E1', **rig.data['issue'])
                rig.ctl('/issue', 404, issue_no='I1')

    def test_invalid_allocation(self):
        rig = Rig(self)
        rig.draft()
        rig.ctl('/revision', class_id='C1', **rig.data['revision'])
        rig.ctl('/edition', class_id='C1', revision='R1', edition_no='E1')
        for total, allocation in [(5, {'A': 5, 'B': 1}), (5, {'A': 4, 'B': True}),
                                  (5, {'A': 4.0, 'B': 1}), (5, {'A': 6, 'B': -1}),
                                  (5, {'A': 5}), (True, {'A': 1, 'B': 0}), (5.0, {'A': 5, 'B': 0})]:
            with self.subTest(total=total, allocation=allocation):
                rig.ctl('/publish', 400, edition_no='E1', issue_no='I1', total=total, allocation=allocation)
                rig.ctl('/issue', 404, issue_no='I1')
                rig.ctl('/load', 404, issue_no='I1', station_id='A')
        for station in ('A', 'B'):
            rig.terminal(station, '/loaded', 404, class_id='C1')
            rig.terminal(station, '/balance', 404, class_id='C1')

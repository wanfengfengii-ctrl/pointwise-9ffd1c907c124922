from close.intake import list_intake_receipts
from close.totals import calculate_totals
from issue.passbook import pass_close_views
from protocol import Problem
from transfer.lookup import read_class_settlements


def reconcile_class(conn, issue, ends):
    transfers = read_class_settlements(conn, issue['class_id'])
    pending = [item['transfer_no'] for item in transfers if item['status'] == 'pending']
    if pending:
        return {'status': 'pending', 'reason': 'transfers_pending', 'transfer_nos': pending}

    verified = {}
    for station_id in issue['allocation']:
        end = ends.get(station_id)
        if end is None:
            return {'status': 'pending', 'reason': 'end_missing', 'station_id': station_id}
        if (end['class_id'], end['issue_no'], end['station_id']) != (issue['class_id'], issue['issue_no'], station_id):
            return {'status': 'pending', 'reason': 'end_mismatch', 'station_id': station_id}
        expected = end['index']
        received = list_intake_receipts(conn, issue['issue_no'], station_id)
        actual = [{'request_no': item['request_no'], 'seq': item['seq']} for item in received]
        if expected != actual or end['used'] != len(received):
            present = {(item['request_no'], item['seq']) for item in actual}
            missing = [item for item in expected if (item['request_no'], item['seq']) not in present]
            return {'status': 'pending', 'reason': 'receipts_mismatch', 'station_id': station_id, 'missing': missing}
        verified[station_id] = received

    passes = pass_close_views(conn, issue['issue_no'])
    if passes['status'] == 'pending':
        return passes
    try:
        totals = calculate_totals(issue, transfers, verified, passes['pass'])
    except Problem as error:
        return {'status': 'pending', 'reason': error.code}
    report = {'status': 'ready', 'totals': totals, 'transfers': transfers}
    if passes['pass'] is not None:
        report['pass'] = passes['pass']
    return report

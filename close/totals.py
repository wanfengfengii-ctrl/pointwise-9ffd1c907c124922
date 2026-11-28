from protocol import Problem


def calculate_totals(issue, transfers, verified):
    net = dict.fromkeys(issue['allocation'], 0)
    for transfer in transfers:
        status = transfer['status']
        if status == 'pending':
            raise Problem(409, 'transfers_pending')
        if status == 'moved':
            net[transfer['source']] -= transfer['units']
            net[transfer['target']] += transfer['units']

    stations = {}
    for station, initial in issue['allocation'].items():
        receipts = verified[station]
        used = len(receipts)
        remaining = initial + net[station] - used
        if remaining < 0:
            raise Problem(409, 'negative_station_remainder')
        stations[station] = {'initial': initial, 'net_transfer': net[station], 'used': used,
                             'remaining': remaining, 'receipts': receipts}
    used = sum(entry['used'] for entry in stations.values())
    remaining = sum(entry['remaining'] for entry in stations.values())
    if used + remaining != issue['total']:
        raise Problem(409, 'class_total_mismatch')
    return {'stations': stations, 'used': used, 'remaining': remaining, 'total': issue['total']}

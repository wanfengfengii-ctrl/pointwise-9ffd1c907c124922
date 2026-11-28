from protocol import Problem


def calculate_totals(issue, transfers, verified, pass_view=None):
    net = dict.fromkeys(issue['allocation'], 0)
    for transfer in transfers:
        status = transfer['status']
        if status == 'pending':
            raise Problem(409, 'transfers_pending')
        if status == 'moved':
            net[transfer['source']] -= transfer['units']
            net[transfer['target']] += transfer['units']

    stations = {}
    charged_total = 0
    for station, initial in issue['allocation'].items():
        receipts = verified[station]
        used = len(receipts)
        if pass_view is None:
            charged = used
        else:
            charged = sum(1 for item in receipts if 'pass_no' not in item)
            if pass_view['status'] == 'used' and pass_view['sponsor'] == station:
                charged += 1
        charged_total += charged
        remaining = initial + net[station] - charged
        if remaining < 0:
            raise Problem(409, 'negative_station_remainder')
        entry = {'initial': initial, 'net_transfer': net[station], 'used': used}
        if pass_view is not None:
            entry['charged'] = charged
        entry.update(remaining=remaining, receipts=receipts)
        stations[station] = entry
    used = sum(entry['used'] for entry in stations.values())
    remaining = sum(entry['remaining'] for entry in stations.values())
    if charged_total + remaining != issue['total']:
        raise Problem(409, 'class_total_mismatch')
    totals = {'stations': stations, 'used': used}
    if pass_view is not None:
        totals['charged'] = charged_total
    totals.update(remaining=remaining, total=issue['total'])
    return totals

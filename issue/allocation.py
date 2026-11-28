from protocol import Problem, identity, units


def validate_allocation(total, allocation):
    units(total)
    if not isinstance(allocation, dict) or len(allocation) != 2:
        raise Problem(400, 'expected_two_stations')
    for station, amount in allocation.items():
        identity(station)
        units(amount)
    if sum(allocation.values()) != total:
        raise Problem(400, 'allocation_total_mismatch')
    return dict(sorted(allocation.items()))

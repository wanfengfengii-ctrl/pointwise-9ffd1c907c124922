from dataclasses import dataclass

from protocol import Problem, identity


@dataclass(frozen=True)
class Segment:
    segment_id: str
    start: int
    end: int
    line: str
    material: str


def validate_segments(raw):
    if not isinstance(raw, list) or not raw:
        raise Problem(400, 'empty_segments')
    validated = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict) or item.keys() != {'segment_id', 'start', 'end', 'line', 'material'}:
            raise Problem(400, 'invalid_segment_fields')
        segment = Segment(**item)
        identity(segment.segment_id)
        identity(segment.line)
        identity(segment.material)
        if type(segment.start) is not int or type(segment.end) is not int or segment.start >= segment.end:
            raise Problem(400, 'invalid_beat_range')
        if segment.segment_id in seen:
            raise Problem(400, 'duplicate_segment')
        seen.add(segment.segment_id)
        validated.append(segment)
    return validated


def order_segments(segments):
    return sorted(segments, key=lambda item: (item.start, item.end, item.segment_id))

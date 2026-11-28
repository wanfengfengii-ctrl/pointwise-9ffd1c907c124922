from dataclasses import dataclass

from protocol import body_at, identity


@dataclass(frozen=True)
class CloseDocument:
    close_no: str
    class_id: str
    issue_no: str
    edition_no: str
    totals: dict
    transfers: list[dict]
    status: str = 'sealed'


def close_lookup(conn, close_no):
    return body_at(conn, 'SELECT body FROM closures WHERE close_no = ? AND body IS NOT NULL', (identity(close_no),))

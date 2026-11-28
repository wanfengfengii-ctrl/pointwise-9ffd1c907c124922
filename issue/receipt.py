from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class IssueReceipt:
    issue_no: str
    class_id: str
    edition_no: str
    total: int
    allocation: dict[str, int]


def make_issue_receipt(issue_no, class_id, edition_no, total, allocation):
    return IssueReceipt(issue_no, class_id, edition_no, total, dict(allocation))


def matches_issue_request(receipt, edition_no, total, allocation):
    requested = make_issue_receipt(receipt['issue_no'], receipt['class_id'], edition_no, total, allocation)
    return receipt == asdict(requested)

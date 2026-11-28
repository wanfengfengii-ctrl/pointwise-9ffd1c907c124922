"""Run the original one-unit rehearsal and reuse its setup for the paired pass."""
import unittest

from protocol import Unavailable, dump, request_json, running
from tests.support import Rig, StationLink


def prepare_one_unit(rig):
    rig.draft()
    rig.ctl("/revision", class_id="C1", **rig.data["revision"])
    rig.ctl("/edition", class_id="C1", revision="R1", edition_no="E1")
    issue = rig.ctl("/publish", edition_no="E1", issue_no="I1", total=1,
                    allocation={"A": 1, "B": 0})
    for station in ("A", "B"):
        rig.ctl("/load", issue_no="I1", station_id=station)
    return issue


class OrdinaryRehearsal(unittest.TestCase):
    def test_one_unit_after_lost_reply(self):
        rig = Rig(self)
        prepare_one_unit(rig)
        relay = StationLink(rig.terminals["A"])
        relay.drop_reply.add("/listen")
        payload = {"station_id": "A", "class_id": "C1", "segment_id": "P1", "request_no": "A1"}
        rig.disconnect_console()
        with running(relay.server()) as address:
            with self.assertRaises(Unavailable):
                request_json(address, "/listen", payload)
        receipt = rig.terminal("A", "/receipt", class_id="C1", request_no="A1")
        self.assertEqual(relay.submitted, [("/listen", 200, receipt)])
        self.assertEqual(receipt["origin"]["material"], "M1")
        refusal = rig.listen("B", "B1", "P2", expected=409)
        self.assertEqual(refusal, {"error": "insufficient_units"})
        self.assertEqual(rig.balances(), {"A": 0, "B": 0})
        rig.reopen()
        self.assertEqual(rig.listen("A", "A1"), receipt)
        rig.end()
        rig.collect(receipt)
        totals = rig.seal()["totals"]
        self.assertEqual((totals["used"], totals["remaining"]), (1, 0))
        print(dump({"original": receipt, "comparison_refusal": refusal, "totals": totals}))


if __name__ == "__main__":
    unittest.main()

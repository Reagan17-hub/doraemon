"""Offline regression tests for replaying and rendering trace-trial reports."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import re
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_trace_trial as fixtures
import trace_trial as trial
from layout_support.review import confirmed_points, render_review


def payload(html):
    return re.search(r'<script\b[^>]*\bid="cases"[^>]*>(.*?)</script>', html, re.S).group(1)


class TrialReport(unittest.TestCase):
    def setUp(self):
        self.sample = fixtures.TrialReplay()
        self.addCleanup(self.sample.doCleanups)
        self.sample.setUp()
        self.html = self.sample.root/"复验.html"

    def launch(self, name, pair=fixtures.PAIR, reject=()):
        args = self.sample.args
        args.out_dir = self.sample.root/name
        args.pair = pair
        args.policy = None
        with patch.multiple(fixtures.LocalClient, reject=set(reject), edited=[]):
            self.sample.launch()
        return args.out_dir

    def report(self, *folders, rc=0):
        args = ["report", "--dir", *map(str, folders), "--out-html", str(self.html), "--json"]
        with redirect_stdout(io.StringIO()) as out, patch.object(trial, "CopySession") as session:
            code = trial.main(args)
            session.assert_not_called()
        self.assertEqual(code, rc, out.getvalue())
        result = json.loads(out.getvalue())
        self.assertEqual(result["decision"], "report" if rc == 0 else "stop")
        return result

    def test_replay_keep_reject_and_no_trial_in_request_order(self):
        kept = self.launch("保留", reject=["diagonal-first"])
        failed = self.launch("拒绝", "U1.3/R3.1", reject=fixtures.NAMES)
        empty = self.launch("无候选", "C3.2/U1.1")
        result = self.report(kept, failed, empty)
        self.assertEqual(result["reviewed"], 3)
        self.assertEqual(result["decisions"], ["keep", "reject", "no-trial"])
        raw = payload(self.html.read_text("utf-8"))
        self.assertNotIn(self.sample.source.name, raw)
        self.assertNotIn(self.sample.root.name, raw)
        cases = json.loads(raw)
        self.assertEqual([c["decision"] for c in cases], result["decisions"])
        self.assertEqual([c["name"] for c in cases], [kept.name, failed.name, empty.name])
        keep, reject, skipped = cases
        self.assertEqual(keep["snapshot"], trial.digest((kept/"baseline.json").read_bytes()))
        self.assertEqual(keep["plan"], trial.digest((kept/"plan.json").read_bytes()))
        first, last = keep["branches"]
        self.assertEqual((first["status"], first["selected"]), ("rejected", False))
        self.assertEqual((last["name"], last["status"], last["selected"]), ("diagonal-last", "verified", True))
        self.assertLess(last["path"], keep["measured"]["lengthMm"])
        self.assertEqual(len(reject["branches"]), 2)
        for branch in reject["branches"]:
            self.assertEqual((branch["status"], branch["selected"], branch["ratlines"]), ("rejected", False, 1))
            self.assertEqual(branch["crossings"][0]["net"], "TIME")
            self.assertEqual(branch["confirmed"], [])
        self.assertEqual(skipped["branches"], [])
        self.assertTrue(skipped["reason"])

    def test_drc_position_confirms_only_the_matching_proposal(self):
        edit = fixtures.LocalClient.edit
        issue = dict(obj1Type="Track", obj2Type="Track", layerIds=[1],
                     position=dict(x=584.6585, y=163.6196), errorType="Clearance")

        def fail_check(client, current, plan, proposal):
            result = edit(client, current, plan, proposal)
            result["after"].update(state="failed", failedItems=1, totalCount=1, ratlines=0, violations=[issue])
            return result

        with patch.object(fixtures.LocalClient, "edit", fail_check):
            failed = self.launch("DRC", "U1.3/R3.1", reject=fixtures.NAMES)
        self.report(failed)
        case, = json.loads(payload(self.html.read_text("utf-8")))
        first, last = case["branches"]
        point, = first["confirmed"]
        self.assertEqual((point["net"], point["issue"], point["layer"]), ("TIME", "Clearance", 1))
        self.assertEqual(last["confirmed"], [])

    def test_tampered_second_receipt_prevents_partial_report(self):
        valid = self.launch("valid", "C3.2/U1.1")
        altered = self.launch("altered")
        receipt = altered/"trial.json"
        row = trial.decode(receipt.read_bytes())
        row["selectedProject"] = row["attempts"][1]["project"]
        receipt.write_bytes(trial.encoded(row))
        self.assertIn("recommendation", self.report(valid, altered, rc=2)["error"])
        self.assertFalse(self.html.exists())

    def test_duplicate_input_and_existing_output_are_rejected(self):
        root = self.launch("single")
        self.assertIn("once", self.report(root, root/"baseline"/"..", rc=2)["error"])
        self.assertFalse(self.html.exists())
        self.html.write_bytes(b"preserve me")
        self.report(root, rc=2)
        self.assertEqual(self.html.read_bytes(), b"preserve me")


class ReviewEvidence(unittest.TestCase):
    def test_script_escaping_round_trips_embedded_text(self):
        cases = [{"reason": '试验</script><script>alert("unsafe")</script>&'}]
        raw = payload(render_review(cases))
        self.assertNotRegex(raw, "[<>&]")
        self.assertEqual(json.loads(raw), cases)

    def test_only_matching_track_to_track_positions_on_an_integer_layer_confirm(self):
        hit = dict(net="TIME", layer=1, existing=7, pointMm=[.0254, 2.54])
        issue = dict(obj1Type="Track", obj2Type="Track", position=dict(x=1, y=100),
                     layerIds=[2, 1], errorType="Clearance")

        def matches(**changes):
            after = dict(violations=[dict(issue, **changes)])
            return confirmed_points(dict(crossings=[hit]), dict(checks=dict(after=after)))

        self.assertEqual(matches(), [dict(hit, issue="Clearance")])
        for layers in ([2], [True], [1.0], ["1"], [1, False], [], None, "1"):
            with self.subTest(layers=layers):
                self.assertEqual(matches(layerIds=layers), [])
        for change in (dict(obj1Type="Pad"), dict(obj2Type="Via"), dict(position=None),
                       dict(position=dict(x=1, y=101)), dict(position=dict(x=2, y=100)),
                       dict(position=dict(x=True, y=100)), dict(position=dict(x=1, y="100"))):
            with self.subTest(change=change):
                self.assertEqual(matches(**change), [])


if __name__ == "__main__":
    unittest.main()

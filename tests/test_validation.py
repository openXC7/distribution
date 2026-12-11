"""Tests for scripts/validation.py: VALIDATION.json, its verdict and its revisions.

The regression reports are real ones (tests/data/validation/):

- l2-upstream-2026-12-11-linux-x86-64.json: the linux report of the upstream
  nightly of 2026-12-11 (run 48840462474). demo-genesys2 broke an
  expectation (FAIL), and 34 tests count about half the LUTs (a change of the
  count in nextpnr), which the suite's tolerances do not flag.
- l2-yosys-2026-10-16-linux-x86-64.json: the regression suite (all but the
  constant test) run on the linux package of the 2026-12-11 release with the
  YosysHQ suite of 2026-10-16 instead of the reference one: lutram loses
  7.2 % of fmax and congestion-local 3.5 %, nothing else moves.

They are judged against the linux baseline of fb7889b, the one they were run
against (baseline-linux-x86-64-fb7889b.json).
"""

import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "validation.py"
DATA = REPO / "tests" / "data" / "validation"

_spec = importlib.util.spec_from_file_location("validation", SCRIPT)
validation = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(validation)

BASELINE = json.loads((DATA / "baseline-linux-x86-64-fb7889b.json").read_text())


def report(name):
    return json.loads((DATA / name).read_text())


def record(platform, **checks):
    return {"platform": platform,
            "checks": {name: {"result": result, "summary": name}
                       for name, result in checks.items()}}


def passing(platform):
    return record(platform, **{"l1": "pass", "e2e": "pass", "l2-state": "pass", "l2-drift": "pass"})


class L2Checks(unittest.TestCase):
    def test_a_broken_expectation_is_a_state_fail(self):
        state, drift = validation.l2_checks(report("l2-upstream-2026-12-11-linux-x86-64.json"), BASELINE)
        self.assertEqual(state["result"], "fail")
        self.assertIn("1 of 119 runs broke: demo-genesys2/xc7k325tffg900", state["summary"])
        self.assertIn("IBUFDS_BANK_GLUE", state["summary"])
        # half the LUTs is not within the suite's tolerances for the better:
        # the record says so instead of passing it in silence
        self.assertEqual(drift["result"], "warn")
        self.assertIn("much better", drift["summary"])

    def test_an_older_yosys_drifts_within_the_wide_bounds(self):
        state, drift = validation.l2_checks(report("l2-yosys-2026-10-16-linux-x86-64.json"), BASELINE)
        self.assertEqual(state, {"result": "pass", "summary": "43 runs held their expectations"})
        self.assertEqual(drift["result"], "warn")
        self.assertTrue(drift["summary"].startswith("2 beyond tolerance"))
        self.assertIn("599.1611938476562 -> 555.8643798828125 (-7.2%, worse)", drift["summary"])

    def test_the_env_note_alone_is_no_drift(self):
        entry = {"test": "carry64", "part": "xc7a35tcpg236", "status": "WARN",
                 "metrics": BASELINE["carry64"]["xc7a35tcpg236"],
                 "notes": [validation.ENV_NOTE], "findings": []}
        state, drift = validation.l2_checks({"results": [entry]}, BASELINE)
        self.assertEqual((state["result"], drift["result"]), ("pass", "pass"))

    def test_beyond_the_wide_bounds_is_a_drift_fail(self):
        metrics = dict(BASELINE["carry64"]["xc7a35tcpg236"])
        metrics["luts"] = round(metrics["luts"] * 1.5)
        entry = {"test": "carry64", "part": "xc7a35tcpg236", "status": "DRIFT", "metrics": metrics,
                 "notes": ["luts: worse"], "findings": []}
        _, drift = validation.l2_checks({"results": [entry]}, BASELINE)
        self.assertEqual(drift["result"], "fail")
        self.assertIn("carry64/xc7a35tcpg236 luts", drift["summary"])

    def test_no_report_is_a_state_fail(self):
        with tempfile.TemporaryDirectory() as scratch:
            out = validation.platform_record("linux-x86-64", ["l1=success"], [],
                                             Path(scratch) / "none.json")
        self.assertEqual(out["checks"]["l2-state"]["result"], "fail")
        self.assertEqual(out["checks"]["l2-drift"]["result"], "not-validated")


class Compose(unittest.TestCase):
    def compose(self, *records):
        return validation.compose("2026-12-20", "2026-12-20", "https://run", list(records),
                                  checked_at="2026-12-20T10:00:00Z")

    def test_everything_passing_is_pass(self):
        doc = self.compose(*(passing(p) for p in validation.PLATFORMS),
                           record("windows-amd64", **{"windows-native": "pass"}))
        self.assertEqual(doc["verdict"], "pass")
        self.assertEqual(list(doc["checks"]["windows-amd64"]),
                         ["l1", "e2e", "l2-state", "l2-drift", "windows-native"])
        self.assertEqual((doc["schema"], doc["revisions"]), (1, []))

    def test_a_platform_not_validated_is_warn(self):
        win = record("windows-amd64", **{"l1": "pass", "e2e": "not-validated",
                                         "l2-state": "pass", "l2-drift": "pass"})
        doc = self.compose(passing("linux-x86-64"), passing("darwin-arm64"), win)
        self.assertEqual(doc["verdict"], "warn")
        self.assertTrue(doc["reason"].startswith("windows-amd64 e2e"))

    def test_any_fail_is_fail_and_names_it(self):
        bad = record("darwin-arm64", **{"l1": "fail", "e2e": "pass", "l2-state": "pass", "l2-drift": "warn"})
        doc = self.compose(passing("linux-x86-64"), bad, passing("windows-amd64"))
        self.assertEqual(doc["verdict"], "fail")
        self.assertTrue(doc["reason"].startswith("darwin-arm64 l1"))

    def test_a_missing_platform_record_is_not_validated(self):
        doc = self.compose(passing("linux-x86-64"), passing("darwin-arm64"))
        self.assertEqual(doc["checks"]["windows-amd64"]["l1"]["result"], "not-validated")
        self.assertEqual(doc["verdict"], "warn")

    def test_field_names_say_nothing_of_this_toolchain(self):
        doc = self.compose(*(passing(p) for p in validation.PLATFORMS))
        self.assertEqual(set(doc), {"schema", "release-tag", "yosys-release-tag", "verdict", "reason",
                                    "checks", "run", "checked-at", "revisions"})


class Revise(unittest.TestCase):
    def doc(self, verdict="pass"):
        return {"schema": 1, "release-tag": "2026-12-20", "yosys-release-tag": "2026-12-20",
                "verdict": verdict, "reason": "every check passed", "checks": {}, "run": "r",
                "checked-at": "t", "revisions": []}

    def test_lowering_appends_the_revision(self):
        once = validation.revise(self.doc(), "warn", "slow on the board", "maint", "2026-12-21T00:00:00Z")
        twice = validation.revise(once, "fail", "wrong bitstream on a Basys3", "maint2", "2026-12-22T00:00:00Z")
        self.assertEqual(twice["verdict"], "fail")
        self.assertEqual(twice["reason"], "wrong bitstream on a Basys3")
        self.assertEqual([r["verdict"] for r in twice["revisions"]], ["warn", "fail"])
        self.assertEqual(twice["revisions"][1], {"date": "2026-12-22T00:00:00Z", "verdict": "fail",
                                                 "reason": "wrong bitstream on a Basys3", "by": "maint2"})

    def test_a_verdict_is_never_raised_nor_repeated(self):
        for current, new in (("warn", "pass"), ("fail", "warn"), ("warn", "warn")):
            with self.assertRaises(ValueError):
                validation.revise(self.doc(current), new, "x", "y")

    def test_a_revision_needs_a_reason_and_who(self):
        with self.assertRaises(ValueError):
            validation.revise(self.doc(), "fail", " ", "y")

    def test_headline_title_and_text(self):
        doc = validation.revise(self.doc("warn"), "fail", "broken on boards", "m", "2026-12-22T00:00:00Z")
        self.assertEqual(validation.title(doc), "2026-12-20 (validation: fail)")
        self.assertEqual(validation.title(self.doc("warn")), "2026-12-20")
        line = validation.headline(doc)
        self.assertTrue(line.startswith("**Validation: fail**, lowered on 2026-12-22 — broken on boards"))
        old = validation.headline(self.doc("warn")) + "\n\nopenXC7 toolchain\n"
        self.assertEqual(validation.rebody(doc, old), line + "\n\nopenXC7 toolchain\n")
        self.assertEqual(validation.rebody(doc, "no headline\n"), line + "\nno headline\n")


class Cli(unittest.TestCase):
    def test_platform_compose_revise(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            for platform in validation.PLATFORMS:
                out = io.StringIO()
                with redirect_stdout(out):
                    validation.main(["platform", "--platform", platform, "--result", "l1=success",
                                     "--result", "e2e=success",
                                     "--l2-report", str(DATA / "l2-upstream-2026-12-11-linux-x86-64.json")])
                (root / f"v-{platform}.json").write_text(out.getvalue())
            out = io.StringIO()
            with redirect_stdout(out):
                validation.main(["compose", "--release-tag", "2026-12-11", "--yosys-release-tag",
                                 "2026-12-11", "--run", "https://run",
                                 *[str(p) for p in sorted(root.glob("v-*.json"))]])
            doc = json.loads(out.getvalue())
            self.assertEqual(doc["verdict"], "fail")
            (root / "V.json").write_text(out.getvalue())
            with self.assertRaises(SystemExit):
                validation.main(["revise", str(root / "V.json"), "--verdict", "warn",
                                 "--reason", "x", "--by", "y"])


if __name__ == "__main__":
    unittest.main()

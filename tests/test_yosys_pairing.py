"""Tests for scripts/yosys-pairing.py: what a run of the dated line builds.

Every case replays answers recorded from the GitHub API on 2026-12-11
(tests/data/pairing/<case>/, written by `yosys-pairing.py choose --record`,
reduced to the fields the script reads) at the time the case names: what
the script would have decided then, with what YosysHQ and this repository
had published by that time. The jobs of the failed runs (failed-twice,
no-machine) were recorded on 2026-12-29.
"""

import importlib.util
import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "yosys-pairing.py"
DATA = REPO / "tests" / "data" / "pairing"

_spec = importlib.util.spec_from_file_location("yosys_pairing", SCRIPT)
pairing = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pairing)

MAIN = "refs/heads/main"


def run(case, now, event="schedule", ref=MAIN, date=None, workflow="build-pre-release.yaml"):
    api = pairing.Api(replay=DATA / case)
    return pairing.choose(api, "openXC7/distribution", workflow, pairing.parse_time(now),
                          event, ref, date)


class Choose(unittest.TestCase):
    def test_a_missing_suite_is_waited_for(self):
        # 2026-12-10 never got its windows-x64 suite; 1.2 h after it was
        # published linux and darwin were there.
        decision, reason = run("no-windows-wait", "2026-12-10T16:30:00Z")
        self.assertEqual(decision, {"build": "false", "date": "2026-12-10"})
        self.assertIn("no windows-x64 yet", reason)

    def test_after_the_wait_it_builds_and_that_platform_is_not_validated(self):
        decision, reason = run("no-windows-build", "2026-12-11T04:00:00Z")
        self.assertEqual(decision["build"], "true")
        self.assertEqual(decision["date"], "2026-12-10")
        self.assertEqual((decision["suite-linux-x64"], decision["suite-darwin-arm64"],
                          decision["suite-windows-x64"]), ("true", "true", "false"))
        self.assertIn("not validated on windows-x64", reason)
        # this repository had a 2026-12-10 of the line before the pairing
        # (a pre-release without VALIDATION.json): it is replaced
        self.assertIn("replaces the pre-release", reason)

    def test_a_release_with_two_suites_missing(self):
        decision, reason = run("two-missing", "2026-12-03T13:00:00Z")
        self.assertEqual(decision["date"], "2026-12-03")
        self.assertEqual(decision["build"], "true")
        self.assertEqual((decision["suite-linux-x64"], decision["suite-darwin-arm64"],
                          decision["suite-windows-x64"]), ("false", "true", "false"))
        self.assertIn("not validated on linux-x64, windows-x64", reason)

    def test_a_day_without_a_yosyshq_release_has_no_date_of_its_own(self):
        # YosysHQ published nothing on 2026-11-13: a run that day pairs with
        # the day before, and there is never an openXC7 2026-11-13.
        decision, _ = run("no-release", "2026-11-13T23:00:00Z")
        self.assertEqual((decision["build"], decision["date"]), ("true", "2026-11-12"))
        with self.assertRaises(SystemExit) as stop:
            run("no-release", "2026-11-13T23:00:00Z", event="workflow_dispatch", date="2026-11-13")
        self.assertIn("no release 2026-11-13", str(stop.exception))

    def test_a_date_already_published_is_left_alone(self):
        decision, reason = run("published", "2026-11-27T20:00:00Z")
        self.assertEqual(decision, {"build": "false", "date": "2026-11-27"})
        self.assertIn("already published here (stable)", reason)

    def test_a_date_that_failed_twice_is_not_retried(self):
        # The dated line has no red history of its own yet: the four red
        # nights of the upstream nightly (8 to 11 Dec, recorded) stand in for
        # the runs that failed on one D. D is 2026-12-10 as recorded, with
        # this repository's pre-release of that date before the pairing.
        api = pairing.Api(replay=DATA / "failed-twice")
        now = pairing.parse_time("2026-12-11T21:00:00Z")
        failed = pairing.failed_attempts(api, "openXC7/distribution", "build-upstream-nightly.yaml",
                                         pairing.parse_time("2026-12-08T00:00:00Z"), now)
        self.assertEqual(failed, [48840462474, 48594421871, 48324310528, 48064837317])
        at = pairing.parse_time("2026-12-11T04:00:00Z")
        release = pairing.suite_release(api, "2026-12-10", at)
        have = pairing.ours(api, "openXC7/distribution", "2026-12-10", at)
        self.assertEqual(have, "unpaired")
        decision, reason = pairing.decide(release, have, failed[:2], at, "schedule", MAIN)
        self.assertEqual(decision, {"build": "false", "date": "2026-12-10", "attempts": "2"})
        self.assertIn("already failed 2 times", reason)
        # one failure is retried
        decision, _ = pairing.decide(release, have, failed[:1], at, "schedule", MAIN)
        self.assertEqual(decision["build"], "true")

    def test_runs_after_now_do_not_count(self):
        api = pairing.Api(replay=DATA / "failed-twice")
        failed = pairing.failed_attempts(api, "openXC7/distribution", "build-upstream-nightly.yaml",
                                         pairing.parse_time("2026-12-08T00:00:00Z"),
                                         pairing.parse_time("2026-12-09T15:00:00Z"))
        # the 8 Dec run (12:56Z) and the 9 Dec one (14:28Z); not 10 or 11 Dec
        self.assertEqual(failed, [48324310528, 48064837317])

    def test_a_run_that_only_lacked_a_machine_is_not_a_failed_attempt(self):
        # The nightlies of 22, 23 and 25 Dec ended red because GitHub had no
        # macOS machine (22 and 23 Dec twice: each was relaunched once); in
        # the one of 29 Dec the chipdb job failed.
        api = pairing.Api(replay=DATA / "no-machine")
        since = pairing.parse_time("2026-12-22T00:00:00Z")

        def failed(now):
            return pairing.failed_attempts(api, "openXC7/distribution", "build-upstream-nightly.yaml",
                                           since, pairing.parse_time(now))
        self.assertEqual(failed("2026-12-26T00:00:00Z"), [])
        self.assertEqual(failed("2026-12-29T15:00:00Z"), [52489113293])
        # with two of them since D was published, D is still built
        at = pairing.parse_time("2026-12-11T04:00:00Z")
        release = pairing.suite_release(pairing.Api(replay=DATA / "failed-twice"), "2026-12-10", at)
        decision, _ = pairing.decide(release, None, failed("2026-12-24T00:00:00Z"), at, "schedule", MAIN)
        self.assertEqual((decision["build"], decision["attempts"]), ("true", "0"))

    def test_every_sign_of_a_missing_machine_is_needed(self):
        lacked = {"name": "darwin", "conclusion": "cancelled", "runner_id": 0, "steps": []}
        built = {"name": "linux", "conclusion": "success", "runner_id": 1000026095, "steps": ["Set up job"]}
        self.assertTrue(pairing.only_no_runner([built, lacked]))
        self.assertFalse(pairing.only_no_runner([built]))
        for other in ({"conclusion": "failure"}, {"conclusion": None}, {"steps": ["Set up job"]},
                      {"runner_id": 1000026163}, {"runner_id": None}):
            self.assertFalse(pairing.only_no_runner([built, {**lacked, **other}]), other)

    def test_a_dispatch_always_builds_and_a_branch_never_publishes(self):
        decision, reason = run("published", "2026-11-27T20:00:00Z", event="workflow_dispatch",
                               ref="refs/heads/feat/x")
        self.assertEqual((decision["build"], decision["date"]), ("true", "2026-11-27"))
        self.assertIn("nothing is published", reason)
        decision, reason = run("published", "2026-11-27T20:00:00Z", event="schedule",
                               ref="refs/heads/feat/x")
        self.assertEqual(decision["build"], "false")

    def test_the_newest_today(self):
        decision, reason = run("newest", "2026-12-11T23:00:00Z")
        self.assertEqual((decision["build"], decision["date"]), ("true", "2026-12-11"))
        self.assertEqual(decision["published"], "2026-12-11T16:13:22Z")


class Cli(unittest.TestCase):
    def test_output_is_key_value(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            pairing.main(["choose", "--replay", str(DATA / "two-missing"), "--now",
                          "2026-12-03T13:00:00Z", "--event", "schedule", "--ref", MAIN,
                          "--repo", "openXC7/distribution"])
        lines = dict(line.split("=", 1) for line in out.getvalue().splitlines())
        self.assertEqual(lines["build"], "true")
        self.assertEqual(lines["date"], "2026-12-03")
        self.assertIn("building 2026-12-03", err.getvalue())


if __name__ == "__main__":
    unittest.main()

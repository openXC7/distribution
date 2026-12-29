"""Tests for scripts/relaunch-macos.py: which run it runs again.

tests/data/relaunch/attempts.json holds real answers of the GitHub API,
recorded on 2026-12-29 and reduced to the fields the script reads: every
attempt of eight runs of 22 to 29 December in which macOS got no machine
(52522328301 was still building Windows), a run cancelled by hand
(51831268747) and a nightly whose chipdb job failed (52489113293). `log` is
the line of the first job that names the release. The cases that did not
happen are made from those.
"""

import copy
import importlib.util
import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import yaml

REPO = Path(__file__).resolve().parent.parent
WORKFLOWS = REPO / ".github" / "workflows"
ATTEMPTS = json.loads((REPO / "tests/data/relaunch/attempts.json").read_text())

_spec = importlib.util.spec_from_file_location("relaunch_macos", REPO / "scripts" / "relaunch-macos.py")
relaunch = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(relaunch)

NIGHTLY = "build-upstream-nightly.yaml"
PAGE = 2


def attempt(run_id, number=1, status="completed"):
    """A copy of one recorded attempt."""
    return copy.deepcopy(next(a for a in ATTEMPTS if a["run"]["id"] == run_id
                              and a["run"]["run_attempt"] == number and a["run"]["status"] == status))


def job(recorded, name):
    return next(j for j in recorded["jobs"] if j["name"].startswith(name))


class Api:
    """Answers as the API would with these runs, PAGE to a page."""

    def __init__(self, attempts, head, releases):
        self.attempts, self.head, self.releases = attempts, head, releases

    def get(self, path):
        if "/actions/workflows/" in path:
            path, _, start = path.partition("#")
            start = int(start or 0)
            after = f"{path}#{start + PAGE}" if start + PAGE < len(self.attempts) else None
            return 200, {"workflow_runs": [a["run"] for a in self.attempts[start:start + PAGE]]}, after
        if "/actions/runs/" in path:
            return 200, {"jobs": next(a["jobs"] for a in self.attempts if f"/{a['run']['id']}/" in path)}, None
        if path.endswith("/git/ref/heads/main"):
            return 200, {"object": {"sha": self.head}}, None
        tag = path.rpartition("/releases/tags/")[2]
        return (200, self.releases[tag], None) if tag in self.releases else (404, None, None)


def decide(*attempts, head=None, releases=(), hours=1):
    """The decision `hours` after the first attempt given was over."""
    first = attempts[0]
    now = relaunch.pairing.parse_time(first["run"]["updated_at"]) + relaunch.dt.timedelta(hours=hours)
    logs = {a["jobs"][i]["id"]: a["log"] for a in attempts for i in range(len(a["jobs"]))}
    api = Api(attempts, head or first["run"]["head_sha"], dict(releases))
    return relaunch.decide(api, "openXC7/distribution", first["workflow"], now, lambda _, job_id: logs[job_id])


class RecordedRuns(unittest.TestCase):
    def test_what_it_does_after_each_attempt(self):
        done = {}
        for recorded in ATTEMPTS:
            run = recorded["run"]
            done[run["id"], run["run_attempt"], run["status"]] = decide(copy.deepcopy(recorded))[0]
        self.assertEqual(done, {
            (51012414250, 1, "completed"): 51012414250,
            (51012414250, 2, "completed"): 51012414250,
            (51287079200, 1, "completed"): 51287079200,
            (51287079200, 2, "completed"): 51287079200,
            (51545704777, 1, "completed"): 51545704777,
            (51545704777, 2, "completed"): None,         # macOS got a machine
            (51757366553, 1, "completed"): 51757366553,
            (52519846589, 1, "completed"): None,         # a branch
            (52519846589, 2, "completed"): None,
            (52519851573, 1, "completed"): None,
            (52522328301, 1, "in_progress"): None,       # Linux and Windows still building
            (51778728197, 1, "completed"): 51778728197,
            (51831268747, 1, "completed"): None,         # cancelled by hand
            (52489113293, 1, "completed"): None,         # the chipdb job failed
        })

    def test_the_reason_names_the_release_and_the_attempt(self):
        self.assertEqual(decide(attempt(51012414250, 2))[1],
                         "run 51012414250 had no machine for upstream-2026-12-22: attempt 3")


class LeftAlone(unittest.TestCase):
    def setUp(self):
        self.run = attempt(51757366553)
        self.assertEqual(decide(self.run)[0], 51757366553)

    def left_alone(self, why, *attempts, **options):
        run_id, reason = decide(*attempts, **options)
        self.assertIsNone(run_id)
        self.assertIn(why, reason)

    def test_another_run_of_the_workflow_running_or_waiting(self):
        for status in ("in_progress", "queued", "pending", "waiting", "requested"):
            other = attempt(52519846589)         # on a branch: the group is the same
            other["run"].update(status=status, conclusion=None)
            self.left_alone(f"is {status}", self.run, other)

    def test_an_older_run_relaunched_by_hand_on_another_page(self):
        older = [attempt(i) for i in (51545704777, 51287079200, 51012414250)]
        older[-1]["run"].update(status="in_progress", conclusion=None)
        self.left_alone("51012414250 is in_progress", self.run, *older)

    def test_main_has_moved(self):
        self.left_alone("main is at 0c853905", self.run, head="0c8539051c52c9aabc6305b3dc14c16fcd0d130c")

    def test_a_newer_run_on_main(self):
        newer = attempt(51545704777, 2)
        newer["run"]["created_at"] = "2026-12-25T11:00:00Z"
        self.left_alone("ended success", self.run, newer)

    def test_a_newer_run_on_a_branch_changes_nothing(self):
        newer = attempt(52519846589)
        self.assertEqual(decide(self.run, newer)[0], 51757366553)

    def test_its_release_exists(self):
        release = {"prerelease": True, "published_at": "2026-12-25T10:30:00Z", "assets": []}
        self.left_alone("already published", self.run, releases={"upstream-2026-12-25": release})
        self.assertEqual(decide(self.run, releases={"upstream-2026-12-24": release})[0], 51757366553)

    def test_too_many_attempts(self):
        self.run["run"]["run_attempt"] = relaunch.MAX_ATTEMPTS - 1
        self.assertEqual(decide(self.run)[0], 51757366553)
        self.run["run"]["run_attempt"] = relaunch.MAX_ATTEMPTS
        self.left_alone("has had 12 attempts", self.run)

    def test_too_old(self):
        # created at 08:44, over at 10:27
        self.assertEqual(decide(self.run, hours=22)[0], 51757366553)
        self.left_alone("more than 24 h old", self.run, hours=22.5)

    def test_macos_failed_for_real(self):
        darwin = job(self.run, "darwin")
        darwin.update(job(attempt(51545704777, 2), "darwin"), conclusion="failure")
        self.left_alone("another reason", self.run)

    def test_macos_cancelled_by_hand(self):
        # the darwin job of the run cancelled on 25 December: it has steps
        cancelled = job(attempt(51831268747), "darwin")
        self.assertEqual((cancelled["conclusion"], len(cancelled["steps"])), ("cancelled", 24))
        job(self.run, "darwin").update(cancelled)
        self.left_alone("another reason", self.run)

    def test_the_run_cancelled_while_macos_waited(self):
        self.run["run"]["conclusion"] = "cancelled"
        self.left_alone("ended cancelled", self.run)

    def test_windows_failed_too(self):
        job(self.run, "windows")["conclusion"] = "failure"
        self.left_alone("another reason", self.run)

    def test_the_release_is_not_known(self):
        self.run["log"] = "resolve\tUNKNOWN STEP\t2026-12-25T08:44:20.5183711Z   just-check: true"
        self.left_alone("does not say which release", self.run)


class Cli(unittest.TestCase):
    def run_main(self, *argv):
        out = io.StringIO()
        with mock.patch.object(relaunch, "decide", return_value=(7, "run 7 had no machine")), \
             mock.patch.object(relaunch.subprocess, "run") as gh, redirect_stdout(out):
            gh.return_value.returncode = 0
            relaunch.main(["--repo", "o/r", *argv])
        return [call.args[0] for call in gh.call_args_list], out.getvalue()

    def test_dry_run_only_says_it(self):
        calls, out = self.run_main("--dry-run")
        self.assertEqual(calls, [])
        self.assertIn("would relaunch: run 7 had no machine", out)

    def test_it_reruns_the_failed_jobs_only(self):
        calls, _ = self.run_main()
        self.assertEqual(calls, [["gh", "run", "rerun", "7", "--failed", "--repo", "o/r"]] * 2)


class Workflow(unittest.TestCase):
    def test_permissions_and_dry_run(self):
        workflow = yaml.load((WORKFLOWS / "relaunch-macos.yaml").read_text(), Loader=yaml.BaseLoader)
        self.assertEqual(workflow["permissions"], {"actions": "write", "contents": "read"})
        self.assertEqual(set(workflow["on"]), {"schedule", "workflow_dispatch"})
        self.assertIn("${{ inputs.dry-run && '--dry-run' || '' }}",
                      workflow["jobs"]["relaunch"]["steps"][-1]["run"])

    def test_the_first_job_names_the_release_in_its_log(self):
        # RELEASE_TAG reads the input of this action
        for name, first in relaunch.WORKFLOWS.items():
            steps = yaml.safe_load((WORKFLOWS / name).read_text())["jobs"][first]["steps"]
            checks = [s for s in steps if "ensure-no-conflicting-release" in s.get("uses", "")]
            self.assertEqual([set(s["with"]) for s in checks], [{"release-tag", "just-check"}], name)


if __name__ == "__main__":
    unittest.main()

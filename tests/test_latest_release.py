"""Which dated release is latest, and the two steps that move it.

A pass is published as a release by build-pre-release itself and becomes
latest when it is the newest pass; a warn or a fail stays a pre-release;
lowering the latest release moves latest to the newest other pass first.
scripts/latest-release.py decides, from the VALIDATION.json each release
publishes.

The workflow steps are run as the files have them, with bash, against a
fake `gh` that keeps the releases of a repository and refuses what GitHub
refuses (a pre-release cannot be latest), plus one rule of this
repository: the latest release never becomes a pre-release (latest moves
first). Nothing here talks to GitHub.
"""

import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "latest-release.py"
WORKFLOWS = REPO / ".github" / "workflows"

_spec = importlib.util.spec_from_file_location("latest_release", SCRIPT)
latest_release = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(latest_release)


def record(tag, verdict, revisions=()):
    return {"schema": 1, "release-tag": tag, "yosys-release-tag": tag, "verdict": verdict,
            "reason": f"{verdict} reason", "checks": {}, "run": "https://example.invalid/run",
            "checked-at": f"{tag}T12:00:00Z", "revisions": list(revisions)}


def state(latest, **verdicts):
    """A repository: the dated releases before the pairing (no
    VALIDATION.json; 2026-11-27 stable, 2026-12-12 a pre-release), an
    upstream build, and one paired release per keyword (d1213="pass" is
    2026-12-13 with the verdict pass; a pass is a release, the rest
    pre-releases)."""
    releases = {
        "2026-11-27": {"prerelease": False, "validation": None},
        "2026-12-12": {"prerelease": True, "validation": None},
        "upstream-2026-12-13": {"prerelease": True, "validation": None},
    }
    for key, verdict in verdicts.items():
        tag = f"2026-{key[1:3]}-{key[3:5]}"
        releases[tag] = {"prerelease": verdict != "pass", "validation": record(tag, verdict)}
    for release in releases.values():
        release.update(draft=False, title=None, body="**Validation: pass** — line one\nrest\n")
    return {"latest": latest, "releases": releases}


class Fake:
    """The decision's view of a repository, in memory."""

    def __init__(self, repo_state):
        self.state = repo_state

    def paired(self):
        return sorted((tag for tag, r in self.state["releases"].items()
                       if latest_release.DATED.fullmatch(tag) and r["validation"]), reverse=True)

    def latest(self):
        return self.state["latest"]

    def verdict(self, tag):
        return self.state["releases"][tag]["validation"]["verdict"]


class Built(unittest.TestCase):
    def built(self, date, repo_state):
        return latest_release.built(Fake(repo_state), date)[0]

    def test_a_new_pass_becomes_latest(self):
        self.assertTrue(self.built("2026-12-14", state("2026-12-13", d1213="pass", d1214="pass")))

    def test_the_first_pass_after_a_release_before_the_pairing(self):
        self.assertTrue(self.built("2026-12-13", state("2026-11-27", d1213="pass")))

    def test_warn_and_fail_are_never_latest(self):
        for verdict in ("warn", "fail"):
            self.assertFalse(self.built("2026-12-14", state("2026-12-13", d1213="pass", d1214=verdict)))

    def test_a_rebuilt_older_date_does_not_move_latest_back(self):
        repo = state("2026-12-14", d1213="pass", d1214="pass")
        self.assertFalse(self.built("2026-12-13", repo))

    def test_nor_past_a_warn_a_maintainer_made_latest(self):
        self.assertFalse(self.built("2026-12-13", state("2026-12-14", d1213="pass", d1214="warn")))

    def test_a_newer_pass_wins_over_a_rebuilt_date(self):
        # latest moved back by hand to 2026-12-13, 2026-12-15 is a newer pass
        repo = state("2026-12-13", d1213="pass", d1214="pass", d1215="pass")
        self.assertFalse(self.built("2026-12-14", repo))

    def test_no_pass_at_all(self):
        self.assertFalse(self.built("2026-12-14", state("2026-11-27", d1213="warn", d1214="fail")))


class Lowering(unittest.TestCase):
    def lowering(self, tag, repo_state):
        return latest_release.lowering(Fake(repo_state), tag)[0]

    def test_the_latest_moves_to_the_newest_other_pass(self):
        repo = state("2026-12-15", d1213="pass", d1214="warn", d1215="pass")
        self.assertEqual(self.lowering("2026-12-15", repo), "2026-12-13")

    def test_another_date_leaves_latest_alone(self):
        repo = state("2026-12-15", d1213="pass", d1215="pass")
        self.assertIsNone(self.lowering("2026-12-13", repo))

    def test_no_other_pass_is_refused(self):
        # the releases before the pairing and the upstream line are no candidates
        repo = state("2026-12-13", d1213="pass", d1214="fail")
        with self.assertRaises(SystemExit) as refused:
            self.lowering("2026-12-13", repo)
        self.assertIn("move latest to another release by hand first", str(refused.exception))


# A fake `gh`: the repository lives in $FAKE_STATE (state() above); every
# call is appended to $FAKE_CALLS. It answers the calls the script and the
# steps make, and fails on any other.
FAKE_GH = r'''
import json, os, subprocess, sys
path = os.environ["FAKE_STATE"]
repo = json.load(open(path))
args = sys.argv[1:]
with open(os.environ["FAKE_CALLS"], "a") as calls:
    calls.write(json.dumps(args) + "\n")

def opt(name, default=None):
    for i, a in enumerate(args):
        if a == name:
            return args[i + 1]
        if a.startswith(name + "="):
            return a.split("=", 1)[1]
    return default

def fail(message):
    sys.stderr.write(message + "\n")
    sys.exit(1)

def save():
    json.dump(repo, open(path, "w"))

releases = repo["releases"]
if args[:2] == ["api", "--paginate"]:
    listing = [{"tag_name": t, "draft": r["draft"], "prerelease": r["prerelease"],
                "assets": [{"name": n} for n in ["SHA256SUMS"] + (["VALIDATION.json"] if r["validation"] else [])]}
               for t, r in reversed(list(releases.items()))]
    for i in range(0, len(listing), 2):   # in pages, as the API gives them
        out = subprocess.run(["jq", "-r", opt("--jq")], input=json.dumps(listing[i:i + 2]),
                             capture_output=True, text=True, check=True).stdout
        sys.stdout.write(out)
elif args[0] == "api" and args[1].endswith("/releases/latest"):
    if not repo["latest"]:
        fail("gh: Not Found (HTTP 404)")
    print(repo["latest"])
elif args[:2] == ["release", "download"]:
    found = releases.get(args[2])
    if not found or not found["validation"]:
        fail("no assets match the file pattern")
    text = json.dumps(found["validation"])
    if opt("--output") == "-":
        sys.stdout.write(text)
    else:
        os.makedirs(opt("--dir"), exist_ok=True)
        open(os.path.join(opt("--dir"), "VALIDATION.json"), "w").write(text)
elif args[:2] == ["release", "view"]:
    print(releases[args[2]]["body"], end="")
elif args[:2] == ["release", "upload"]:
    releases[args[2]]["validation"] = json.load(open(args[3]))
    save()
elif args[:2] == ["release", "edit"]:
    tag, release = args[2], releases[args[2]]
    if opt("--prerelease") is not None:
        becomes = opt("--prerelease") == "true"
        if becomes and repo["latest"] == tag:
            fail("this repository: the latest release never becomes a pre-release")
        release["prerelease"] = becomes
    if opt("--latest") == "true":
        if release["prerelease"]:
            fail("HTTP 422: a pre-release cannot be the latest release")
        repo["latest"] = tag
    if opt("--title"):
        release["title"] = opt("--title")
    if opt("--notes-file"):
        release["body"] = open(opt("--notes-file")).read()
    save()
else:
    fail("fake gh: unexpected call " + " ".join(args))
'''

STUB_ASSET_CHECK = """#!/usr/bin/env bash
echo "$*" >> "$ASSET_CHECKS"
exit "${ASSET_CHECK_RC:-0}"
"""


def step(workflow, job, name):
    doc = yaml.load((WORKFLOWS / workflow).read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    return next(s for s in doc["jobs"][job]["steps"] if s.get("name") == name)


PUBLISH = ("build-pre-release.yaml", "pre-release",
           "Publish a pass as a release, and as latest when it is the newest")
LOWER = ("revise-validation.yaml", "revise", "Lower the verdict")


class Steps(unittest.TestCase):
    """The run script of a step, under bash -e (GitHub's default shell),
    in a directory laid out as the job has it."""

    def setUp(self):
        if shutil.which("jq") is None:
            self.skipTest("needs jq, as gh --jq has on the runner")
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        bin_dir, scripts = self.root / "bin", self.root / "work" / "scripts"
        bin_dir.mkdir()
        scripts.mkdir(parents=True)
        self.write(bin_dir / "gh", f"#!{sys.executable}\n" + FAKE_GH)
        self.write(bin_dir / "sleep", "#!/bin/sh\n")
        (bin_dir / "python3").symlink_to(sys.executable)
        for name in ("validation.py", "latest-release.py"):
            (scripts / name).symlink_to(REPO / "scripts" / name)
        self.write(scripts / "asset-check.sh", STUB_ASSET_CHECK)
        self.env = {
            "PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(self.root),
            "FAKE_STATE": str(self.root / "state.json"), "FAKE_CALLS": str(self.root / "calls.jsonl"),
            "ASSET_CHECKS": str(self.root / "asset-checks.txt"),
            "GITHUB_STEP_SUMMARY": str(self.root / "summary.md"),
            "GITHUB_REPOSITORY": "openXC7/distribution", "GITHUB_WORKFLOW": "build-pre-release",
            "GH_TOKEN": "fake", "PYTHONDONTWRITEBYTECODE": "1"}

    @staticmethod
    def write(path, text):
        path.write_text(text, encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IEXEC)

    def run_step(self, where, repo_state, env, local_validation=None):
        (self.root / "state.json").write_text(json.dumps(repo_state))
        if local_validation is not None:
            (self.root / "work" / "VALIDATION.json").write_text(json.dumps(local_validation))
        result = subprocess.run(["bash", "-e", "-c", step(*where)["run"]], cwd=self.root / "work",
                                env={**self.env, **env}, capture_output=True, text=True, check=False)
        after = json.loads((self.root / "state.json").read_text())
        calls_file = self.root / "calls.jsonl"
        calls = [json.loads(line) for line in calls_file.read_text().splitlines()] if calls_file.exists() else []
        writes = [c for c in calls if c[:2] in (["release", "edit"], ["release", "upload"])]
        return result, after, writes

    def checks(self):
        path = self.root / "asset-checks.txt"
        return path.read_text().splitlines() if path.exists() else []

    # build-pre-release, after the release D was created as a pre-release

    def publish(self, date, repo_state, rc=0):
        return self.run_step(PUBLISH, repo_state, {"DATE": date, "ASSET_CHECK_RC": str(rc)},
                             repo_state["releases"][date]["validation"])

    def test_a_pass_is_published_and_made_latest(self):
        repo = state("2026-12-13", d1213="pass", d1214="pass")
        repo["releases"]["2026-12-14"]["prerelease"] = True    # as create-pre-release left it
        result, after, writes = self.publish("2026-12-14", repo)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.checks(), ["2026-12-14 --full"])
        self.assertEqual(writes, [["release", "edit", "2026-12-14", "--repo", "openXC7/distribution",
                                   "--prerelease=false", "--latest=true"]])
        self.assertEqual(after["latest"], "2026-12-14")
        self.assertFalse(after["releases"]["2026-12-14"]["prerelease"])

    def test_warn_and_fail_change_nothing(self):
        for verdict in ("warn", "fail"):
            repo = state("2026-12-13", d1213="pass", d1214=verdict)
            result, after, writes = self.publish("2026-12-14", repo)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(writes, [])
            self.assertEqual(self.checks(), [])
            self.assertEqual(after, repo)
            self.assertIn(f"pre-release (verdict {verdict}, not latest)",
                          (self.root / "summary.md").read_text())

    def test_a_rebuilt_older_pass_is_a_release_but_not_latest(self):
        repo = state("2026-12-14", d1213="pass", d1214="pass")
        repo["releases"]["2026-12-13"]["prerelease"] = True
        result, after, writes = self.publish("2026-12-13", repo)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(writes[-1][-2:], ["--prerelease=false", "--latest=false"])
        self.assertEqual(after["latest"], "2026-12-14")
        self.assertFalse(after["releases"]["2026-12-13"]["prerelease"])

    def test_a_failed_full_check_lowers_it_to_fail_and_ends_red(self):
        repo = state("2026-12-13", d1213="pass", d1214="pass")
        repo["releases"]["2026-12-14"]["prerelease"] = True
        result, after, writes = self.publish("2026-12-14", repo, rc=1)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.checks(), ["2026-12-14 --full", "2026-12-14 --full"])   # tried twice
        release = after["releases"]["2026-12-14"]
        self.assertTrue(release["prerelease"])
        self.assertEqual(after["latest"], "2026-12-13")
        self.assertEqual(release["validation"]["verdict"], "fail")
        self.assertEqual(release["validation"]["revisions"][-1]["by"], "build-pre-release")
        self.assertIn("asset-check --full failed", release["validation"]["reason"])
        self.assertEqual(release["title"], "2026-12-14 (validation: fail)")
        self.assertTrue(release["body"].startswith("**Validation: fail**"))
        self.assertFalse(any("--prerelease=false" in c for c in writes))

    # revise-validation

    def lower(self, tag, verdict, repo_state):
        return self.run_step(LOWER, repo_state, {"TAG": tag, "VERDICT": verdict,
                                                 "REASON": "a board test", "ACTOR": "someone"})

    def test_lowering_the_latest_moves_latest_first(self):
        repo = state("2026-12-15", d1213="pass", d1214="warn", d1215="pass")
        result, after, writes = self.lower("2026-12-15", "fail", repo)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(writes[0], ["release", "edit", "2026-12-13", "--repo", "openXC7/distribution",
                                     "--prerelease=false", "--latest=true"])
        self.assertEqual(after["latest"], "2026-12-13")
        lowered = after["releases"]["2026-12-15"]
        self.assertTrue(lowered["prerelease"])
        self.assertEqual(lowered["validation"]["verdict"], "fail")
        self.assertEqual(lowered["title"], "2026-12-15 (validation: fail)")

    def test_lowering_to_warn_is_a_pre_release_too(self):
        repo = state("2026-12-15", d1213="pass", d1215="pass")
        result, after, _ = self.lower("2026-12-15", "warn", repo)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(after["latest"], "2026-12-13")
        self.assertTrue(after["releases"]["2026-12-15"]["prerelease"])
        self.assertEqual(after["releases"]["2026-12-15"]["title"], "2026-12-15")

    def test_lowering_another_date_leaves_latest_alone(self):
        repo = state("2026-12-15", d1213="pass", d1215="pass")
        result, after, writes = self.lower("2026-12-13", "warn", repo)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(after["latest"], "2026-12-15")
        self.assertTrue(after["releases"]["2026-12-13"]["prerelease"])
        self.assertFalse(any(c[2] == "2026-12-15" for c in writes))

    def test_lowering_the_only_pass_is_refused_and_changes_nothing(self):
        repo = state("2026-12-13", d1213="pass", d1214="warn")
        result, after, writes = self.lower("2026-12-13", "fail", repo)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("move latest to another release by hand first", result.stderr)
        self.assertEqual(writes, [])
        self.assertEqual(after, repo)

    def test_an_invalid_revision_changes_nothing(self):
        repo = state("2026-12-15", d1213="pass", d1215="warn")
        result, after, writes = self.lower("2026-12-15", "warn", repo)   # not lower
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(writes, [])
        self.assertEqual(after, repo)

    # the script itself, through the same fake gh

    def script(self, repo_state, *args):
        (self.root / "state.json").write_text(json.dumps(repo_state))
        return subprocess.run([sys.executable, str(SCRIPT), "--repo", "openXC7/distribution", *args],
                              env=self.env, capture_output=True, text=True, check=False)

    def test_the_script_reads_github_through_gh(self):
        repo = state("2026-12-13", d1213="pass", d1214="pass")
        self.assertEqual(self.script(repo, "built", "2026-12-14").stdout, "true\n")
        self.assertEqual(self.script(repo, "lowering", "2026-12-14").stdout, "\n")
        moved = self.script(repo, "lowering", "2026-12-13")
        self.assertEqual(moved.stdout, "2026-12-14\n", moved.stderr)

    def test_a_new_pass_costs_one_download(self):
        repo = state("2026-12-13", d1213="pass", d1214="pass")
        self.assertEqual(self.script(repo, "built", "2026-12-14").stdout, "true\n")
        calls = [json.loads(line) for line in (self.root / "calls.jsonl").read_text().splitlines()]
        self.assertEqual([c[2] for c in calls if c[:2] == ["release", "download"]], ["2026-12-14"])

    def test_only_dated_releases_are_candidates(self):
        # an upstream build that carried a VALIDATION.json in pass, newer
        # than every date, is still no candidate
        repo = state("2026-12-13", d1213="pass", d1214="pass")
        repo["releases"]["upstream-2026-12-20"] = {**repo["releases"]["upstream-2026-12-13"],
                                                   "validation": record("upstream-2026-12-20", "pass")}
        self.assertEqual(self.script(repo, "built", "2026-12-14").stdout, "true\n")
        self.assertEqual(self.script(repo, "lowering", "2026-12-13").stdout, "2026-12-14\n")

    def test_no_latest_release_at_all(self):
        repo = state(None, d1213="pass")
        self.assertEqual(self.script(repo, "built", "2026-12-13").stdout, "true\n")

    def test_only_a_dated_tag(self):
        result = self.script(state("2026-12-13", d1213="pass"), "built", "upstream-2026-12-13")
        self.assertEqual(result.returncode, 2)
        self.assertIn("not a dated release tag", result.stderr)


class Workflows(unittest.TestCase):
    def test_every_release_made_a_release_names_latest(self):
        """The update endpoint may make the release it edits latest unless
        it is told: every edit that takes the pre-release flag off says
        --latest, in every workflow."""
        found = 0
        for path in sorted(WORKFLOWS.glob("*.y*ml")):
            text = path.read_text(encoding="utf-8")
            for command in text.replace("\\\n", " ").splitlines():
                if "gh release edit" in command and "--prerelease=false" in command:
                    found += 1
                    self.assertRegex(command, r"--latest|\$LATEST", path.name)   # make-pre-release-stable: "$LATEST"
        self.assertGreaterEqual(found, 3)


if __name__ == "__main__":
    unittest.main()

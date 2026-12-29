#!/usr/bin/env python3
"""Pick the YosysHQ oss-cad-suite release a run of the dated line builds.

The dated line pairs with YosysHQ/oss-cad-suite-build: for every release D
there, this repository publishes the release D, built from main and
validated with that suite. A consumer that takes the two packages of one
date gets a yosys and a toolchain that were tested together.

    scripts/yosys-pairing.py choose [--date D] [--event schedule|workflow_dispatch]
                                    [--ref refs/heads/main] [--now ISO]

`choose` writes its decision as `key=value` lines (GITHUB_OUTPUT style) and
a one-line reason on stderr. The rule, for a scheduled run on main:

1. D is the newest YosysHQ release published by now (its tag is a date).
   There is none in the last LOOKBACK_DAYS days: nothing to do.
2. One of the three suites the packages are validated with is not on D
   yet (YosysHQ uploads them one after the other, up to 9.5 h apart, and
   some releases never get one): wait, until D is WAIT_HOURS old. After
   that the release is built anyway and that platform is "not-validated".
3. This repository already has a paired release D (it carries
   VALIDATION.json) or a stable one: nothing to do. A pre-release D of the
   line before the pairing (no VALIDATION.json) is replaced.
4. Two runs of this workflow on main already failed since D was
   published (MAX_ATTEMPTS): stop retrying; a maintainer dispatches by
   hand. A run that only lacked a machine (only_no_runner) does not count.
5. Otherwise, build D.

A dispatch always builds: the newest D, or the date it names (which must be
a YosysHQ release). Whether it publishes is the workflow's business: only
main does.

Nothing here lists releases: every release is fetched by its tag, so there
is no page to miss. The runs are listed with every page followed.

The API is read with urllib (GH_TOKEN or GITHUB_TOKEN if set). --replay DIR
answers from files recorded with --record DIR instead (the tests'
fixtures, tests/data/pairing/).
"""

import argparse
import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

YOSYS_REPO = "YosysHQ/oss-cad-suite-build"
# The three suites the packages are validated with (asset
# oss-cad-suite-<platform>-<YYYYMMDD>.tgz); the darwin and windows jobs need
# the linux one too (their yosys runs on a linux runner, the windows L2 and
# E2E under wine), which the workflows say, not this script.
SUITES = ("linux-x64", "darwin-arm64", "windows-x64")
LOOKBACK_DAYS = 14
WAIT_HOURS = 12
MAX_ATTEMPTS = 2
FAILED = ("failure", "timed_out", "startup_failure")
VALIDATION = "VALIDATION.json"
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


# What --record keeps of an answer: the fields this script reads, with the
# values the API gave.
RELEASE_FIELDS = ("tag_name", "draft", "prerelease", "published_at")
ASSET_FIELDS = ("name", "state", "created_at")
RUN_FIELDS = ("id", "event", "head_branch", "status", "conclusion", "created_at")
JOB_FIELDS = ("name", "conclusion", "runner_id")


def reduce(body):
    if not isinstance(body, dict):
        return body
    if "workflow_runs" in body:
        return {"total_count": body.get("total_count"),
                "workflow_runs": [{k: run.get(k) for k in RUN_FIELDS} for run in body["workflow_runs"]]}
    if "jobs" in body:
        return {"jobs": [{**{k: job.get(k) for k in JOB_FIELDS},
                          "steps": [step["name"] for step in job["steps"]]} for job in body["jobs"]]}
    if "tag_name" in body:
        return {**{k: body.get(k) for k in RELEASE_FIELDS},
                "assets": [{k: a.get(k) for k in ASSET_FIELDS} for a in body.get("assets", [])]}
    return body


class Api:
    """GET on api.github.com: (status, body, next-page url)."""

    def __init__(self, record=None, replay=None):
        self.record = Path(record) if record else None
        self.replay = Path(replay) if replay else None

    @staticmethod
    def key(path):
        return re.sub(r"[^A-Za-z0-9._-]+", "_", path.strip("/")) + ".json"

    def get(self, path):
        if self.replay:
            saved = json.loads((self.replay / self.key(path)).read_text())
            return saved["status"], saved["body"], saved.get("next")
        url = path if path.startswith("https://") else f"https://api.github.com/{path}"
        request = urllib.request.Request(url, headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "openxc7-yosys-pairing"})
        token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
        if token:
            request.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                status, body = response.status, json.loads(response.read() or b"null")
                links = response.headers.get("Link") or ""
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise
            status, body, links = 404, None, ""
        found = re.search(r'<([^>]+)>;\s*rel="next"', links)
        following = found.group(1) if found else None
        if self.record:
            self.record.mkdir(parents=True, exist_ok=True)
            (self.record / self.key(path)).write_text(json.dumps(
                {"path": path, "status": status, "next": following, "body": reduce(body)},
                indent=1, sort_keys=True) + "\n")
        return status, body, following


def parse_time(text):
    return dt.datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)


def suite_release(api, date, now):
    """The YosysHQ release `date` as visible at `now`: None if there is none
    (or it was not published yet), else {date, published, suites: {platform:
    present?}}. An asset uploaded after `now` is not there yet."""
    status, body, _ = api.get(f"repos/{YOSYS_REPO}/releases/tags/{date}")
    if status == 404 or not body or body.get("draft") or not body.get("published_at"):
        return None
    published = parse_time(body["published_at"])
    if published > now:
        return None
    digits = date.replace("-", "")
    present = {asset["name"] for asset in body.get("assets", [])
               if asset.get("state") == "uploaded" and parse_time(asset["created_at"]) <= now}
    return {"date": date, "published": published,
            "suites": {p: f"oss-cad-suite-{p}-{digits}.tgz" in present for p in SUITES}}


def newest(api, now):
    """The newest YosysHQ release published by `now`, looking back
    LOOKBACK_DAYS days from tomorrow."""
    day = now.date() + dt.timedelta(days=1)
    for _ in range(LOOKBACK_DAYS + 1):
        found = suite_release(api, day.isoformat(), now)
        if found:
            return found
        day -= dt.timedelta(days=1)
    return None


def ours(api, repo, date, now):
    """What this repository has under the tag `date` at `now`: None, or
    "paired" (it carries VALIDATION.json), "stable", or "unpaired" (a
    pre-release of the line before the pairing, which a paired build of the
    same date replaces)."""
    status, body, _ = api.get(f"repos/{repo}/releases/tags/{date}")
    if status != 200 or not body:
        return None
    if body.get("published_at") and parse_time(body["published_at"]) > now:
        return None
    if any(asset.get("name") == VALIDATION for asset in body.get("assets", [])):
        return "paired"
    return "unpaired" if body.get("prerelease") else "stable"


def run_jobs(api, repo, run_id):
    """The jobs of the last attempt of a run (never near 100)."""
    _, body, _ = api.get(f"repos/{repo}/actions/runs/{run_id}/jobs?per_page=100")
    return (body or {}).get("jobs", [])


def only_no_runner(jobs):
    """True when all that went wrong is that GitHub had no machine for a
    job: it gives up after about 15 minutes and cancels the job, with
    runner_id 0 and no step. The run then ends `failure`; one that somebody
    cancels ends `cancelled`, and its started jobs have steps."""
    bad = [job for job in jobs if job["conclusion"] not in ("success", "skipped")]
    return bool(bad) and all(job["conclusion"] == "cancelled" and job["runner_id"] == 0
                             and not job["steps"] for job in bad)


def failed_attempts(api, repo, workflow, since, now, current_run=None):
    """Runs of `workflow` on main created between `since` and `now` that
    failed: each one was a build of the newest D of its time, and D has been
    the newest since `since` (its publication). A run that only lacked a
    machine is not one of them. A relaunched run is one run, and counts by
    its last attempt."""
    query = urllib.parse.urlencode({
        "branch": "main", "per_page": 100,
        "created": ">=" + since.strftime("%Y-%m-%dT%H:%M:%SZ")})
    path = f"repos/{repo}/actions/workflows/{workflow}/runs?{query}"
    failed = []
    while path:
        _, body, path = api.get(path)
        for run in (body or {}).get("workflow_runs", []):
            if str(run.get("id")) == str(current_run) or parse_time(run["created_at"]) > now:
                continue
            if (run.get("status") == "completed" and run.get("conclusion") in FAILED
                    and not only_no_runner(run_jobs(api, repo, run["id"]))):
                failed.append(run["id"])
    return failed


def decide(release, have, failed, now, event, ref, date_given=False):
    """(decision dict, reason) for the YosysHQ release `release` (None: there
    is none), what this repository has under its date (`have`, see ours())
    and the failed runs since it was published (`failed`, ids)."""
    main = ref == "refs/heads/main"
    if release is None:
        return {"build": "false"}, f"no YosysHQ release in the last {LOOKBACK_DAYS} days"
    d = release["date"]
    decision = {"build": "true", "date": d,
                "published": release["published"].strftime("%Y-%m-%dT%H:%M:%SZ"),
                **{f"suite-{p}": str(v).lower() for p, v in release["suites"].items()}}
    missing = [p for p, v in release["suites"].items() if not v]
    age = (now - release["published"]).total_seconds() / 3600
    if event != "schedule":
        what = "rebuilds" if date_given else "builds the newest,"
        where = "and publishes it" if main else "on a branch: nothing is published"
        return decision, f"dispatch {what} {d} {where}"
    skip = {"build": "false", "date": d}
    if not main:
        return skip, "a scheduled run builds main only"
    if missing and age < WAIT_HOURS:
        return skip, (f"{d} has no {', '.join(missing)} yet (published {age:.1f} h ago; "
                      f"waiting up to {WAIT_HOURS} h)")
    if have in ("paired", "stable"):
        return skip, f"{d} is already published here ({have})"
    decision["attempts"] = str(len(failed))
    if len(failed) >= MAX_ATTEMPTS:
        return ({**skip, "attempts": str(len(failed))},
                f"{d} already failed {len(failed)} times (runs {', '.join(map(str, failed))}): "
                "not retried; dispatch build-pre-release with that date to try again")
    notes = []
    if have == "unpaired":
        notes.append("replaces the pre-release of that date built before the pairing")
    if missing:
        notes.append(f"not validated on {', '.join(missing)} (no suite after {age:.1f} h)")
    return decision, f"building {d}" + (f"; {'; '.join(notes)}" if notes else "")


def choose(api, repo, workflow, now, event, ref, date=None, current_run=None):
    """decide() on what the API says at `now`."""
    if date:
        if not DATE.fullmatch(date):
            raise SystemExit(f"--date {date!r} is not YYYY-MM-DD")
        release = suite_release(api, date, now)
        if release is None:
            raise SystemExit(f"YosysHQ has no release {date}: there is no openXC7 {date}")
    else:
        release = newest(api, now)
    if release is None or event != "schedule" or ref != "refs/heads/main":
        return decide(release, None, [], now, event, ref, bool(date))
    missing = not all(release["suites"].values())
    if missing and (now - release["published"]).total_seconds() / 3600 < WAIT_HOURS:
        return decide(release, None, [], now, event, ref)
    have = ours(api, repo, release["date"], now)
    failed = [] if have in ("paired", "stable") else failed_attempts(
        api, repo, workflow, release["published"], now, current_run)
    return decide(release, have, failed, now, event, ref)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("choose",))
    parser.add_argument("--date", default="", help="the date a dispatch names (default: the newest)")
    parser.add_argument("--event", default=os.environ.get("GITHUB_EVENT_NAME", "schedule"))
    parser.add_argument("--ref", default=os.environ.get("GITHUB_REF", "refs/heads/main"))
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", "openXC7/distribution"))
    parser.add_argument("--workflow", default="build-pre-release.yaml")
    parser.add_argument("--run-id", default=os.environ.get("GITHUB_RUN_ID"))
    parser.add_argument("--now", help="ISO time to decide at (default: now)")
    parser.add_argument("--record", help="save every API answer under this directory")
    parser.add_argument("--replay", help="answer from a directory written by --record")
    args = parser.parse_args(argv)
    now = parse_time(args.now) if args.now else dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    api = Api(record=args.record, replay=args.replay)
    decision, reason = choose(api, args.repo, args.workflow, now, args.event, args.ref,
                              args.date or None, args.run_id)
    decision["reason"] = reason
    for key, value in decision.items():
        print(f"{key}={value}")
    print(reason, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

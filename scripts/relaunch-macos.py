#!/usr/bin/env python3
"""Relaunch the job that GitHub had no machine for.

When no arm64 macOS machine is free, GitHub cancels the job after about 15
minutes ("The job was not acquired by Runner of type hosted even after
multiple attempts"). The run ends red and publishes nothing, with the other
platforms built. This script runs that job again, and the ones that depend
on it, with `gh run rerun <id> --failed`: the chipdb and the other packages
of the run are used as they are.

    scripts/relaunch-macos.py [--dry-run]

For each of the two release workflows it looks at one run, the newest on
main, and relaunches it only if:

1. no run of that workflow is running or waiting, on any branch: its
   concurrency group keeps one waiting run, and a new one cancels it;
2. it failed, and only because a job had no machine (only_no_runner in
   yosys-pairing.py, which does not count such a run as a failed attempt);
3. it has had fewer than MAX_ATTEMPTS attempts and is less than
   MAX_AGE_HOURS old;
4. main is still at the commit it built: a release is tagged on the head
   of main when it is published;
5. the release it would publish does not exist.

Runs on other branches are relaunched by hand. --dry-run only says what it
would do.
"""

import argparse
import datetime as dt
import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "yosys_pairing", Path(__file__).resolve().parent / "yosys-pairing.py")
pairing = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pairing)

# Each workflow and its first job, whose log names the release.
WORKFLOWS = {"build-pre-release.yaml": "prepare", "build-upstream-nightly.yaml": "resolve"}
# Once an hour for the 11 hours that the slowest recovery of December 2026
# took (run 49366484611). After a day the next release or the next nightly
# has replaced it.
MAX_ATTEMPTS = 12
MAX_AGE_HOURS = 24
RERUN_DAYS = 30     # GitHub reruns nothing older, so no older run can be running
# The input of the "Ensure no conflicting release" step, as the log shows it.
RELEASE_TAG = re.compile(r"Z   release-tag: (\S+)$", re.MULTILINE)


def job_log(repo, job_id):
    return subprocess.run(["gh", "run", "view", "--repo", repo, "--job", str(job_id), "--log"],
                          stdout=subprocess.PIPE, text=True, check=True).stdout


def recent_runs(api, repo, workflow, now):
    """The runs of `workflow` that can still be running, newest first."""
    since = (now - dt.timedelta(days=RERUN_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    path = f"repos/{repo}/actions/workflows/{workflow}/runs?per_page=100&created=%3E%3D{since}"
    runs = []
    while path:
        _, body, path = api.get(path)
        runs += body["workflow_runs"]
    return sorted(runs, key=lambda run: run["created_at"], reverse=True)


def decide(api, repo, workflow, now, log=job_log):
    """(id of the run to relaunch or None, reason) for one workflow."""
    runs = recent_runs(api, repo, workflow, now)
    for run in runs:
        if run["status"] != "completed":
            return None, f"run {run['id']} is {run['status']}"
    run = next((run for run in runs if run["head_branch"] == "main"), None)
    if run is None:
        return None, "no recent run on main"
    name = f"run {run['id']}"
    if run["conclusion"] != "failure":
        return None, f"{name}, the newest on main, ended {run['conclusion']}"
    jobs = pairing.run_jobs(api, repo, run["id"])
    if not pairing.only_no_runner(jobs):
        return None, f"{name} failed for another reason than a missing machine"
    if run["run_attempt"] >= MAX_ATTEMPTS:
        return None, f"{name} had no machine, and has had {run['run_attempt']} attempts"
    if now - pairing.parse_time(run["created_at"]) >= dt.timedelta(hours=MAX_AGE_HOURS):
        return None, f"{name} had no machine, and is more than {MAX_AGE_HOURS} h old"
    head = api.get(f"repos/{repo}/git/ref/heads/main")[1]["object"]["sha"]
    if run["head_sha"] != head:
        return None, f"{name} built {run['head_sha'][:8]}, and main is at {head[:8]}"
    first = next(job["id"] for job in jobs if job["name"] == WORKFLOWS[workflow])
    tag = RELEASE_TAG.search(log(repo, first))
    if tag is None:
        return None, f"{name} does not say which release it builds"
    if pairing.ours(api, repo, tag[1], now):
        return None, f"{name} builds {tag[1]}, which is already published"
    return run["id"], f"{name} had no machine for {tag[1]}: attempt {run['run_attempt'] + 1}"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--dry-run", action="store_true", help="only say what it would do")
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", "openXC7/distribution"))
    args = parser.parse_args(argv)
    now = dt.datetime.now(dt.timezone.utc)
    failed = 0
    for workflow in WORKFLOWS:
        run_id, reason = decide(pairing.Api(), args.repo, workflow, now)
        verb = "nothing to do" if run_id is None else "would relaunch" if args.dry_run else "relaunching"
        print(f"{workflow}: {verb}: {reason}", flush=True)
        if run_id and not args.dry_run:
            failed |= subprocess.run(["gh", "run", "rerun", str(run_id), "--failed", "--repo", args.repo],
                                     check=False).returncode
    return failed


if __name__ == "__main__":
    sys.exit(main())

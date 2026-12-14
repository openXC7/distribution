#!/usr/bin/env python3
"""Which dated release the repository's latest release names.

The latest release is the newest dated release whose verdict is pass, as
oss-cad-suite's latest is its newest release. This script is the one place
that decides it, and it reads the verdict from the VALIDATION.json each
release publishes, never from the pre-release flag. A release without one
(the dated line before the pairing, the upstream line) is never chosen.

    scripts/latest-release.py built D       # true or false
    scripts/latest-release.py lowering T    # a tag, or nothing

`built D`: D was just published. It becomes latest when its verdict is
pass, no newer date is pass, and the current latest is not a newer date
(a run never moves latest back; a maintainer can, by hand).

`lowering T`: the verdict of T is about to be lowered. Nothing when T is
not the latest; otherwise the newest date other than T whose verdict is
pass. When there is none it exits 1: latest must not name a release that
is not pass, so a maintainer moves it by hand first.

The answer goes to stdout, the reason to stderr. GitHub is read with `gh`
(GH_TOKEN), the repository is GITHUB_REPOSITORY or --repo.
"""

import argparse
import json
import os
import re
import subprocess
import sys

DATED = re.compile(r"\d{4}-\d{2}-\d{2}")
VALIDATION = "VALIDATION.json"


def gh(*args):
    result = subprocess.run(["gh", *args], capture_output=True, text=True, check=False)
    return result.returncode, result.stdout, result.stderr


class GitHub:
    """What the decision reads: the dated releases that carry a
    VALIDATION.json, the current latest and the verdict of a release."""

    def __init__(self, repo):
        self.repo = repo
        self.verdicts = {}

    def paired(self):
        code, out, err = gh("api", "--paginate", f"repos/{self.repo}/releases?per_page=100",
                            "--jq", '.[] | select(.draft | not) | .tag_name + " " + ([.assets[].name] | join(","))')
        if code:
            raise SystemExit(f"latest-release: cannot list the releases: {err.strip()}")
        tags = []
        for line in out.splitlines():
            tag, _, assets = line.partition(" ")
            if DATED.fullmatch(tag) and VALIDATION in assets.split(","):
                tags.append(tag)
        return sorted(tags, reverse=True)

    def latest(self):
        code, out, err = gh("api", f"repos/{self.repo}/releases/latest", "--jq", ".tag_name")
        if code == 0:
            return out.strip() or None
        if "HTTP 404" in err:
            return None
        raise SystemExit(f"latest-release: cannot read the latest release: {err.strip()}")

    def verdict(self, tag):
        if tag not in self.verdicts:
            code, out, err = gh("release", "download", tag, "--repo", self.repo,
                                "--pattern", VALIDATION, "--output", "-")
            if code:
                raise SystemExit(f"latest-release: cannot read {VALIDATION} of {tag}: {err.strip()}")
            self.verdicts[tag] = json.loads(out)["verdict"]
        return self.verdicts[tag]


def newest_pass(github, skip=None):
    """The newest dated release whose verdict is pass, other than `skip`."""
    for tag in github.paired():
        if tag != skip and github.verdict(tag) == "pass":
            return tag
    return None


def built(github, date):
    """(True or False, reason): does the release `date`, just published,
    become the latest?"""
    verdict = github.verdict(date)
    if verdict != "pass":
        return False, f"{date} is {verdict}: it is never latest"
    latest = github.latest()
    if latest and DATED.fullmatch(latest) and latest > date:
        return False, f"the latest release {latest} is newer than {date}: latest stays"
    newest = newest_pass(github)
    if newest != date:
        return False, f"{newest or 'no release'} is the newest pass, not {date}: latest stays on {latest or 'none'}"
    return True, f"{date} is the newest pass: it becomes latest (was {latest or 'none'})"


def lowering(github, tag):
    """(tag or None, reason): where latest goes when the verdict of `tag` is
    lowered. Exits when it would have nowhere to go."""
    latest = github.latest()
    if latest != tag:
        return None, f"{tag} is not the latest release ({latest or 'none'}): latest stays"
    target = newest_pass(github, skip=tag)
    if target is None:
        raise SystemExit(f"latest-release: {tag} is the latest release and no other dated release "
                         "has the verdict pass: move latest to another release by hand first "
                         "(make-pre-release-stable with latest)")
    return target, f"{tag} is the latest release: latest moves to {target}, the newest other pass"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY"))
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("built").add_argument("tag")
    sub.add_parser("lowering").add_argument("tag")
    args = parser.parse_args(argv)
    if not args.repo:
        parser.error("no repository: --repo or GITHUB_REPOSITORY")
    if not DATED.fullmatch(args.tag):
        parser.error(f"{args.tag!r} is not a dated release tag (YYYY-MM-DD)")
    github = GitHub(args.repo)
    if args.command == "built":
        answer, reason = built(github, args.tag)
        print("true" if answer else "false")
    else:
        answer, reason = lowering(github, args.tag)
        print(answer or "")
    print(reason, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

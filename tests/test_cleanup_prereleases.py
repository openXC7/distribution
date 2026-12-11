"""The cleanup-old-prereleases action prunes the upstream line only.

The repository publishes two lines of pre-releases: the dated tags
(YYYY-MM-DD), which are all kept, and the upstream nightly
(upstream-YYYY-MM-DD), which keeps its newest five. The step's script is
run as the action file has it, against a fake `gh` that serves the release
list in pages, as the API does, and records what it is asked to delete.
"""

import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
ACTION = REPO / ".github/actions/cleanup-old-prereleases/action.yaml"

# `gh api --paginate` hands --jq every page in turn: the fake does the same
# over pages of two releases, so a filter that only saw the first page would
# miss most of them.
FAKE_GH = """#!/usr/bin/env bash
if [ "$1" = "api" ]; then
    case " $* " in *" --paginate "*) ;; *) echo "not paginated" >&2; exit 3 ;; esac
    for arg; do last=$arg; done
    pages=$(jq length "$RELEASES")
    for ((i = 0; i < pages; i += 2)); do
        jq -r ".[$i:$((i + 2))] | $last" "$RELEASES"
    done
elif [ "$1 $2" = "release delete" ]; then
    echo "$3" >> "$DELETED"
fi
"""


def bash_with_mapfile():
    """The action runs on an ubuntu runner (bash 5); a host bash 3.2 has no
    mapfile."""
    for candidate in ("bash", "/bin/bash"):
        path = shutil.which(candidate)
        if path and subprocess.run(
                [path, "-c", "mapfile -t x < /dev/null"],
                capture_output=True, check=False).returncode == 0:
            return path
    return None


def release(tag, day, prerelease=True):
    """One release as the REST API lists it."""
    return {"tag_name": tag, "prerelease": prerelease, "draft": False,
            "published_at": f"2026-10-{day:02d}T01:00:00Z"}


class CleanupByLine(unittest.TestCase):

    def run_step(self, releases, prefix, code=0):
        if bash_with_mapfile() is None or shutil.which("jq") is None:
            self.skipTest("needs bash >= 4 and jq, as on the runner")
        action = yaml.safe_load(ACTION.read_text(encoding="utf-8"))
        step = action["runs"]["steps"][0]
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            gh = root / "gh"
            gh.write_text(FAKE_GH, encoding="utf-8")
            gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
            (root / "releases.json").write_text(json.dumps(releases))
            env = {**os.environ, "PATH": f"{root}:{os.environ['PATH']}",
                   "RELEASES": str(root / "releases.json"),
                   "DELETED": str(root / "deleted.txt"),
                   "KEEP": str(step["env"]["KEEP"]), "TAG_PREFIX": prefix,
                   "GITHUB_REPOSITORY": "openXC7/distribution"}
            result = subprocess.run([bash_with_mapfile(), "-c", step["run"]],
                                    env=env, capture_output=True, text=True,
                                    check=False)
            self.assertEqual(result.returncode, code, result.stderr)
            deleted = root / "deleted.txt"
            return sorted(deleted.read_text().split()) if deleted.exists() else []

    def releases(self):
        dated = [release(f"2026-10-{day:02d}", day) for day in range(1, 8)]
        upstream = [release(f"upstream-2026-10-{day:02d}", day) for day in range(1, 9)]
        stable = [release("2026-09-30", 1, prerelease=False)]
        return dated + upstream + stable

    def test_the_dated_line_is_never_pruned(self):
        self.assertEqual(self.run_step(self.releases(), "", code=1), [])

    def test_the_upstream_line_ignores_the_dated_one(self):
        self.assertEqual(self.run_step(self.releases(), "upstream-"),
                         ["upstream-2026-10-01", "upstream-2026-10-02",
                          "upstream-2026-10-03"])

    def test_five_or_fewer_delete_nothing(self):
        few = [release(f"upstream-2026-10-{day:02d}", day) for day in range(1, 6)]
        self.assertEqual(self.run_step(few, "upstream-"), [])

    def test_the_list_is_read_past_its_first_page(self):
        # seven upstream pre-releases in pages of two: the oldest two go
        many = [release(f"upstream-2026-10-{day:02d}", day) for day in range(1, 8)]
        self.assertEqual(self.run_step(many, "upstream-"),
                         ["upstream-2026-10-01", "upstream-2026-10-02"])

    def test_the_input_reaches_the_step(self):
        action = yaml.safe_load(ACTION.read_text(encoding="utf-8"))
        self.assertNotIn("default", action["inputs"]["tag-prefix"])
        self.assertEqual(action["inputs"]["tag-prefix"]["required"], True)
        self.assertEqual(action["runs"]["steps"][0]["env"]["TAG_PREFIX"],
                         "${{ inputs.tag-prefix }}")


if __name__ == "__main__":
    unittest.main()

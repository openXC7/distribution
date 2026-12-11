"""The shape of the paired dated line in its workflows.

What these hold cannot be run without Actions, and each of them, lost, would
publish or delete something it must not:

- in build-pre-release, every step that writes a release runs only when
  `prepare` says publish (main); a dispatch on a branch publishes nothing;
- the dated line prunes nothing: no workflow calls cleanup-old-prereleases
  for it, and the upstream nightly names its own line;
- a check never stops a platform job of the dated line: each check step
  of the three platform workflows continues on error when the caller
  records validation, and the record and the package are uploaded;
- the yosys of the dated line is the date it pairs with, and no workflow
  writes a yosys release by hand any more.
"""

import re
import unittest
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
WORKFLOWS = REPO / ".github" / "workflows"


def load(name):
    return yaml.load((WORKFLOWS / name).read_text(encoding="utf-8"), Loader=yaml.BaseLoader)


class DatedLine(unittest.TestCase):
    def test_only_main_publishes(self):
        steps = load("build-pre-release.yaml")["jobs"]["pre-release"]["steps"]
        writers = [s for s in steps
                   if "create-pre-release" in s.get("uses", "")
                   or "ensure-no-conflicting-release" in s.get("uses", "")
                   or "gh release" in s.get("run", "")
                   or "asset-check.sh" in s.get("run", "")]
        self.assertGreaterEqual(len(writers), 4)
        for step in writers:
            self.assertIn("needs.prepare.outputs.publish == 'true'", step.get("if", ""), step.get("name"))
        preview = [s for s in steps if s.get("with", {}).get("name") == "release-preview"]
        self.assertEqual(len(preview), 1)
        self.assertIn("needs.prepare.outputs.publish != 'true'", preview[0]["if"])

    def test_publish_is_main_only(self):
        run = load("build-pre-release.yaml")["jobs"]["prepare"]["steps"][1]["run"]
        self.assertRegex(run, r'if \[ "\$GITHUB_REF" = refs/heads/main \]; then\s+echo "publish=true"')

    def test_no_dated_release_is_pruned(self):
        for path in sorted(WORKFLOWS.glob("*.y*ml")):
            for job in (load(path.name).get("jobs") or {}).values():
                for step in job.get("steps") or []:
                    if "cleanup-old-prereleases" in step.get("uses", ""):
                        self.assertEqual(step["with"]["tag-prefix"], "upstream-", path.name)

    def test_the_yosys_is_the_paired_date(self):
        jobs = load("build-pre-release.yaml")["jobs"]
        for name in ("linux", "darwin", "windows"):
            self.assertEqual(jobs[name]["with"]["yosys_release_tag"], "${{ needs.prepare.outputs.date }}")
            self.assertEqual(jobs[name]["with"]["record_validation"], "true")
        self.assertEqual(jobs["windows-native"]["with"]["yosys_release_tag"],
                         "${{ needs.prepare.outputs.date }}")
        for path in sorted(WORKFLOWS.glob("*.y*ml")):
            self.assertNotRegex(path.read_text(), r'YOSYS_RELEASE_TAG:\s*"\d{4}-', path.name)

    def test_a_check_never_stops_a_recording_platform_job(self):
        for name in ("linux-package.yml", "darwin-package.yml", "windows-package.yml"):
            steps = load(name)["jobs"]["build"]["steps"]
            ids = {s.get("id"): s for s in steps if s.get("id")}
            for check in ("l1", "e2e", "l2"):
                self.assertEqual(ids[check].get("continue-on-error"),
                                 "${{ inputs.record_validation == 'true' }}", f"{name} {check}")
            uploads = [s.get("with", {}).get("name") for s in steps if "upload-artifact" in s.get("uses", "")]
            platform = re.search(r"(linux-x86-64|darwin-arm64|windows-amd64)", " ".join(uploads)).group(1)
            self.assertIn(f"validation-{platform}", uploads)
            self.assertIn(f"openxc7-toolchain-{platform}", uploads)


if __name__ == "__main__":
    unittest.main()

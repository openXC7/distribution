"""Tests for the release text: the body build-pre-release writes
(scripts/release-body.py) and the rewrite make-pre-release-stable does on
promotion.

build-pre-release writes the body for a PRE-release, so it ends with a
note saying the release will be deleted in a few days. Promotion drops
that section -- and only it -- from the body of the release it publishes.

The workflow carries the program inline, so the tests run THAT program,
extracted from the file: a change to the workflow is a change to what is
tested.
"""

import json
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
WORKFLOW = REPO / ".github/workflows/make-pre-release-stable.yaml"
BODY_SCRIPT = REPO / "scripts/release-body.py"

BODY = """\
openXC7 toolchain — 2026-08-30. Validated by CI (package gate and
regression suite on the three platforms).

### On-demand chipdb
The three packages ship **no chipdb**: their `chipdb/` directory
holds a README.txt.

### Build info
**`openxc7-toolchain-linux-x86-64-20260830.tgz`**
```json
{
  "package-version": "0.9.3",
  "note": "### Pre-release note is not a heading here"
}
```

### Pre-release note
This daily release was created as a pre-release and will be deleted
after a few days.
* To KEEP it around for longer testing: uncheck `Set as a
  pre-release` (no side effects — it just survives the cleanup).
* To PUBLISH it (after testing it for real): run the
  `make-pre-release-stable` workflow with this tag. It verifies the
  assets and marks the release stable.
"""


def program() -> str:
    """The inline python of the 'Drop the pre-release note' step."""
    text = WORKFLOW.read_text(encoding="utf-8")
    snippet = text.split("<<'PYTRIM'", 1)[1].rsplit("PYTRIM", 1)[0]
    # The workflow indents it inside a YAML block scalar.
    return textwrap.dedent(snippet)


def trim(body: str) -> str:
    """Run the program over *body*; return the rewritten body, or the
    original when the program decided there was nothing to drop."""
    with tempfile.TemporaryDirectory() as scratch:
        source = Path(scratch) / "body.md"
        target = Path(scratch) / "notes.md"
        with open(source, "w", encoding="utf-8", newline="") as out:
            out.write(body)
        result = subprocess.run(
            [sys.executable, "-", str(source), str(target)],
            input=program(), capture_output=True, text=True, check=False)
        assert result.returncode == 0, result.stderr
        if not target.exists():
            return body
        with open(target, encoding="utf-8", newline="") as written:
            return written.read()


class ReleaseBodyTests(unittest.TestCase):
    def test_the_pre_release_note_goes_and_nothing_else_does(self):
        trimmed = trim(BODY)
        self.assertNotIn("### Pre-release note\n", trimmed)
        self.assertNotIn("will be deleted", trimmed)
        # Everything above it, to the byte -- including the json block,
        # which mentions the words without being that section.
        self.assertEqual(
            trimmed,
            BODY.split("\n### Pre-release note")[0].rstrip("\n") + "\n")
        self.assertIn("is not a heading here", trimmed)

    def test_promoting_twice_changes_nothing(self):
        once = trim(BODY)
        self.assertEqual(trim(once), once)

    def test_a_body_without_the_section_is_left_alone(self):
        body = "openXC7 toolchain — 2026-08-30.\n\n### Build info\nnone\n"
        self.assertEqual(trim(body), body)

    def test_a_section_after_it_survives(self):
        """The section is last today; the rewrite must not assume it."""
        body = (BODY.rstrip("\n")
                + "\n\n### Signatures\nsigned by the release job\n")
        trimmed = trim(body)
        self.assertNotIn("### Pre-release note\n", trimmed)
        self.assertNotIn("will be deleted", trimmed)
        self.assertTrue(trimmed.endswith(
            "### Signatures\nsigned by the release job\n"), trimmed)

    def test_a_body_with_crlf_keeps_its_line_endings(self):
        """A body edited in the browser comes back with CRLF."""
        trimmed = trim(BODY.replace("\n", "\r\n"))
        self.assertNotIn("will be deleted", trimmed)
        self.assertIn("### Build info\r\n", trimmed)
        # every newline is a CRLF: no bare LF survives the rewrite
        self.assertNotIn("\n", trimmed.replace("\r\n", ""))



# A release-level BUILD-INFO.json as scripts/release-build-info.py writes it
# (the fields the body reads; the rest are carried along untouched).
RELEASE_INFO = {
    "package-name": "openxc7-toolchain",
    "release-tag": "2026-09-30",
    "yosys-release-tag": "2026-03-24",
    "nextpnr-xilinx-revision": "c68c13582e972292c86a5025140d52e713384cbc",
    "prjxray-db-revision": "a90f27c1caefee5276f47440f4c730b50519a86f",
    "eigen-version": "3.4.0",
    "chipdb-source": "generated",
    "chipdb-id": "66c7425d4ef246f9",
    "build-repo": "cavearr/toolchain-openxc7-releases",
    "workflow-run-id": "123",
    "commit": "0123456789abcdef0123456789abcdef01234567",
    "packages": {},
}
PER_PACKAGE = "**`openxc7-toolchain-linux-x86-64-20260930.tgz`**\n```json\n{}\n```\n"


VALIDATION = {
    "schema": 1, "release-tag": "2026-09-30", "yosys-release-tag": "2026-09-30",
    "verdict": "warn",
    "reason": "windows-amd64 windows-native: YosysHQ 2026-09-30 has no windows-x64 suite",
    "checks": {}, "run": "https://example.invalid/run", "checked-at": "2026-09-30T12:00:00Z",
    "revisions": [],
}


def compose(info=RELEASE_INFO, known_issues=None, validation=None):
    """Run scripts/release-body.py over *info*: (returncode, stdout, stderr).

    When *known_issues* is given (a string), write it to a temporary file and
    pass --known-issues; when None, let release-body.py read the repo's own
    KNOWN-ISSUES.md.
    """
    with tempfile.TemporaryDirectory() as scratch:
        info_path = Path(scratch) / "BUILD-INFO.json"
        md_path = Path(scratch) / "BUILD-INFOS.md"
        info_path.write_text(json.dumps(info), encoding="utf-8")
        md_path.write_text(PER_PACKAGE, encoding="utf-8")
        args = [sys.executable, str(BODY_SCRIPT), str(info_path), str(md_path)]
        if known_issues is not None:
            ki_path = Path(scratch) / "KNOWN-ISSUES.md"
            ki_path.write_text(known_issues, encoding="utf-8")
            args += ["--known-issues", str(ki_path)]
        if validation is not None:
            v_path = Path(scratch) / "VALIDATION.json"
            v_path.write_text(json.dumps(validation), encoding="utf-8")
            args += ["--validation", str(v_path)]
        result = subprocess.run(args, capture_output=True, text=True, check=False)
    return result.returncode, result.stdout, result.stderr


class ComposedBodyTests(unittest.TestCase):
    def test_it_names_the_yosys_it_requires(self):
        code, body, error = compose()
        self.assertEqual(code, 0, error)
        self.assertIn("Requires yosys: YosysHQ oss-cad-suite [`2026-03-24`]", body)
        self.assertIn("releases/tag/2026-03-24", body)

    def test_the_manual_synthesis_line_has_no_buf_map(self):
        _, body, _ = compose()
        self.assertIn(
            "synth_xilinx -arch xc7 -top top; write_json top.json", body)
        self.assertNotIn("simplemap t:$buf", body)

    def test_it_lists_the_six_assets(self):
        _, body, _ = compose()
        for asset in ("openxc7-toolchain-linux-x86-64-20260930.tgz",
                      "openxc7-toolchain-darwin-arm64-20260930.tgz",
                      "openxc7-toolchain-windows-amd64-20260930.tgz",
                      "XILINX-PARTS-INVENTORY.json", "BUILD-INFO.json",
                      "SHA256SUMS"):
            self.assertIn(f"| `{asset}` |", body)
        # The name the document had before the rename is not the asset.
        self.assertNotIn("XILINX-PARTS-INDEX", body)

    def test_the_checksum_lines_skip_the_assets_not_downloaded(self):
        # Only one package is downloaded: without --ignore-missing,
        # shasum -c fails on the other assets SHA256SUMS lists.
        _, body, _ = compose()
        self.assertIn("sha256sum -c --ignore-missing SHA256SUMS", body)
        self.assertIn("shasum -a 256 -c --ignore-missing SHA256SUMS", body)

    def test_apio_checks_the_yosys_tag_after_installing(self):
        _, body, _ = compose()
        self.assertIn("After installing, apio", body)
        self.assertNotIn("at run time", body)

    def test_the_manual_install_has_no_chipdb_option(self):
        """The engine finds its chipdb from --device; the index names none."""
        _, body, _ = compose()
        self.assertIn("nextpnr-xilinx --device xc7a35tcsg324-1", body)
        self.assertNotIn("--chipdb", body)
        self.assertNotIn("openxc7/chipdb/", body)
        self.assertIn("(schema 8) names no chipdb file", body)
        self.assertIn("share/nextpnr/himbaechel/xilinx/", body)

    def test_windows_manual_install_names_suite_bin_and_lib(self):
        """oss-cad-suite ships python3.exe in lib/, so Windows PATH needs both."""
        _, body, _ = compose()
        self.assertIn("`python3.exe` lives in its `lib` directory", body)
        self.assertIn("both its `bin` and `lib` must be on the PATH as well", body)

    def test_it_gives_every_revision_and_the_stamp(self):
        _, body, _ = compose()
        self.assertIn("openXC7/nextpnr@c68c13582e97", body)
        self.assertIn("openXC7/prjxray-db@a90f27c1caef", body)
        # not in BUILD-INFO.json: read from the nix file that records it
        self.assertRegex(body, r"openXC7/prjxray@[0-9a-f]{12}")
        self.assertRegex(body, r"openxc7/fasm@[0-9a-f]{12}")
        self.assertIn("`66c7425d4ef246f9` (generated)", body)

    def test_it_carries_the_package_documents(self):
        _, body, _ = compose()
        self.assertIn(PER_PACKAGE.rstrip("\n"), body)

    def test_promotion_drops_only_its_pre_release_note(self):
        _, body, _ = compose()
        self.assertIn("### Pre-release note\n", body)
        trimmed = trim(body)
        self.assertNotIn("will be deleted", trimmed)
        self.assertEqual(
            trimmed,
            body.split("\n### Pre-release note")[0].rstrip("\n") + "\n")

    def test_the_verdict_is_the_first_line(self):
        code, body, error = compose(validation=VALIDATION)
        self.assertEqual(code, 0, error)
        self.assertTrue(body.startswith("**Validation: warn** — windows-amd64 windows-native"))
        self.assertIn("| `VALIDATION.json` |", body)
        # a warn stays a pre-release: kept, never deleted, and a fail is not promoted
        self.assertIn("This dated release stays a pre-release", body)
        self.assertIn("Every dated release is kept", body)
        self.assertIn("refuses a release whose verdict is fail", body)
        self.assertNotIn("will be deleted", body)

    def test_a_pass_has_no_pre_release_note(self):
        """build-pre-release publishes a pass as a release by itself: its
        text is what a promotion of the same text would have left."""
        code, passed, error = compose(validation={**VALIDATION, "verdict": "pass", "reason": "ok"})
        self.assertEqual(code, 0, error)
        self.assertNotIn("Pre-release note", passed)
        self.assertTrue(passed.startswith("**Validation: pass** — ok"))
        _, warned, _ = compose(validation=VALIDATION)
        self.assertEqual(passed.split("\n", 1)[1], trim(warned).split("\n", 1)[1])
        for verdict in ("warn", "fail"):
            _, body, _ = compose(validation={**VALIDATION, "verdict": verdict})
            self.assertIn("### Pre-release note\n", body)

    def test_a_validation_of_another_date_stops_the_release(self):
        code, _, error = compose(validation={**VALIDATION, "release-tag": "2026-09-29"})
        self.assertEqual(code, 1)
        self.assertIn("'2026-09-29'", error)

    def test_an_unknown_yosys_stops_the_release(self):
        """build-info.sh writes 'unknown' when no suite was found: a body
        that says 'requires yosys unknown' must not be published."""
        code, _, error = compose({**RELEASE_INFO, "yosys-release-tag": "unknown"})
        self.assertEqual(code, 1)
        self.assertIn("yosys-release-tag 'unknown'", error)

    def test_known_issues_section_included_when_file_has_content(self):
        code, body, error = compose()
        self.assertEqual(code, 0, error)
        self.assertIn("### Known issues\n", body)
        self.assertIn("openXC7/nextpnr#222", body)
        self.assertLess(body.index("### Known issues\n"),
                        body.index("### Pre-release note\n"))
        code2, body2, error2 = compose(known_issues="- Example issue (#999)\n")
        self.assertEqual(code2, 0, error2)
        self.assertIn("### Known issues\n- Example issue (#999)\n", body2)
        self.assertLess(body2.index("### Known issues\n"),
                        body2.index("### Pre-release note\n"))

    def test_known_issues_section_omitted_when_file_is_empty(self):
        for content in ("", "   \n\n", "<!-- comment only -->\n"):
            code, body, error = compose(known_issues=content)
            self.assertEqual(code, 0, error)
            self.assertNotIn("### Known issues", body)

    def test_known_issues_survives_promotion(self):
        code, body, error = compose()
        self.assertEqual(code, 0, error)
        self.assertIn("### Known issues\n", body)
        self.assertIn("### Pre-release note\n", body)
        trimmed = trim(body)
        self.assertNotIn("### Pre-release note", trimmed)
        self.assertNotIn("will be deleted", trimmed)
        self.assertIn("### Known issues\n", trimmed)
        self.assertIn("openXC7/nextpnr#222", trimmed)


UPSTREAM_INFO = {
    **RELEASE_INFO,
    "release-tag": "upstream-2026-10-01",
    "prjxray-db-revision": "517d66a383676cb971177ea92b0ff3b6ea6e8690",
    "prjxray-revision": "9553f1ad53c18ba5d5246a7dd10a718da9a9b20c",
    "fasm-revision": "2f57ccb1727a120e8cacbb95c578f3c71bdcc95a",
}
REPORT = {
    "platform": "linux-x86-64", "mode": "report", "summary": "DRIFT",
    "results": [
        {"test": "bram", "part": "xc7a35tcpg236", "status": "DRIFT",
         "findings": [], "notes": ["fmax_mhz: 470 -> 400 (-14.9%, worse)"]},
        {"test": "carry64", "part": "xc7a35tcpg236", "status": "OK",
         "findings": [], "notes": []},
    ],
}


def compose_upstream(info=UPSTREAM_INFO, reports=(REPORT,), main=True):
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        (root / "BUILD-INFO.json").write_text(json.dumps(info), encoding="utf-8")
        (root / "BUILD-INFOS.md").write_text(PER_PACKAGE, encoding="utf-8")
        args = [sys.executable, str(BODY_SCRIPT), str(root / "BUILD-INFO.json"),
                str(root / "BUILD-INFOS.md")]
        if main:
            args += ["--main-revisions", str(REPO / "nix/revisions.json")]
        paths = []
        for number, report in enumerate(reports):
            path = root / f"report-{number}.json"
            path.write_text(json.dumps(report), encoding="utf-8")
            paths.append(str(path))
        if paths:
            args += ["--drift", *paths]
        result = subprocess.run(args, capture_output=True, text=True, check=False)
    return result.returncode, result.stdout, result.stderr


class UpstreamBodyTests(unittest.TestCase):
    def test_it_says_what_it_is_first(self):
        code, body, error = compose_upstream()
        self.assertEqual(code, 0, error)
        self.assertTrue(body.startswith(
            "**UPSTREAM nightly: built from openXC7 HEAD (nextpnr-xilinx `c68c1358`, "
            "prjxray-db `517d66a3`, prjxray `9553f1ad`, fasm `2f57ccb1`); "
            "not a stable release.**"), body[:300])

    def test_the_assets_carry_the_date_of_the_tag(self):
        _, body, _ = compose_upstream()
        self.assertIn("| `openxc7-toolchain-linux-x86-64-20261001.tgz` |", body)
        self.assertIn("/releases/download/upstream-2026-10-01/SHA256SUMS", body)

    def test_each_revision_is_set_next_to_the_main_line(self):
        _, body, _ = compose_upstream()
        main = json.loads((REPO / "nix/revisions.json").read_text())
        old = main["prjxray-db"]["rev"]
        self.assertIn(f"`{old[:12]}` | [changes](https://github.com/openXC7/prjxray-db/"
                      f"compare/{old}...517d66a383676cb971177ea92b0ff3b6ea6e8690) |", body)

    def test_it_carries_the_drift(self):
        _, body, _ = compose_upstream()
        self.assertIn("### Changes against the main-line baselines", body)
        self.assertIn("| linux-x86-64 | 2 | 1 | 0 | 1 | 0 |", body)
        self.assertIn("| linux-x86-64 | bram/xc7a35tcpg236 | DRIFT | "
                      "fmax_mhz: 470 -> 400 (-14.9%, worse) |", body)
        self.assertNotIn("carry64", body)

    def test_no_drift_says_so(self):
        quiet = {**REPORT, "results": [REPORT["results"][1]]}
        _, body, _ = compose_upstream(reports=(quiet,))
        self.assertIn("No metric moved beyond its tolerance on any platform.", body)

    def test_it_is_never_offered_for_promotion(self):
        _, body, _ = compose_upstream()
        self.assertNotIn("### Pre-release note", body)
        self.assertNotIn("make-pre-release-stable", body)
        self.assertIn("### Upstream nightly note", body)
        # and the promotion rewrite leaves it as it is
        self.assertEqual(trim(body), body)

    def test_it_says_how_many_upstream_builds_are_kept(self):
        # cleanup-old-prereleases keeps five, then the new one is published
        _, body, _ = compose_upstream()
        self.assertIn("Every day this line builds", body)
        self.assertIn("the newest six `upstream-*` releases", body)
        self.assertNotIn("Every night", body)

    def test_it_needs_the_main_line_to_compare_with(self):
        code, _, error = compose_upstream(main=False)
        self.assertEqual(code, 1)
        self.assertIn("--main-revisions", error)

    def test_a_dated_body_has_no_upstream_header(self):
        _, body, _ = compose()
        self.assertNotIn("UPSTREAM", body)
        self.assertNotIn("Changes against the main-line baselines", body)


if __name__ == "__main__":
    unittest.main()

"""Tests for package hygiene: no build-host Nix traces, hidden wrappers, or
legacy environment script in packaged trees."""

import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import pack.components as components
from pack.relocate import sanitize_python_tree, sanitize_site_packages_shebangs

REPO = Path(__file__).resolve().parent.parent


class TestFasmAndHiddenFiles(unittest.TestCase):

    def test_install_components_does_not_process_fasm_binaries(self):
        """fasm is a Python library, not a shipped CLI; process_binaries('fasm')
        used to copy Nix's makeWrapper bin/fasm and hidden .fasm-wrapped."""
        seen = []
        with mock.patch.object(components, "copy_python"), \
             mock.patch.object(components, "process_binaries",
                               side_effect=seen.append), \
             mock.patch.object(components, "run_phase3_nextpnr_xilinx"), \
             mock.patch.object(components, "run_phase3_fasm") as p3_fasm, \
             mock.patch.object(components, "run_phase3_prjxray"), \
             mock.patch.object(components, "ToolWrapper") as tw, \
             mock.patch("shutil.copy"), \
             mock.patch.object(components, "write_access"), \
             mock.patch.object(Path, "chmod"), \
             mock.patch.object(Path, "stat"):
            with tempfile.TemporaryDirectory() as tmp:
                old = Path.cwd()
                try:
                    os.chdir(tmp)
                    with redirect_stdout(io.StringIO()):
                        components.install_components()
                finally:
                    os.chdir(old)
        self.assertNotIn("fasm", seen)
        self.assertEqual(seen, ["nextpnr-xilinx", "fasm2frames"])
        p3_fasm.assert_called_once()
        tw.assert_called_once_with("xc7pll")

    def test_phase1_and_phase2_skip_hidden_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            bindir = Path(tmp) / "store-bin"
            bindir.mkdir()
            real = bindir / "tool"
            hidden = bindir / ".tool-wrapped"
            real.write_text("#!/usr/bin/env python3\nprint('ok')\n",
                            encoding="utf-8")
            hidden.write_text("#!/usr/bin/env python3\nprint('hidden')\n",
                              encoding="utf-8")
            copied = []
            wrapped = []

            class FakeWrapper:
                def __init__(self, name):
                    self.name = name
                def add_exec(self):
                    pass
                def add_exec_python(self):
                    wrapped.append(self.name)
                def get_path(self):
                    return Path(tmp) / "nonexistent"
                def write_bin(self):
                    pass

            with mock.patch("shutil.which", return_value=str(real)), \
                 mock.patch.object(components, "is_elf", return_value=False), \
                 mock.patch.object(components, "is_python_script",
                                   return_value=True), \
                 mock.patch.object(components, "copy_exec",
                                   side_effect=lambda name, *a: copied.append(name)), \
                 mock.patch.object(components, "write_access"), \
                 mock.patch.object(components, "python_shebang_add"), \
                 mock.patch.object(components, "ToolWrapper", FakeWrapper):
                with redirect_stdout(io.StringIO()):
                    components.run_phase1("tool")
                    components.run_phase2("tool")

            self.assertEqual(copied, ["tool"])
            self.assertEqual(wrapped, ["tool"])


class TestPythonSanitization(unittest.TestCase):

    def test_sanitize_python_tree_fixes_subprocess_and_drops_nix_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            pydir = Path(tmp) / "lib" / "python3.12"
            pycache = pydir / "__pycache__"
            sp = pydir / "site-packages"
            sp_cache = sp / "__pycache__"
            pycache.mkdir(parents=True)
            sp_cache.mkdir(parents=True)

            sub = pydir / "subprocess.py"
            sub.write_text(
                "unix_shell = ('/system/bin/sh' if hasattr(sys, 'getandroidapilevel') "
                "else '/nix/store/vpvy79k1qq02p1vyqjk6nb89gwhxqvyb-bash-5.2p32/bin/sh')\n",
                encoding="utf-8",
            )
            stale_pyc = pycache / "subprocess.cpython-312.pyc"
            stale_pyc.write_bytes(b"stale")

            (sp / "sitecustomize.py").write_text("# nix hook\n", encoding="utf-8")
            (sp_cache / "sitecustomize.cpython-312.pyc").write_bytes(b"x")
            (sp / "_sysconfigdata__linux_x86_64-linux-gnu.py").write_text(
                "build_time_vars = {'CC': '/nix/store/x/bin/gcc'}\n",
                encoding="utf-8",
            )
            (sp_cache / "_sysconfigdata__linux_x86_64-linux-gnu.cpython-312.pyc").write_bytes(b"x")
            (sp / "keep.py").write_text("x = 1\n", encoding="utf-8")

            # Simulate read-only /nix/store permissions on dirs and files.
            for p in (sub, stale_pyc, sp / "sitecustomize.py",
                      sp_cache / "sitecustomize.cpython-312.pyc",
                      sp / "_sysconfigdata__linux_x86_64-linux-gnu.py",
                      sp_cache / "_sysconfigdata__linux_x86_64-linux-gnu.cpython-312.pyc"):
                p.chmod(0o444)
            for d in (pycache, sp_cache, sp, pydir):
                d.chmod(0o555)
            try:
                sanitize_python_tree(pydir)
            finally:
                for d in (pydir, pycache, sp, sp_cache):
                    if d.exists():
                        d.chmod(0o755)

            got = sub.read_text(encoding="utf-8")
            self.assertIn("else '/bin/sh'", got)
            self.assertNotIn("/nix/store", got)
            self.assertFalse((sp / "sitecustomize.py").exists())
            self.assertFalse((sp_cache / "sitecustomize.cpython-312.pyc").exists())
            self.assertFalse((sp / "_sysconfigdata__linux_x86_64-linux-gnu.py").exists())
            self.assertFalse(
                (sp_cache / "_sysconfigdata__linux_x86_64-linux-gnu.cpython-312.pyc").exists()
            )
            self.assertTrue((sp / "keep.py").exists())

    def test_sanitize_site_packages_shebangs(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "prjxray"
            pkg.mkdir()
            lms = pkg / "lms_solver.py"
            lms.write_text(
                "#!/nix/store/pgb120-python3-3.12.5/bin/python3\n"
                "import math\n",
                encoding="utf-8",
            )
            plain = pkg / "util.py"
            plain.write_text("#!/usr/bin/env python3\nimport os\n", encoding="utf-8")

            sanitize_site_packages_shebangs(pkg)

            self.assertEqual(
                lms.read_text(encoding="utf-8"),
                "#!/usr/bin/env python3\nimport math\n",
            )
            self.assertEqual(
                plain.read_text(encoding="utf-8"),
                "#!/usr/bin/env python3\nimport os\n",
            )


class TestEnvironmentAndWindowsHygiene(unittest.TestCase):

    def test_legacy_environment_script_is_removed(self):
        self.assertFalse((REPO / "config" / "environment").exists())

    def test_windows_derivation_strips_nix_host_traces(self):
        text = (REPO / "nix" / "windows" / "default.nix").read_text(encoding="utf-8")
        self.assertIn("sitecustomize.py", text)
        self.assertIn("_sysconfigdata__*.py", text)
        self.assertIn("sed -i '1s|^#!/nix/store/.*|#!/usr/bin/env python3|'", text)


class TestHygieneGate(unittest.TestCase):

    def _make_clean_pkg(self, root: Path, platform: str):
        for d in ("bin", "lib/python3.12/site-packages/prjxray", "libexec", "share"):
            (root / d).mkdir(parents=True, exist_ok=True)
        (root / "BUILD-INFO.json").write_text("{}\n", encoding="utf-8")
        (root / "libexec" / "fasm2frames").write_text(
            "#!/usr/bin/env python3\nimport sys\n", encoding="utf-8"
        )
        (root / "libexec" / "bit2fasm").write_text(
            "#!/usr/bin/env python3\nimport sys\n", encoding="utf-8"
        )
        (root / "lib/python3.12/site-packages/prjxray/lms_solver.py").write_text(
            "#!/usr/bin/env python3\npass\n", encoding="utf-8"
        )
        if platform == "windows-amd64":
            (root / "bin" / "fasm2frames.cmd").write_text(
                "@echo off\r\n", encoding="utf-8"
            )
        else:
            (root / "bin" / "fasm2frames").write_text(
                "#!/usr/bin/env bash\nexec \"$release_topdir_abs\"/libexec/tabbypy3 \"$@\"\n",
                encoding="utf-8",
            )
            (root / "lib/python3.12/subprocess.py").write_text(
                "unix_shell = '/bin/sh'\n", encoding="utf-8"
            )
            # Allowlisted inert CPython stdlib files must pass.
            (root / "lib/python3.12/_sysconfigdata__linux_x86_64-linux-gnu.py").write_text(
                "build_time_vars = {'CC': '/nix/store/aaaa-gcc/bin/gcc'}\n",
                encoding="utf-8",
            )
            (root / "lib/python3.12/mimetypes.py").write_text(
                "knownfiles = ['/nix/store/bbbb-mailcap/etc/mime.types']\n",
                encoding="utf-8",
            )

    def test_clean_packages_pass_all_platforms(self):
        from pack.hygiene import check_package

        for plat in ("linux-x86-64", "darwin-arm64", "windows-amd64"):
            with tempfile.TemporaryDirectory() as tmp:
                pkg = Path(tmp)
                self._make_clean_pkg(pkg, plat)
                errors = check_package(pkg, platform=plat, check_elf=False)
                self.assertEqual(errors, [], f"{plat}: {errors}")

    def test_catches_environment_hidden_files_and_nix_traces(self):
        from pack.hygiene import check_package

        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp)
            self._make_clean_pkg(pkg, "linux-x86-64")
            (pkg / "environment").write_text("export PATH=/tmp\n", encoding="utf-8")
            (pkg / "bin" / ".fasm-wrapped").write_text("#!/usr/bin/env bash\n", encoding="utf-8")
            (pkg / "libexec" / ".fasm-wrapped").write_text("#!/usr/bin/env python3\n", encoding="utf-8")
            (pkg / "bin" / "fasm").write_text(
                "#!/usr/bin/env bash\nexec /nix/store/aaaa-fasm/bin/.fasm-wrapped\n",
                encoding="utf-8",
            )
            (pkg / "libexec" / "fasm2frames").write_text(
                "#!/usr/bin/env python3\n#!/nix/store/bbbb-python3/bin/python3\n",
                encoding="utf-8",
            )
            (pkg / "lib/python3.12/subprocess.py").write_text(
                "unix_shell = '/nix/store/cccc-bash/bin/sh'\n", encoding="utf-8"
            )
            (pkg / "lib/python3.12/site-packages/sitecustomize.py").write_text(
                "# nix hook\n", encoding="utf-8"
            )
            (pkg / "lib/python3.12/site-packages/_sysconfigdata__linux_x86_64-linux-gnu.py").write_text(
                "x = '/nix/store/dddd/lib'\n", encoding="utf-8"
            )
            (pkg / "lib/python3.12/site-packages/prjxray/lms_solver.py").write_text(
                "#!/nix/store/bbbb-python3/bin/python3\n", encoding="utf-8"
            )
            (pkg / "lib/python3.12/unallowlisted.py").write_text(
                "p = '/nix/store/eeee-foo/bar'\n", encoding="utf-8"
            )

            errors = check_package(pkg, platform="linux-x86-64", check_elf=False)
            joined = "\n".join(errors)
            for expected in (
                "unexpected root entries: environment",
                "hidden entries in bin/: .fasm-wrapped",
                "hidden entries in libexec/: .fasm-wrapped",
                "build-host path in bin/fasm",
                "build-host path in libexec/fasm2frames",
                "build-host path in lib/python3.12/subprocess.py",
                "sitecustomize.py present",
                "_sysconfigdata__linux_x86_64-linux-gnu.py present",
                "build-host path in lib/python3.12/site-packages/prjxray/lms_solver.py",
                "build-host path in lib/python3.12/unallowlisted.py",
            ):
                self.assertIn(expected, joined)

    def test_windows_rejects_stdlib_sysconfigdata_without_allowlist(self):
        from pack.hygiene import check_package

        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp)
            self._make_clean_pkg(pkg, "windows-amd64")
            (pkg / "lib/python3.12/site-packages/_sysconfigdata__linux_x86_64-linux-gnu.py").write_text(
                "x = '/nix/store/aaaa/lib'\n", encoding="utf-8"
            )
            errors = check_package(pkg, platform="windows-amd64", check_elf=False)
            self.assertTrue(any("_sysconfigdata__" in e for e in errors), errors)

    def test_parse_loader_list_allows_packaged_interp_and_rejects_store_targets(self):
        from pack.hygiene import parse_loader_list

        clean = (
            "\tlinux-vdso.so.1 (0x00007fff0000)\n"
            "\tlibc.so.6 => /tmp/pkg/lib/openxc7/libc.so.6 (0x00007f000)\n"
            "\t/nix/store/aaaa-glibc/lib/ld-linux-x86-64.so.2 => "
            "/tmp/pkg/libexec/ld-linux-x86-64.so.2 (0x00007f100)\n"
        )
        self.assertEqual(parse_loader_list(clean, "/tmp/pkg/"), [])

        bad = (
            "\tlibfoo.so.1 => /nix/store/bbbb-foo/lib/libfoo.so.1 (0x00007f200)\n"
            "\tlibbar.so.2 => not found\n"
            "\tlibbaz.so.3 => /usr/lib/x86_64-linux-gnu/libbaz.so.3 (0x00007f300)\n"
        )
        errs = parse_loader_list(bad, "/tmp/pkg/")
        self.assertEqual(len(errs), 3, errs)
        self.assertIn("/nix/store", errs[0])
        self.assertIn("not found", errs[1])
        self.assertIn("outside package", errs[2])


if __name__ == "__main__":
    unittest.main()

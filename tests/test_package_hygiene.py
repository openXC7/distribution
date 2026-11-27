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

            sanitize_python_tree(pydir)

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


if __name__ == "__main__":
    unittest.main()

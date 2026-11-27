"""Package hygiene checks for L1 (scripts/validate-package.sh).

Verifies that an extracted openXC7 package carries no build-host paths
(/nix/store, /build, user home directories) in scripts, Python packages,
or dynamic library dependencies, and has only the expected root entries
and no hidden files in bin/ or libexec/.

Run directly by validate-package.sh:

    python3 -m pack.hygiene <package-dir> --platform <linux-x86-64|darwin-arm64|windows-amd64>
"""

import argparse
import fnmatch
import os
import re
import subprocess
import sys
from pathlib import Path

from . import PRIVATE_LIB

EXPECTED_ROOT_ENTRIES = frozenset({
    "BUILD-INFO.json",
    "bin",
    "lib",
    "libexec",
    "share",
})

# Build-host path patterns that must never leak into shipped scripts or
# package metadata.
BUILD_HOST_RE = re.compile(
    r"(/nix/store/[^\s'\"`<>()\[\]]+"
    r"|/build/[^\s'\"`<>()\[\]]*"
    r"|/home/[^\s'\"`<>()\[\]]*"
    r"|/Users/[^\s'\"`<>()\[\]]*"
    r"|/root/[^\s'\"`<>()\[\]]*"
    r"|/var/folders/[^\s'\"`<>()\[\]]*"
    r"|/private/tmp/nix-build[^\s'\"`<>()\[\]]*)"
)

# Explicit allowlist of known inert files inside the bundled CPython stdlib
# (lib/python3.12/, Linux and macOS only). Every entry is inert at runtime:
#
# - _sysconfigdata__*.py: CPython build-time configure variables (used only
#   when compiling C extensions); never executed by toolchain tools.
# - config-3.12-*/*: CPython C-extension build Makefile and helper scripts
#   (install-sh, makesetup, python-config.py); never invoked at runtime.
# - mimetypes.py: nixpkgs appends a /nix/store/...-mailcap/etc/mime.types
#   entry to knownfiles; mimetypes skips missing files and no shipped tool
#   imports it.
# - ctypes/macholib/fetch_macholib: unused upstream stdlib script whose
#   shebang nixpkgs rewrote to /nix/store/.../bin/sh.
# - ntpath.py, token.py, html/entities.py, re/_casefix.py,
#   test/support/__init__.py, idlelib/*: upstream CPython docstrings,
#   comments, and unit-test literals (e.g. '/Users/Barney', '/home/foo',
#   'Tools/build/generate_token.py'), not build-host paths.
STDLIB_INERT_ALLOWLIST = (
    "lib/python3.12/_sysconfigdata__*.py",
    "lib/python3.12/config-3.12-*/*",
    "lib/python3.12/mimetypes.py",
    "lib/python3.12/ctypes/macholib/fetch_macholib",
    "lib/python3.12/ntpath.py",
    "lib/python3.12/token.py",
    "lib/python3.12/html/entities.py",
    "lib/python3.12/re/_casefix.py",
    "lib/python3.12/test/support/__init__.py",
    "lib/python3.12/idlelib/*",
)

# Linux ELF dynamic headers:
# - DT_NEEDED must be bare sonames (no '/' and no '/nix/store').
# - DT_RPATH must not reference '/nix/store'.
# - PT_INTERP and DT_RUNPATH carry Nix store paths from nixpkgs builds,
#   which are INERT because every bin/* ELF wrapper invokes
#   libexec/ld-linux-x86-64.so.2 --inhibit-cache --inhibit-rpath ""
#   --library-path "$release_topdir_abs"/lib/openxc7 (enforced separately
#   by validate-package.sh and by the loader --list check below).
ELF_INERT_HEADERS_REASON = (
    "ELF PT_INTERP and DT_RUNPATH are inert: every bin/* wrapper execs "
    "libexec/ld-linux-x86-64.so.2 with --inhibit-cache --inhibit-rpath ''"
)


def _is_allowlisted_stdlib(rel: str) -> bool:
    return any(fnmatch.fnmatch(rel, pat) for pat in STDLIB_INERT_ALLOWLIST)


def check_root_and_hidden(pkg: Path, allow_legacy_root: str = "") -> list:
    """Check package root entries and reject hidden files in root, bin/, libexec/."""
    errors = []
    allowed = set(EXPECTED_ROOT_ENTRIES)
    if allow_legacy_root:
        allowed.add(allow_legacy_root)

    actual = {entry.name for entry in pkg.iterdir()}
    unexpected = sorted(actual - allowed)
    if unexpected:
        errors.append(
            f"unexpected root entries: {', '.join(unexpected)} "
            f"(expected subset of {', '.join(sorted(allowed))})"
        )

    for subdir in ("bin", "libexec"):
        d = pkg / subdir
        if not d.is_dir():
            continue
        hidden = sorted(e.name for e in d.iterdir() if e.name.startswith("."))
        if hidden:
            errors.append(
                f"hidden entries in {subdir}/: {', '.join(hidden)}"
            )

    return errors


def check_text_hygiene(pkg: Path, platform: str) -> list:
    """Scan scripts and Python files for build-host paths and Nix hooks."""
    errors = []

    # 1. Nix site-packages hooks that must never ship on any platform.
    sp = pkg / "lib" / "python3.12" / "site-packages"
    if sp.is_dir():
        if (sp / "sitecustomize.py").exists():
            errors.append(
                "lib/python3.12/site-packages/sitecustomize.py present "
                "(Nix NIX_PYTHONPATH hook)"
            )
        for stray in sorted(sp.glob("_sysconfigdata__*.py")):
            errors.append(
                f"{stray.relative_to(pkg).as_posix()} present "
                "(build-host sysconfig leaked into site-packages)"
            )

    # 2. Scan bin/, libexec/, and lib/python3.12/ text files.
    scan_roots = [pkg / "bin", pkg / "libexec", pkg / "lib" / "python3.12"]
    for root in scan_roots:
        if not root.is_dir():
            continue
        for dirpath, _dirnames, filenames in os.walk(root):
            for name in sorted(filenames):
                path = Path(dirpath) / name
                if path.is_symlink() or not path.is_file():
                    continue
                rel = path.relative_to(pkg).as_posix()
                if rel.endswith(".pyc") or rel.endswith(".whl"):
                    continue
                try:
                    data = path.read_bytes()
                except OSError as exc:
                    errors.append(f"cannot read {rel}: {exc}")
                    continue
                # Skip binary files (ELF, Mach-O, PE, archives, etc.).
                if b"\x00" in data[:8192]:
                    continue
                text = data.decode("utf-8", errors="replace")
                matches = sorted(set(BUILD_HOST_RE.findall(text)))
                if not matches:
                    continue
                if platform != "windows-amd64" and _is_allowlisted_stdlib(rel):
                    continue
                sample = ", ".join(matches[:3])
                more = f" (+{len(matches) - 3} more)" if len(matches) > 3 else ""
                errors.append(f"build-host path in {rel}: {sample}{more}")

    return errors


def _is_elf(path: Path) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    try:
        with path.open("rb") as fh:
            return fh.read(4) == b"\x7fELF"
    except OSError:
        return False


def parse_loader_list(stdout: str, pkg_prefix: str) -> list:
    """Return errors for unresolved or out-of-package libs in ld-linux --list.

    Checks the resolved target (right of ``=>``, or the sole path token when
    there is no ``=>``). A binary's PT_INTERP appears on the left of ``=>``
    (e.g. ``/nix/store/.../ld-linux => <pkg>/libexec/ld-linux``) and is inert
    when resolved to the packaged loader.
    """
    errors = []
    for line in stdout.splitlines():
        s = line.strip()
        if not s:
            continue
        if "not found" in s:
            errors.append(f"has unresolved dependency: {s}")
            continue
        if "=>" in s:
            rhs = s.split("=>", 1)[1].strip()
            target = rhs.split()[0] if rhs else ""
        else:
            target = s.split()[0]
        if target.startswith("/nix/store"):
            errors.append(f"resolved dependency into /nix/store: {s}")
        elif target.startswith("/") and not target.startswith(pkg_prefix):
            errors.append(f"resolved dependency outside package: {s}")
    return errors


def check_linux_elf_deps(pkg: Path) -> list:
    """Verify Linux ELF dynamic dependencies do not reference /nix/store."""
    errors = []
    loader = pkg / "libexec" / "ld-linux-x86-64.so.2"
    priv_lib = pkg / PRIVATE_LIB

    # 1. Inspect DT_NEEDED and DT_RPATH of every ELF in libexec/, PRIVATE_LIB,
    #    and lib/python3.12/.
    elf_roots = [pkg / "libexec", priv_lib, pkg / "lib" / "python3.12"]
    for root in elf_roots:
        if not root.is_dir():
            continue
        for dirpath, _dirnames, filenames in os.walk(root):
            for name in sorted(filenames):
                path = Path(dirpath) / name
                if not _is_elf(path):
                    continue
                rel = path.relative_to(pkg).as_posix()
                res = subprocess.run(
                    ["readelf", "-d", str(path)],
                    capture_output=True, text=True, check=False,
                )
                if res.returncode != 0:
                    errors.append(f"readelf failed on {rel}: {res.stderr.strip()}")
                    continue
                for line in res.stdout.splitlines():
                    if "(NEEDED)" in line:
                        m = re.search(r"\[([^\]]+)\]", line)
                        if m and ("/" in m.group(1) or "/nix/store" in m.group(1)):
                            errors.append(
                                f"ELF {rel} has path-qualified DT_NEEDED: {m.group(1)}"
                            )
                    elif "(RPATH)" in line and "/nix/store" in line:
                        errors.append(
                            f"ELF {rel} has /nix/store DT_RPATH: {line.strip()}"
                        )

    # 2. Ask the packaged loader how it resolves every runtime ELF we ship
    #    (libexec executables, PRIVATE_LIB libraries, fasm parser, _ctypes).
    if not loader.is_file():
        errors.append("missing packaged loader libexec/ld-linux-x86-64.so.2")
        return errors

    runtime_elfs = []
    for p in sorted((pkg / "libexec").iterdir()):
        if p.name != "ld-linux-x86-64.so.2" and _is_elf(p):
            runtime_elfs.append(p)
    if priv_lib.is_dir():
        for p in sorted(priv_lib.iterdir()):
            if _is_elf(p):
                runtime_elfs.append(p)
    parser_dir = pkg / "lib" / "python3.12" / "site-packages" / "fasm" / "parser"
    if parser_dir.is_dir():
        for p in sorted(parser_dir.glob("*.so")):
            if _is_elf(p):
                runtime_elfs.append(p)
    dynload = pkg / "lib" / "python3.12" / "lib-dynload"
    if dynload.is_dir():
        for p in sorted(dynload.glob("_ctypes.*.so")):
            if _is_elf(p):
                runtime_elfs.append(p)

    pkg_prefix = str(pkg.resolve()) + "/"
    for elf in runtime_elfs:
        rel = elf.relative_to(pkg).as_posix()
        res = subprocess.run(
            [
                str(loader),
                "--inhibit-cache",
                "--inhibit-rpath", "",
                "--library-path", str(priv_lib),
                "--list", str(elf),
            ],
            capture_output=True, text=True, check=False,
        )
        if res.returncode != 0:
            errors.append(
                f"packaged loader --list failed on {rel}: {res.stderr.strip()}"
            )
            continue
        for err in parse_loader_list(res.stdout, pkg_prefix):
            errors.append(f"ELF {rel} {err}")

    return errors


def check_package(pkg: Path, platform: str, allow_legacy_root: str = "",
                  check_elf: bool = True) -> list:
    """Run all hygiene checks on *pkg* and return a list of error strings."""
    pkg = Path(pkg).resolve()
    errors = []
    errors.extend(check_root_and_hidden(pkg, allow_legacy_root=allow_legacy_root))
    errors.extend(check_text_hygiene(pkg, platform=platform))
    if check_elf and platform == "linux-x86-64":
        errors.extend(check_linux_elf_deps(pkg))
    return errors


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Check openXC7 package hygiene.")
    parser.add_argument("package_dir", type=Path)
    parser.add_argument(
        "--platform",
        choices=("linux-x86-64", "darwin-arm64", "windows-amd64"),
        required=True,
    )
    parser.add_argument(
        "--allow-legacy-root",
        default="",
        help="Legacy root parts index filename allowed on older published packages.",
    )
    parser.add_argument(
        "--skip-elf",
        action="store_true",
        help="Skip Linux ELF loader checks (for unit tests without real ELFs).",
    )
    args = parser.parse_args(argv)
    errors = check_package(
        args.package_dir,
        platform=args.platform,
        allow_legacy_root=args.allow_legacy_root,
        check_elf=not args.skip_elf,
    )
    if errors:
        for err in errors:
            print(f"hygiene: {err}", file=sys.stderr)
        return 1
    print(f"hygiene: OK ({args.platform})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

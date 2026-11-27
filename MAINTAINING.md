# Maintaining openXC7/distribution

How the packages are built, tested and released. For what a package is and
how to use it, see the [README](README.md).

- [Repository layout](#repository-layout)
- [Building from source](#building-from-source)
- [How a package is tested](#how-a-package-is-tested)
- [Bumping a component](#bumping-a-component)
- [Releases](#releases)
- [Package internals](#package-internals)

## Repository layout

| Path | What it is |
|---|---|
| `flake.nix`, `nix/` | The Nix build: every package, the packaging shell and the Windows cross build |
| `nix/revisions.json` | The four source revisions, the only place they are written |
| `chipdb-parts.json` | The part manifest: family → base parts. One chipdb file is built per die |
| `openxc7-pack.py`, `pack/` | The packer: a thin command line over the `pack/` modules, unit-tested in `tests/` |
| `macpack.py` | The macOS step of the packer: relocates the Mach-O libraries, then signs them |
| `xc7pll` | The PLL calculator |
| `KNOWN-ISSUES.md` | Known issues, copied into the text of each dated release |
| `scripts/` | The checks you can run locally, and the release tooling |
| `e2e/` | The end-to-end run over every part of the manifest |
| `regress/` | The regression suite: tests, baselines and locked third-party demos |
| `example/`, `config/basys3.xdc` | The Basys 3 design that the Windows end-to-end check builds |
| `.github/workflows/`, `.github/actions/` | CI and the release actions |
| `spike/` | Reference recipes from the Windows port and the Mach-O relocation experiment |

## Building from source

Every input of the build is fixed in the Nix flake. Linux and macOS
packages are built natively on their own machines. The Windows package is
cross-compiled from Linux, because Nix does not run on Windows.

### Linux and macOS

```bash
nix develop .#pack                        # the packaging shell
python3.12 openxc7-pack.py                # -> openxc7-toolchain-<platform>-<date>.tgz
python3.12 openxc7-pack.py --no-chipdb    # a local tree with the tools only
```

The first `nix develop` builds the whole toolchain and takes a while.
Later ones start in seconds.

The default pack is the release pack. It generates the chipdb file of
every die in the manifest and ships them in
`share/nextpnr/himbaechel/xilinx/`, next to the parts inventory.

`--no-chipdb` (or `OPENXC7_NO_CHIPDB=1`) leaves a `README.txt` in that
directory instead of the chipdb files. It is for local work on the tools.

### The chipdb

Generating the chipdb is the slow step. For each die it runs the uarch's
generator, then `bbasm`:

- The generator is `himbaechel/uarch/xilinx/gen/xilinx_gen.py`, from the
  same nextpnr source the package is built from. The packaging shell
  exports its path as `NEXTPNR_XILINX_CHIPDB_GEN`.
- Its peak memory per die runs from about 1 GiB (`xc7s25`) to about
  12 GiB (`xc7z100`). `pack/chipdb.py` holds the table, in MiB.

The `.bin` files are the same on every platform, byte for byte. So they
can be generated once and reused with `OPENXC7_CHIPDB_SEED`.

| Variable | Meaning |
|---|---|
| `OPENXC7_PACK_DATE` | The package date (`YYYY-MM-DD`), instead of today |
| `OPENXC7_CHIPDB_SEED` | A directory of chipdb files to reuse. It must hold the `chipdb-id.txt` of this toolchain |
| `OPENXC7_CHIPDB_JOBS` | How many dies are generated at once (default 1) |
| `OPENXC7_CHIPDB_MEM_GB` | The memory budget for those jobs (default 14, so `xc7z045` and `xc7z100` never run together) |
| `OPENXC7_NO_CHIPDB` | `1` packs the tools only, like `--no-chipdb` |
| `OPENXC7_PARTS_INDEX` | The document to embed as `share/nextpnr/himbaechel/xilinx/XILINX-PARTS-INVENTORY.json` |
| `OPENXC7_BUILD_INFO` | The `BUILD-INFO.json` to embed (written by `scripts/build-info.sh`) |

> **Caveat:** after you change a toolchain revision, remove `dist/` before
> packing (`chmod -R u+w dist && rm -rf dist`). A chipdb file built for
> another revision of nextpnr or of the database does not work, and
> nextpnr cannot always tell. The identity stamp, `chipdb-id.txt`, is what
> stops the packer from reusing one.

### Windows (cross-compiled from Linux)

```bash
nix build .#packages.x86_64-linux.openxc7-windows-amd64-tools
```

The result is a tree with the tools only, without the chipdb. In CI, the
`windows-package.yml` workflow copies in the chipdb files and
`chipdb-id.txt` from the `chipdb.yml` job, embeds the parts inventory that
job wrote, writes `BUILD-INFO.json` and makes the tarball.

To do the same by hand:

```bash
cp -aL result package-win && chmod -R u+w package-win
CHIPDB=package-win/share/nextpnr/himbaechel/xilinx
mkdir -p $CHIPDB
cp /path/to/chipdb-bins/*.bin /path/to/chipdb-bins/chipdb-id.txt $CHIPDB/
cp /path/to/XILINX-PARTS-INVENTORY.json $CHIPDB/
CHIPDB_SOURCE=generated CHIPDB_ID="$(cat $CHIPDB/chipdb-id.txt)" \
  bash scripts/build-info.sh windows-amd64 YYYY-MM-DD \
  openxc7-toolchain-windows-amd64-YYYYMMDD.tgz package-win/BUILD-INFO.json
tar czhf openxc7-toolchain-windows-amd64-YYYYMMDD.tgz --mode=u+w -C package-win .
```

`nextpnr-xilinx.exe` is the same uarch as the Linux and macOS binaries.
The hard parts of the cross build are explained in
`nix/windows/default.nix`.

## How a package is tested

### L1, the package gate

`scripts/validate-package.sh` checks a package **inside its tarball**,
never the freshly built tree.

```bash
scripts/validate-package.sh <package.tgz>
scripts/validate-package.sh <package.tgz> --wine
scripts/validate-package.sh <package.tgz> --parts "xc7a35tcpg236" --keep
scripts/validate-package.sh <tools-only-tree-or-tarball> --chipdb-dir <bins>
```

It checks:

- the layout of the package, its root entries (`BUILD-INFO.json`, `bin`,
  `lib`, `libexec`, `share`), and that `bin/` and `libexec/` carry no
  hidden files;
- that scripts, `site-packages/`, bundled `subprocess.py`, and ELF/Mach-O
  dependencies carry no build-host paths (`/nix/store`, `/build`, user
  directories), with an explicit allowlist in `pack/hygiene.py` for inert
  CPython stdlib build metadata;
- that the chipdb directory holds one file for the die of every built
  part, and no other;
- that `chipdb-id.txt` matches the inventory's `chipdb-id`, and that the
  inventory sits next to the chipdb files and nowhere else;
- that `nextpnr-xilinx` opens its chipdb for every built part, from
  `--device` alone (`e2e/accept-parts.py`);
- that `--version` of the packaged `nextpnr-xilinx` matches the revision
  in `nix/revisions.json`;
- on macOS, the ad-hoc signature, and that no Mach-O file still points
  into `/nix/store` or another build-host path;
- an **end-to-end run for every part of the manifest**
  (`e2e/run-parts.sh`).

Because the build runner still has `/nix/store` mounted, `linux-package.yml`
also runs `scripts/verify-no-nix.sh` inside a plain `ubuntu:22.04` container
with no `/nix`: it extracts the tarball, exercises every executable in `bin/`,
checks bundled Python `subprocess(shell=True)`, and builds a bitstream
end-to-end.

The end-to-end run takes a design from synthesis to a bitstream. Its
`--report` must carry fmax and utilisation. `fasm2frames` must not print a
single warning.

`--chipdb-dir` only fills a `--no-chipdb` tree. A release package already
carries its chipdb, and the flag is then ignored.

A package published before the inventory moved next to the chipdb files
carries it at its root. L1 and `scripts/asset-check.sh` still read it
there, and say so ("legacy location", or "legacy name" for
`XILINX-PARTS-INDEX.json`).

### L2, the regression suite

`regress/` holds small declarative tests, one folder and one `test.json`
each, in `regress/tests/`. They run real designs through the whole flow on
every packaged family.

Each run is compared with a baseline per platform,
`regress/baselines/<platform>.json`. It compares fmax, utilisation and
router time.

- A drift beyond tolerance fails the gate.
- A clocked design whose `--report` carries no fmax fails too. That is the
  number `apio report` reads.
- `--report-only` lists the drift (status `DRIFT`) without failing. The
  upstream nightly runs it that way.

```bash
scripts/fetch-demos.sh                     # third-party sources at their locked revision
scripts/regress.sh <package.tgz>           # the whole catalogue
scripts/regress.sh <pkg> --test srl --json report.json
scripts/regress.sh <pkg> --report-only     # drift is reported, not failed
scripts/regress.sh <tools-only-pkg> --chipdb-dir <bins>
```

[`regress/README.md`](regress/README.md) is the catalogue, and explains
how to add a test.

### Static checks

`test.yaml` runs these on every commit:

- the unit tests, `pytest tests/`;
- `bash -n` on the shell scripts in `scripts/` and `e2e/`;
- `scripts/check-workflows.py`: the inputs and outputs passed between
  workflows and local actions;
- `scripts/check-artifacts.py`: every artifact a job downloads is uploaded
  by some job;
- `scripts/check-terminology.sh`.

## Bumping a component

The four source revisions are written in one file, `nix/revisions.json`.
For each source it records:

- the GitHub `owner` and `repo`;
- the `rev`;
- the `hash` Nix checks it against;
- whether the fetch includes `submodules`.

The `.nix` files read it. So do `scripts/build-info.sh`,
`scripts/release-body.py` and `scripts/validate-package.sh`.

`scripts/upstream-revisions.py` moves every entry to the newest commit of
its repository and computes the hash. The upstream nightly runs it. By
hand, keep only the entry you mean to bump.
`scripts/upstream-revisions.py --verify` recomputes the hash of every
revision in the file.

| Component | Entry in `nix/revisions.json` | What follows |
|---|---|---|
| nextpnr-xilinx | `nextpnr` (and `version` in `nix/nextpnr-xilinx.nix`) | The chipdb identity changes, and every die is generated again. Compare the regression suite's FASM with the previous engine, then record the new baselines |
| prjxray-db | `prjxray-db` | The chipdb identity changes, and every die is generated again. Run the full flow on every part whose data changed |
| prjxray | `prjxray` | The file is part of the chipdb identity, so the chipdb files are generated again (byte for byte the same). L1 and L2 must not change |
| fasm | `fasm` | As for prjxray |
| yosys | `YOSYS_RELEASE_TAG` in `.github/workflows/build-pre-release.yaml` | See below |

### Bumping yosys

1. Set `YOSYS_RELEASE_TAG` to the YosysHQ oss-cad-suite release to test
   against. It is the only place the tag is written.
   `scripts/ci-install-oss-cad-suite.sh` installs it by that tag.
   It has no default, and it refuses a suite on disk that is another
   release. `scripts/build-info.sh` reads the package's
   `yosys-release-tag` from the installed suite.
2. Dispatch `build-pre-release` on the branch.
3. If the new yosys synthesises differently, L2 fails on metric drift.
   That is the gate working. Review the drift. Then record the new numbers
   with `scripts/regress-baseline-from-report.py`, from the
   `regress-report-<platform>` artifacts of that run.
4. A consumer that checks the tag, such as apio, has to move its own
   yosys to the same release. Agree the bump with it first.

## Releases

### Workflows

| Workflow | What it does |
|---|---|
| `test.yaml` | On every commit: builds nextpnr-xilinx, prjxray and fasm on Linux and macOS, and the Windows tools tree cross-compiled from Linux. Runs the launchers on a real Windows runner. Runs the static checks |
| `build-pre-release.yaml` | Every day at 00:00 UTC, and on dispatch: the chipdb once, the three platforms in parallel, then the dated pre-release |
| `build-upstream-nightly.yaml` | Every day at 02:00 UTC, and on dispatch: the same steps over the newest code of every openXC7 repository, L2 in report mode, then the `upstream-<date>` pre-release |
| `chipdb.yml` | Generates the chipdb, one file per die, three at a time under a memory budget. Writes the identity stamp and the parts inventory |
| `linux-package.yml`, `darwin-package.yml`, `windows-package.yml` | Build one platform's package with those chipdb files inside, then run L1 (plus the container check without Nix on Linux) and L2 (Windows under wine) |
| `make-pre-release-stable.yaml` | By hand: checks a release again (`scripts/asset-check.sh --full`) and marks it stable. Also makes it latest when asked |

The platform and chipdb workflows can only be called by another workflow.
`build-pre-release.yaml` starts the dated line, and
`build-upstream-nightly.yaml` the upstream one. To get a tested package of
any branch, dispatch `build-pre-release.yaml` on that branch.

### The dated line

Every day, `build-pre-release` publishes a **pre-release** whose tag is
the UTC date, such as `2026-11-27`. It publishes only after every platform
is green.

It carries six assets: the three tarballs, `XILINX-PARTS-INVENTORY.json`,
`BUILD-INFO.json` and `SHA256SUMS`. The README describes them under
[The release contract](README.md#for-packagers-the-release-contract).

`scripts/asset-check.sh <tag>` checks a published release against the
naming rule. Only the newest five dated pre-releases are kept.

### The upstream line

Every day at 02:00 UTC, `build-upstream-nightly` builds the newest commit
of the default branch of four repositories:

- `openXC7/nextpnr`;
- `openXC7/prjxray-db`;
- `openXC7/prjxray`;
- `openxc7/fasm`.

It writes those revisions into `nix/revisions.json` and commits that on a
branch `upstream/<date>`. It builds that commit through the same steps,
with the same yosys.

L1 and the end-to-end run gate as on the dated line. L2 runs with
`--report-only`: the drift against the dated line's baselines goes into
the release text, under "Changes against the main-line baselines", and
does not fail the build.

It publishes the pre-release **`upstream-<date>`**, with the same six
assets. Its text opens with the revisions it was built from, next to the
dated line's. Its tag is on the commit that records them, so building it
again builds the same sources. Then the branch is deleted.

It keeps its own newest five. It is never stable nor latest:
`make-pre-release-stable` refuses the tag.

### Stable and latest

A release is kept by marking it stable. `make-pre-release-stable` does
that after checking every asset again. It also drops the "Pre-release
note" from the release text.

`latest` is a separate choice: the workflow's `latest` input, off by
default. The repository's latest release is the newest one a consumer
should use, so it moves only when a release is ready for that.

Before a stable release, update `KNOWN-ISSUES.md`.
`scripts/release-body.py` copies it into the release text, and leaves the
section out when the file holds nothing but comments.

### Rebuilding today's tag

`build-pre-release` replaces a same-tag **pre-release** only at the end of
the run, after every platform is green. The tag points at nothing for
about 50 seconds.

Do not delete the release by hand before dispatching. That leaves the tag
pointing at nothing for hours.

1. If the release is stable, mark it as a pre-release first. A stable tag
   makes the run fail on purpose. If it is a pre-release, leave it.
2. Dispatch `build-pre-release.yaml` with that date.
3. When the run is green, mark it stable again with
   `make-pre-release-stable.yaml`, if it was stable.

Never delete `latest`, nor a release that a consumer names.

### Running the workflows on a fork

The workflows run on a fork as they do here. They publish the dated
pre-release on the fork itself.

The release actions are local copies (see
[`.github/actions/README.md`](.github/actions/README.md)). So a fork needs
no other repository. The only setting it needs is to let Actions write:
Settings → Actions → Workflow permissions → Read and write.

## Package internals

**Linux and macOS libraries.** The shared libraries the tools load live
in `lib/openxc7/`. `lib/` itself holds only directories, `lib/python3.12/`
and `lib/openxc7/`. That keeps those names out of a `PATH` search through
`lib/` ([apio#1116](https://github.com/FPGAwars/apio/issues/1116)).

**Linux wrappers.** Each tool in `bin/` is a shell wrapper. It runs
`libexec/ld-linux-x86-64.so.2` with `--library-path` set to
`lib/openxc7/`. The loader sits next to the binaries because it is the
file the kernel runs: nextpnr reads `/proc/self/exe` and looks for
`../share/nextpnr` from there.

**macOS.** Each Mach-O file carries an `LC_RPATH` to `lib/openxc7/`, at
its own depth. It is ad-hoc signed after the relocation (`macpack.py`).

**Apple clang.** Apple clang rejects one call in the xilinx FASM writer
that GCC accepts: a `std::string` passed to the variadic `log_error`. The
derivation adds `-Wno-non-pod-varargs` on macOS only, so the sources stay
as upstream wrote them.

**Windows.** Every `.exe` carries the mingw C++ runtime inside
(`-static`), so the package ships no DLL. Its `bin` and `lib` can come
before oss-cad-suite's on the `PATH` without hiding the runtime DLLs that
oss-cad-suite's tools look for there. The Python launchers are described
in the README, under [Windows](README.md#windows).

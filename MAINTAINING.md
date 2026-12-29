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
- It reads the whole prjxray-db, the one `nextpnr-xilinx` installs, not the
  package's copy. That copy has only the families of the manifest, and the
  generator takes the timings of `kintex7` from `artix7` and `virtex7`.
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
  YOSYS_RELEASE_TAG=YYYY-MM-DD \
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
- `--report-only` lists the drift (status `DRIFT`) without failing. Both
  release lines run it that way: the dated line turns the report into the
  `l2-state` and `l2-drift` checks of `VALIDATION.json`
  (`scripts/validation.py`), the upstream nightly into its text.

The baselines were recorded with one yosys, the **reference yosys**: the
oss-cad-suite release in `regress/lock.json` (`oss-cad-suite.release`).
A dated release is validated with the suite of its own date, so its
drift against the baselines is the drift of that yosys.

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
| yosys | nothing: each dated release pairs with the YosysHQ release of its date | See below |

Bump one component at a time, with the reference yosys: dispatch
`build-pre-release` on the bump branch with `date` set to the reference
release of `regress/lock.json`. The drift it reports is then the bump's
alone.

### Moving the reference yosys

The dated line follows YosysHQ by itself. What stays fixed is the
reference yosys, the release the baselines were recorded with
(`regress/lock.json`, `oss-cad-suite.release`); `test.yaml` runs the
Windows launchers with it. Move it when the drift of new dates has become
noise:

1. On a branch, set `oss-cad-suite.release` to the new reference date.
2. Dispatch `build-pre-release` on the branch with that `date`. A branch
   publishes nothing.
3. Review the drift in its `regress-report-<platform>` artifacts, then
   record the new numbers with `scripts/regress-baseline-from-report.py`
   from those artifacts, for the three platforms.
4. Commit the lock and the baselines together.

## Releases

### Workflows

| Workflow | What it does |
|---|---|
| `test.yaml` | On every commit: builds nextpnr-xilinx, prjxray and fasm on Linux and macOS, and the Windows tools tree cross-compiled from Linux. Runs the launchers on a real Windows runner. Runs the static checks |
| `build-pre-release.yaml` | Scheduled every four hours, and on dispatch: pairs with the newest YosysHQ oss-cad-suite release; when there is one to build, the chipdb once, the three platforms in parallel, the launchers on Windows, then the dated pre-release with its `VALIDATION.json`. A `pass` is checked again (`scripts/asset-check.sh --full`) and published as a release, and as latest when it is the newest `pass` |
| `build-upstream-nightly.yaml` | Every day (scheduled at 02:00 UTC), and on dispatch: the same steps over the newest code of every openXC7 repository, L2 in report mode, then the `upstream-<date>` pre-release |
| `relaunch-macos.yaml` | Scheduled every hour, and on dispatch (`dry-run` only says what it would do): runs macOS again in the newest run of the two workflows above on `main`, when GitHub had no machine for it ([Schedule](#schedule)) |
| `chipdb.yml` | Generates the chipdb, one file per die, three at a time under a memory budget. Writes the identity stamp and the parts inventory |
| `linux-package.yml`, `darwin-package.yml`, `windows-package.yml` | Build one platform's package with those chipdb files inside, then run L1 (plus the container check without Nix on Linux) and L2 (Windows under wine) |
| `make-pre-release-stable.yaml` | By hand, for a release that was not published by itself (a `warn` a maintainer tried, a date demoted for a rebuild): refuses a release whose verdict is fail, checks it again (`scripts/asset-check.sh --full`) and marks it stable. Also makes it latest when asked, which can move latest back to an older date |
| `revise-validation.yaml` | By hand: lowers the verdict of a dated release, with a reason. The release goes back to a pre-release; if it was latest, latest moves to the newest other `pass` |
| `windows-native.yml` | The launchers on a real Windows runner; called by `test.yaml` (reference yosys) and `build-pre-release` (the release's yosys) |

The platform and chipdb workflows can only be called by another workflow.
`build-pre-release.yaml` starts the dated line, and
`build-upstream-nightly.yaml` the upstream one. To get a tested package of
any branch, dispatch `build-pre-release.yaml` on that branch.

### The dated line

Each release of YosysHQ's oss-cad-suite gets a dated release here, with
the same date `D`, built from `main` and validated with the suite `D`
(README, Dates). It is published **whatever the validation found**, with
`VALIDATION.json` and the verdict on the first line of its text; a
`fail` also goes into the title, and the run then ends red after
publishing. Only a package that does not build stops the release. Every
date is published as a pre-release; a `pass` then becomes a release, and
latest, in the same run ([Stable and latest](#stable-and-latest)).

`scripts/yosys-pairing.py choose` decides what each run does:

1. `D` is the newest YosysHQ release published so far.
2. If one of the three suites (`linux-x64`, `darwin-arm64`,
   `windows-x64`) is not on `D` yet, wait: YosysHQ uploads them one by one,
   up to 9.5 hours apart, and some never come. After 12 hours `D` is built
   anyway, and the checks that need the missing suite say `not-validated`.
3. If this repository already has `D` with a `VALIDATION.json`, or as a
   stable release, nothing to do. A pre-release `D` from before the pairing
   is replaced.
4. If two runs on `main` already failed since `D` was published, stop: it
   is not retried until the next YosysHQ release, or a dispatch. A run that
   only lacked a machine does not count ([Schedule](#schedule)).
5. Otherwise, build `D`.

It carries seven assets: the three tarballs, `XILINX-PARTS-INVENTORY.json`,
`BUILD-INFO.json`, `SHA256SUMS` and `VALIDATION.json`. The README describes
them under [The release contract](README.md#for-packagers-the-release-contract).

`scripts/asset-check.sh <tag>` checks a published release against the
naming rule. Every dated release is kept.

The pairing starts with the first YosysHQ release after it reached `main`.
The dated releases before it were built every night with oss-cad-suite
`2026-11-22` and carry no `VALIDATION.json`.

### Schedule

`build-pre-release` is scheduled every four hours, at minute 17. GitHub
starts far fewer: in the first three days of this schedule on `main`
(13 to 15 December 2026) it started 3 of the 17, and both paired dates
of those days were built by a dispatch. It also starts
scheduled runs late: for this repository's daily runs at 00:00 and 02:00
since September 2026 the median delay was 5.5 hours, and the longest 22
hours. YosysHQ publishes at any hour, and one release came 1.6 hours after
the one before. Replayed over the YosysHQ releases since September, one run
a day would have left out several dates; one every four hours left out only
the date that the next release replaced 1.6 hours later. Most runs find
nothing to build and end in about a minute.

A date that fails twice is not retried: on a bad day that is two full
builds and then a minute every four hours. A run that failed only because
GitHub had no machine for a job is not counted: its date is built again
until it comes out or YosysHQ publishes the next one.

GitHub sometimes has no arm64 macOS machine. It cancels the job after about
15 minutes, before its first step (`runner_id` 0 in the API), and the run
ends red with Linux and Windows built. `relaunch-macos` looks every hour at
the newest run on `main` of the dated line and of the upstream line, and
runs only that job and the ones after it again
(`gh run rerun <id> --failed`), up to 12 attempts in the 24 hours after the
run was created. It leaves the run alone when anything else failed, when
somebody cancelled it, when another run of that workflow is running or
waiting, when `main` has moved since, or when its release exists.
`scripts/relaunch-macos.py --dry-run` says what it would do now, and why.
Runs on other branches are relaunched by hand.

### Lowering a verdict

A problem found after a date was published (a user report, a board test)
is recorded on that date: dispatch `revise-validation.yaml` with the tag,
the new verdict (`warn` or `fail`) and the reason. It appends the revision
to `VALIDATION.json`, uploads it again, and rewrites the first line of the
text and, for a `fail`, the title.

The release goes back to a pre-release, since only a `pass` is a release
by itself. If it is the latest release, latest first moves to the newest
other date whose verdict is `pass` (`scripts/latest-release.py`). If
there is none, the workflow refuses before it changes anything: move
`latest` by hand first (`make-pre-release-stable` with `latest`, on a
release from before the pairing, for example).

It only lowers a verdict. To raise one, validate again (Rebuilding a date).

### The upstream line

Every day, `build-upstream-nightly` builds the newest commit of the
default branch of four repositories:

- `openXC7/nextpnr`;
- `openXC7/prjxray-db`;
- `openXC7/prjxray`;
- `openxc7/fasm`.

It is scheduled at 02:00 UTC, and GitHub starts it hours late.

It writes those revisions into `nix/revisions.json` and commits that on a
branch `upstream/<date>`. It builds that commit through the same steps,
with the reference YosysHQ release of the baselines (`regress/lock.json`),
and its text names it. Its drift against the baselines is therefore the
newest openXC7 code alone; each new yosys is measured on the dated line,
on the main-line engine.

L1 and the end-to-end run gate as on the dated line. L2 runs with
`--report-only`: the drift against the dated line's baselines goes into
the release text, under "Changes against the main-line baselines", and
does not fail the build.

It publishes the pre-release **`upstream-<date>`**, with the same six
assets. Its text opens with the revisions it was built from, next to the
dated line's. Its tag is on the commit that records them, so building it
again builds the same sources. Then the branch is deleted.

Before it publishes, it deletes all but its own newest five, so six are
listed. It is never stable nor latest:
`make-pre-release-stable` refuses the tag.

### Stable and latest

A dated release whose verdict is `pass` is published by the run that
built it, in its last step:

1. `scripts/asset-check.sh <date> --full` checks the published release
   again, every package downloaded and checked inside: the check that a
   promotion by hand makes. It is tried twice.
2. If it fails, the verdict is lowered to `fail` with that reason (a
   revision in `VALIDATION.json`, by `build-pre-release`), the title and
   the first line follow, the release stays a pre-release and the run
   ends red.
3. Otherwise the release stops being a pre-release, and it becomes latest
   if `scripts/latest-release.py built <date>` says so: no newer date has
   the verdict `pass`, and the current latest is not a newer date.

`scripts/latest-release.py` reads the verdict from the `VALIDATION.json`
each release publishes, never from the pre-release flag. The text of a
`pass` has no "Pre-release note": it is final from the start. A `warn` or
a `fail` keeps the note, stays a pre-release and does not move latest.

`make-pre-release-stable` is for the rest, by hand: a `warn` a maintainer
has tried for real, or a date that was demoted for a rebuild. It checks
every asset again, refuses a `fail`, marks the release stable and drops
the "Pre-release note" from its text. Its `latest` input, off by
default, also makes it the latest release; that is how latest moves back
to an older date, until the next `pass` moves it on.

The releases from before the pairing, with no `VALIDATION.json`, are
never chosen nor changed.

Before a stable release, update `KNOWN-ISSUES.md`.
`scripts/release-body.py` copies it into the release text, and leaves the
section out when the file holds nothing but comments.

### Rebuilding a date

A rebuild is a deliberate act, by hand. It validates again and publishes a
new `VALIDATION.json` with an empty `revisions` list: the old record
described the old packages.

1. If the release is the latest, move `latest` to another release first
   (`make-pre-release-stable` with `latest`).
2. If the release is stable, mark it as a pre-release. A stable tag
   makes the run fail on purpose. If it is a pre-release, leave it.
3. Dispatch `build-pre-release.yaml` on `main` with that `date`. It
   replaces the pre-release only at the end of the run, after every package
   is built: the tag points at nothing for about 50 seconds.
4. With a `pass` it comes back as a release, and as latest if it is the
   newest `pass` and the latest is not newer. A rebuilt older date does
   not take latest back. With a `warn` it stays a pre-release: promote it
   by hand again if a maintainer had.

Do not delete the release by hand before dispatching: that leaves the tag
pointing at nothing for hours. Never delete `latest`, nor a release that a
consumer names.

A dispatch on any other branch builds and validates and publishes nothing:
`VALIDATION.json` and the release text it would have published are the
`release-preview` artifact of the run.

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

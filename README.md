# openXC7 toolchain distribution

Ready-to-use packages of the [openXC7](https://github.com/openXC7)
toolchain for **Xilinx 7-series FPGAs**: Artix-7, Kintex-7, Spartan-7 and
the programmable logic of Zynq-7000.

A package takes a synthesised design to a bitstream. It holds place and
route, bitstream generation and the device databases those tools need.

There is one package per platform: Linux x86-64, macOS on Apple Silicon
and Windows x64. Every package is built with [Nix](https://nixos.org) and
tested before it is published.

This repository does not develop the tools. It builds, tests and
publishes them.

- [What is in a package](#what-is-in-a-package)
- [Supported devices](#supported-devices)
- [Install](#install)
- [Use](#use)
- [Report a problem](#report-a-problem)
- [For packagers: the release contract](#for-packagers-the-release-contract)
- [Contributing](#contributing)
- [Credits](#credits)

## What is in a package

| Tool | What it does | From |
|---|---|---|
| `nextpnr-xilinx` | Places and routes the netlist; writes the FASM file and a JSON report with timing and utilisation | [openXC7/nextpnr](https://github.com/openXC7/nextpnr) |
| `fasm2frames` | Turns the FASM file into configuration frames | [openXC7/prjxray](https://github.com/openXC7/prjxray), with [openxc7/fasm](https://github.com/openxc7/fasm) |
| `xc7frames2bit` | Turns the frames into a bitstream | openXC7/prjxray |
| `bitread`, `bit2fasm` | Read a bitstream back, as frames or as FASM | openXC7/prjxray |
| `xc7patch` | Applies frame changes to an existing bitstream | openXC7/prjxray |
| `xc7pll` | Computes PLL settings and writes a ready-to-use Verilog module | this repository |
| `bbasm` | Assembles chipdb files, which only a build of the package needs (Linux and macOS packages only) | openXC7/nextpnr |

The package also carries data:

- **The chipdb files**, in `share/nextpnr/himbaechel/xilinx/`. There is one
  `chipdb-<die>.bin` per die. `nextpnr-xilinx` finds the right one from
  the part name alone.
- **The Project X-Ray database**, in `share/nextpnr/external/prjxray-db/`,
  from [openXC7/prjxray-db](https://github.com/openXC7/prjxray-db).
  `fasm2frames` and `xc7frames2bit` read it.
- **`XILINX-PARTS-INVENTORY.json`**, next to the chipdb files: every part
  the database knows, and whether this release builds it.
- **`BUILD-INFO.json`**, at the root: the revisions the package was built
  from and the yosys release it was tested with.

Synthesis is not in the package. It comes from yosys (see
[Install](#install)).

| Platform | Package | Notes |
|---|---|---|
| Linux x86-64 | `linux-x86-64` | Carries its own Python for `fasm2frames`, `bit2fasm` and `xc7pll` |
| macOS, Apple Silicon | `darwin-arm64` | Carries its own Python, like Linux. The binaries are ad-hoc signed |
| Windows x64 | `windows-amd64` | Carries no Python. Its Python tools need one on the `PATH` (see [Windows](#windows)) |

The Linux package of release `2026-11-27` is a 171 MB download and takes
1.7 GB once extracted.

## Supported devices

Each package ships the Project X-Ray database of four families and one
chipdb file per die. All the devices and packages of a die share its file:
an xc7a35t, for example, is an xc7a50t die.

| Family | Die (chipdb) | Devices | Packages |
|---|---|---|---|
| Artix-7 | xc7a50t | xc7a35t, xc7a50t | `cpg236`, `csg324`, `csg325`, `fgg484`, `ftg256` |
| Artix-7 | xc7a100t | xc7a100t | `csg324`, `fgg484`, `fgg676`, `ftg256` |
| Artix-7 | xc7a200t | xc7a200t | `fbg484`, `fbg676`, `fbv484`, `fbv676`, `ffg1156`, `ffv1156`, `sbg484`, `sbv484` |
| Kintex-7 | xc7k70t | xc7k70t | `fbg484`, `fbg676`, `fbv484`, `fbv676` |
| Kintex-7 | xc7k160t | xc7k160t | `fbg484`, `fbg676`, `fbv484`, `fbv676`, `ffg676`, `ffv676` |
| Kintex-7 | xc7k325t | xc7k325t | `ffg676`, `ffg900` |
| Spartan-7 | xc7s25 | xc7s25 | `csga225`, `csga324`, `ftgb196` |
| Spartan-7 | xc7s50 | xc7s50 | `csga324`, `fgga484`, `ftgb196` |
| Spartan-7 | xc7s100 | xc7s75, xc7s100 | `fgga484`, `fgga676` |
| Zynq-7000 (PL) | xc7z010 | xc7z007s, xc7z010 | `clg225`, `clg400` |
| Zynq-7000 (PL) | xc7z015 | xc7z015 | `clg485` |
| Zynq-7000 (PL) | xc7z020 | xc7z020 | `clg400`, `clg484` |
| Zynq-7000 (PL) | xc7z030 | xc7z030 | `fbg484`, `fbg676`, `fbv484`, `fbv676`, `ffg676`, `ffv676`, `sbg485`, `sbv485` |
| Zynq-7000 (PL) | xc7z045 | xc7z035, xc7z045 | `fbg676`, `fbv676`, `ffg676`, `ffg900`, `ffv676`, `ffv900` |
| Zynq-7000 (PL) | xc7z100 | xc7z100 | `ffg900`, `ffg1156`, `ffv900`, `ffv1156` |

The speed grades of each part are in `XILINX-PARTS-INVENTORY.json`. In
release `2026-11-27` it lists 313 parts, and 257 of them are built.

A part with `"generated": false` in the inventory is known to the database
but not built by this release.

Zynq-7000 support covers the programmable logic (PL) only. The toolchain
writes the fabric bitstream, which you load over JTAG. The ARM processor
system boots on its own.

The list comes from one file, `chipdb-parts.json`. The packer, the
Windows build and the CI checks all read it.

**Boards.** A board works when its part is built. Every Xilinx board that
[apio](https://github.com/FPGAwars/apio) defines has a built part. Among
them:

- Digilent Arty A7-35T and A7-100T, Arty S7-25 and S7-50, Basys 3,
  Cmod A7-35T, Nexys A7-50T and A7-100T;
- Digilent Zybo Z7-10 and Z7-20, PYNQ-Z1, PYNQ-Z2 and ZedBoard (PL only);
- Alchitry Au and Au+, Alinx AX7035, Colorlight i9+, MicroPhase A7-Lite,
  Numato Mimas A7, QMTECH XC7A100T, ZXTRES, ZXTRES+ and ZXTRES++.

## Install

### Which release

Take the release marked **Latest** on the
[releases page](https://github.com/openXC7/distribution/releases). It is
always a stable release.

The other releases are:

- **Dated pre-releases** (tag `YYYY-MM-DD`): built every night. Only the
  newest five are kept.
- **Upstream builds** (tag `upstream-YYYY-MM-DD`): built every night from
  the newest code of every openXC7 repository. They are for following the
  project, not for real work.

### The yosys you need

Synthesis comes from [yosys](https://github.com/YosysHQ/yosys), through a
release of [YosysHQ's oss-cad-suite](https://github.com/YosysHQ/oss-cad-suite-build).

Each release is tested with one oss-cad-suite release, and names it:

- the release text says **"Requires yosys: YosysHQ oss-cad-suite
  `<tag>`"**;
- each package's `BUILD-INFO.json` gives it as `yosys-release-tag`.

Use that release. Place and route depends on the netlist that yosys
writes, and another yosys may write a different one.

### Linux and macOS

1. Download the package for your platform and `SHA256SUMS` from the
   release. For example, for Linux and release `2026-11-27`:

   ```sh
   curl -LO https://github.com/openXC7/distribution/releases/download/2026-11-27/openxc7-toolchain-linux-x86-64-20261127.tgz
   curl -LO https://github.com/openXC7/distribution/releases/download/2026-11-27/SHA256SUMS
   ```

2. Check the download:

   ```sh
   sha256sum -c --ignore-missing SHA256SUMS            # Linux
   shasum -a 256 -c --ignore-missing SHA256SUMS        # macOS
   ```

3. Extract it into a new directory:

   ```sh
   mkdir openxc7
   tar xzf openxc7-toolchain-linux-x86-64-20261127.tgz -C openxc7
   ```

4. Put its `bin` directory on your `PATH`:

   ```sh
   export PATH="$PWD/openxc7/bin:$PATH"
   ```

5. Install the oss-cad-suite release that the release text names, and put
   its `bin` directory on your `PATH` too.

6. Check that the tools answer:

   ```sh
   nextpnr-xilinx --version
   ```

On macOS, download with `curl` as above. A browser marks the download as
quarantined, `tar` passes the mark on to every extracted file, and macOS
then refuses to run the tools. To clear the mark:

```sh
xattr -dr com.apple.quarantine openxc7
```

### Windows

1. Download `openxc7-toolchain-windows-amd64-<YYYYMMDD>.tgz` and
   `SHA256SUMS` from the release.

2. Check the download. In `cmd`, this prints the SHA-256, which must match
   the line of `SHA256SUMS` for that file:

   ```bat
   certutil -hashfile openxc7-toolchain-windows-amd64-20261127.tgz SHA256
   ```

3. Extract it into a new directory, with the `tar` that comes with
   Windows:

   ```bat
   mkdir openxc7
   tar xzf openxc7-toolchain-windows-amd64-20261127.tgz -C openxc7
   ```

4. Put the package's `bin` directory on your `PATH`.

5. Install the oss-cad-suite release that the release text names. Put its
   `bin` **and `lib`** directories on your `PATH`.

6. Check that the tools answer:

   ```bat
   nextpnr-xilinx --version
   ```

The Windows package carries no Python. Its `fasm2frames`, `bit2fasm` and
`xc7pll` are `.cmd` launchers that look for one, in this order:

1. the program named by the `OPENXC7_PYTHON` environment variable;
2. `python3`;
3. `python`;
4. `py -3`.

The Python must be 3.8 or newer. The oss-cad-suite has a `python3.exe` in
its `lib` directory: that is the one the launchers find when `lib` is on
the `PATH`.

## Use

This example blinks an LED on a Digilent Arty A7-35T, whose part is
`xc7a35tcsg324-1`. Run it in the directory where you made `openxc7/`.

`top.v`:

```verilog
module top(input wire clk, output wire led);
    reg [24:0] count = 0;
    always @(posedge clk) count <= count + 1;
    assign led = count[24];
endmodule
```

`top.xdc` (the board's 100 MHz clock is on E3, its LED LD4 on H5):

```
set_property PACKAGE_PIN E3 [get_ports clk]
set_property IOSTANDARD LVCMOS33 [get_ports clk]
create_clock -period 10.000 [get_ports clk]
set_property PACKAGE_PIN H5 [get_ports led]
set_property IOSTANDARD LVCMOS33 [get_ports led]
```

The four steps:

```sh
# 1. Synthesis (yosys)
yosys -p 'synth_xilinx -arch xc7 -top top; write_json top.json' top.v

# 2. Place and route
nextpnr-xilinx --device xc7a35tcsg324-1 \
  -o xdc=top.xdc -o fasm=top.fasm --json top.json --report report.json

# 3. FASM to configuration frames
DB=openxc7/share/nextpnr/external/prjxray-db/artix7
fasm2frames --part xc7a35tcsg324-1 --db-root $DB top.fasm > top.frames

# 4. Frames to bitstream
xc7frames2bit --part_file $DB/xc7a35tcsg324-1/part.yaml \
  --part_name xc7a35tcsg324-1 --frm_file top.frames --output_file top.bit
```

Notes:

- `--device` takes the full part name, speed grade included.
  `nextpnr-xilinx` finds the chipdb file by itself.
- `DB` points at the database directory of the part's family: `artix7`,
  `kintex7`, `spartan7` or `zynq7`.
- `report.json` holds the maximum frequency of each clock and the
  utilisation.
- The commands are written for a POSIX shell. In Windows `cmd`, write
  `set DB=...` and `%DB%`, and end a continued line with `^` instead of
  `\`.
- The package has no programmer. To load `top.bit`, use a tool such as
  [openFPGALoader](https://github.com/trabucayre/openFPGALoader).

`xc7pll` writes a PLL module for you. For a 25 MHz clock from the 100 MHz
input:

```sh
xc7pll -i 100 -o 25            # a Verilog module
xc7pll -i 100 -o 25 --report   # the settings as a table
```

## Report a problem

- A problem with a package, its contents or a release: open an issue
  [here](https://github.com/openXC7/distribution/issues).
- A problem in a tool itself (a crash, a wrong bitstream, a missing
  feature): open it in the tool's repository, such as
  [openXC7/nextpnr](https://github.com/openXC7/nextpnr/issues) or
  [openXC7/prjxray](https://github.com/openXC7/prjxray/issues).

If you are not sure, open it here. Include the release tag, your platform
and the commands you ran.

Known issues of a release are listed in its release text. They come from
[`KNOWN-ISSUES.md`](KNOWN-ISSUES.md).

## For packagers: the release contract

Anything that can download a GitHub release asset can use these releases.
Nothing here depends on a particular consumer.

### Assets

Each release has six assets:

| Asset | What it is |
|---|---|
| `openxc7-toolchain-linux-x86-64-<YYYYMMDD>.tgz` | The Linux package |
| `openxc7-toolchain-darwin-arm64-<YYYYMMDD>.tgz` | The macOS package |
| `openxc7-toolchain-windows-amd64-<YYYYMMDD>.tgz` | The Windows package |
| `XILINX-PARTS-INVENTORY.json` | The parts inventory, the same document every package carries |
| `BUILD-INFO.json` | What the three packages share (revisions, yosys tag, chipdb identity, commit, run), plus each package's file name and build time |
| `SHA256SUMS` | The SHA-256 of the other five assets |

### Naming

Every name comes from the tag. Tag `2026-11-27` gives the assets
`openxc7-toolchain-<platform>-20261127.tgz` at that release. The tag is
the UTC date of the run that built the release.

An upstream build, tag `upstream-2026-11-27`, has the same six assets,
named by the same date.

### Stable and latest

- A dated release starts as a pre-release. Only the newest five dated
  pre-releases are kept; the upstream builds keep their own five.
- A release is kept by marking it **stable**. The
  `make-pre-release-stable` workflow checks every asset again before it
  does that.
- **Latest** is a separate choice, made by hand. It is always the newest
  release a consumer should use.
- Upstream builds are never stable and never latest.

Name a stable release in your configuration. A pre-release disappears
after five newer ones.

### The yosys tag

Each release names the oss-cad-suite release it was tested with, as
described in [The yosys you need](#the-yosys-you-need). A consumer that
installs yosys too should install that release.

### The parts inventory

`XILINX-PARTS-INVENTORY.json` lives in the package at
`share/nextpnr/himbaechel/xilinx/`, next to the chipdb files.

Its `parts` are keyed by the full part name, such as `xc7a200tfbg484-3`
(device, package and speed grade). Each entry has:

| Field | Meaning | Example |
|---|---|---|
| `family` | The database directory of the part | `artix7` |
| `base-part` | The part without its speed grade | `xc7a200tfbg484` |
| `speed` | The speed grade | `3` |
| `generated` | `true` when this release builds the part | `true` |
| `part-num` | The part in the form of apio's FPGA definitions, upper case, without the temperature letter | `XC7A200T-3FBG484` |
| `size` | The size of the device, in the same form | `200k` |

`part-num` and `size` are for information only:

- `size` is the number in the device name for Artix-7, Kintex-7 and
  Spartan-7 (`xc7a35t`: `35k`).
- For Zynq-7000 it is the count of programmable logic cells from Xilinx
  DS190 (`xc7z020`: `85k`).

An entry names no chipdb file. Which file serves a part is the engine's
business: `nextpnr-xilinx` finds it from `--device`.

The top level carries the `schema` number, the `chipdb-id` (the identity
of the chipdb set) and the part counts.

The schema number is the contract with a reader. Today it is 8. Any
change to the keys gives a new number.

Older packages, published before the inventory moved next to the chipdb
files, carry it at their root:

- from release `2026-10-05`, under the same name;
- before that, as `XILINX-PARTS-INDEX.json`.

Up to release `2026-10-01`, the chipdb files themselves were in
`chipdb/`. The inventory named each file, and `nextpnr-xilinx` took it
with `--chipdb`.

[`pack/parts_index.py`](pack/parts_index.py) owns the inventory's format,
name and location, and holds the validator every check here uses.

### Package layout notes

- Every platform package has the same five entries at its root: `bin/`,
  `lib/`, `libexec/`, `share/` and `BUILD-INFO.json`. There is no
  `environment` script to source: put `bin/` on your `PATH`.
- On Linux and macOS, the shared libraries are in `lib/openxc7/`. `lib/`
  itself holds only directories, so a `PATH` that includes `lib/` picks
  up no file from it.
- The Windows `.exe` files carry their C++ runtime inside. The package
  ships no DLL, so its `bin` and `lib` can come first on the `PATH`
  without hiding another tool's DLLs.

### An example: apio

[apio](https://github.com/FPGAwars/apio) installs this toolchain as its
`openxc7` package. Its packaging repository,
[FPGAwars/tools-openxc7](https://github.com/FPGAwars/tools-openxc7), takes
one release of this repository by its tag. It republishes the three
packages under apio's names (`apio-openxc7-<platform>-<YYYYMMDD>.tgz`),
with apio's own `BUILD-INFO.json`.

After installing, apio checks that its oss-cad-suite package and its
openxc7 package name the same `yosys-release-tag`.

## Contributing

Pull requests and issues are welcome.

[`MAINTAINING.md`](MAINTAINING.md) explains how the packages are built and
tested, how a source revision is updated and how a release is published.
The package gate, the regression suite and the static checks are scripts
you can run locally.

Its main sections:

- [Building from source](MAINTAINING.md#building-from-source)
- [How a package is tested](MAINTAINING.md#how-a-package-is-tested)
- [Bumping a component](MAINTAINING.md#bumping-a-component) and
  [Bumping yosys](MAINTAINING.md#bumping-yosys)
- [Releases](MAINTAINING.md#releases) and
  [Rebuilding today's tag](MAINTAINING.md#rebuilding-todays-tag)

## Credits

The toolchain is the work of the [openXC7 project](https://github.com/openXC7)
and its community. It builds on
[Project X-Ray](https://github.com/f4pga/prjxray),
[nextpnr](https://github.com/YosysHQ/nextpnr) and
[Yosys](https://github.com/YosysHQ/yosys). All credit for the tools
belongs to their authors.

Everyone who has contributed to this repository is in its history and in
GitHub's list of contributors.

This repository descends from
[FPGAwars/tools-openxc7](https://github.com/FPGAwars/tools-openxc7) and
[cavearr/toolchain-openxc7-releases](https://github.com/cavearr/toolchain-openxc7-releases),
and carries their full history.

Releases up to the stable `2026-11-19`, built before the move to openXC7
in November 2026, are at
[cavearr/toolchain-openxc7-releases](https://github.com/cavearr/toolchain-openxc7-releases/releases).

## License

GPL-3.0 (see [`LICENSE`](LICENSE)). The packages include third-party tools
and components, each under its own license.

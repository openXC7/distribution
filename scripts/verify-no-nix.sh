#!/usr/bin/env bash
#
# verify-no-nix.sh -- validate a Linux openXC7 tarball inside an environment
# without /nix (e.g., a plain Ubuntu container).
#
# Why this exists: the build runner still has /nix/store mounted from the Nix
# build step, so a wrapper or script that hardcodes a /nix/store path can
# silently succeed there. Running inside a container without /nix catches any
# host-store leakage at execution time.
#
# Usage (inside a container without /nix):
#   bash scripts/verify-no-nix.sh <package.tgz> <oss-cad-suite-dir> <repo-dir>

set -euo pipefail

if [ $# -ne 3 ]; then
    echo "usage: verify-no-nix.sh <package.tgz> <oss-cad-suite-dir> <repo-dir>" >&2
    exit 2
fi

TARBALL="$1"
SUITE="$2"
REPO="$3"

fail() { echo "❌ verify-no-nix: $*" >&2; exit 1; }
ok()   { echo "✅ verify-no-nix: $*"; }

# Refuse to pass if /nix exists: the whole point is to run without a Nix store.
if [ -e /nix ]; then
    fail "/nix exists in this environment; run inside a container without /nix"
fi
ok "/nix is absent"

[ -f "$TARBALL" ] || fail "tarball not found: $TARBALL"
[ -x "$SUITE/bin/yosys" ] || fail "yosys not found in suite: $SUITE/bin/yosys"
[ -f "$REPO/e2e/blinky.v" ] || fail "e2e/blinky.v not found in repo: $REPO"

WORK=$(mktemp -d "${TMPDIR:-/tmp}/openxc7-nonix.XXXXXX")
trap 'rm -rf "$WORK"' EXIT

PKG="$WORK/pkg"
mkdir -p "$PKG"
tar xzf "$TARBALL" -C "$PKG"
ok "extracted $(basename "$TARBALL")"

# Root and bin/libexec hygiene at runtime.
[ ! -e "$PKG/environment" ] || fail "legacy environment script present at package root"
HIDDEN=$(find "$PKG/bin" "$PKG/libexec" -maxdepth 1 -name '.*' -print || true)
[ -z "$HIDDEN" ] || fail "hidden entries in bin/ or libexec/: $HIDDEN"
ok "no environment script and no hidden files in bin/ or libexec/"

# Exercise every executable in bin/.
COUNT=0
for tool in "$PKG"/bin/*; do
    [ -f "$tool" ] || continue
    name=$(basename "$tool")
    COUNT=$((COUNT + 1))
    set +e
    out=$("$tool" --help 2>&1)
    rc=$?
    set -e
    if printf '%s' "$out" | grep -q '/nix/store'; then
        printf '%s\n' "$out" | head -n 10 >&2
        fail "bin/$name --help mentioned /nix/store"
    fi
    case "$name" in
        bitread|xc7frames2bit|xc7patch)
            # gflags exits 1 after printing --help usage.
            if [ "$rc" -ne 0 ] && [ "$rc" -ne 1 ]; then
                printf '%s\n' "$out" | head -n 10 >&2
                fail "bin/$name --help exited $rc"
            fi
            printf '%s' "$out" | grep -qiE 'usage|flags from' \
                || fail "bin/$name --help printed no usage (rc=$rc)"
            ;;
        *)
            if [ "$rc" -ne 0 ]; then
                printf '%s\n' "$out" | head -n 10 >&2
                fail "bin/$name --help exited $rc"
            fi
            ;;
    esac
    echo "  tool OK: bin/$name (rc=$rc)"
done
[ "$COUNT" -gt 0 ] || fail "no tools found in bin/"
ok "all $COUNT tools in bin/ responded without /nix"

# Check nextpnr-xilinx --version.
VOUT=$("$PKG/bin/nextpnr-xilinx" --version 2>&1) || fail "nextpnr-xilinx --version failed"
echo "  $VOUT"
printf '%s' "$VOUT" | grep -q 'Version' || fail "unexpected --version output: $VOUT"

# Check bundled Python subprocess(..., shell=True) uses /bin/sh, not /nix/store.
SH_OUT=$("$PKG/libexec/tabbypy3" -c 'import subprocess; print(subprocess.check_output("echo subproc-ok", shell=True, text=True).strip())' 2>&1) \
    || fail "bundled python subprocess(shell=True) failed: $SH_OUT"
[ "$SH_OUT" = "subproc-ok" ] || fail "unexpected subprocess(shell=True) output: $SH_OUT"
ok "bundled python subprocess(shell=True) works without /nix"

# Short E2E chain to a bitstream on xc7a35tcpg236-1 (Artix-7).
RUN="$WORK/e2e"
mkdir -p "$RUN"
cd "$RUN"
export PATH="$PKG/bin:$SUITE/bin:$PATH"
DB="$PKG/share/nextpnr/external/prjxray-db/artix7"
PART="xc7a35tcpg236-1"

"$PKG/libexec/tabbypy3" "$REPO/e2e/gen_xdc.py" \
    "$PKG/share/nextpnr/external/prjxray-db" artix7 xc7a35tcpg236 > blinky.xdc

yosys -q -p "synth_xilinx -arch xc7 -top blinky; write_json blinky.json" "$REPO/e2e/blinky.v"
nextpnr-xilinx --device "$PART" -o xdc=blinky.xdc -o fasm=blinky.fasm \
    --json blinky.json --report blinky.report.json -q
fasm2frames --part "$PART" --db-root "$DB" blinky.fasm > blinky.frames 2> f2f.err
[ ! -s f2f.err ] || { cat f2f.err >&2; fail "fasm2frames emitted warnings"; }
[ -s blinky.frames ] || fail "fasm2frames wrote empty frames"
xc7frames2bit --part_file "$DB/$PART/part.yaml" --part_name "$PART" \
    --frm_file blinky.frames --output_file blinky.bit
[ -s blinky.bit ] || fail "xc7frames2bit wrote empty bitstream"
BIT_BYTES=$(stat -c%s blinky.bit)

bit2fasm --part "$PART" --db-root "$DB" blinky.bit > blinky.round.fasm
[ -s blinky.round.fasm ] || fail "bit2fasm wrote empty output"

PLL_OUT=$(xc7pll -i 100 -o 65 --report)
printf '%s' "$PLL_OUT" | grep -q "CLKFBOUT_MULT:    13" \
    || fail "xc7pll produced unexpected output"

ok "E2E bitstream generated without /nix ($PART, $BIT_BYTES bytes)"

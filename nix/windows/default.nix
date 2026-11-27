# Reproducible assembly of the Windows tools tree, cross-built from
# x86_64-linux with pkgsCross.mingwW64. Build with:
#   nix build .#packages.x86_64-linux.openxc7-windows-amd64-tools
#
# CI: test.yaml compiles the passthru outputs on every push; the package is
# assembled and validated by windows-package.yml (dispatch, or called by
# build-pre-release.yaml).
#
# The .exe is the himbaechel xilinx uarch, installed as nextpnr-xilinx.exe
# (the name apio runs; the engine is named in XILINX-PARTS-INVENTORY.json).
# Metrics come from --report, so the binary is built without an embedded
# Python interpreter: no cross CPython, no libpython, no stdlib next to the
# exe. fasm2frames, bit2fasm and xc7pll are Python scripts in libexec/.
# The package does not ship an interpreter. bin/*.cmd call
# libexec/openxc7-python.cmd, which runs the first interpreter that
# actually starts: OPENXC7_PYTHON if it is set, then python3, python,
# and py -3. With apio, python3 is oss-cad-suite's: apio puts
# {oss-cad-suite}\lib on PATH, and python3.exe lives there. A user
# without apio sets OPENXC7_PYTHON or adds that lib directory to PATH.
#
# The result ($out) is a chipdb-less tools tree. CI injects the verified bins
# from the chipdb job before producing the dated package tarball. This reuses
# the flake's native derivations for prjxray-db data and fasm/prjxray Python;
# only the native .exe come from the mingw cross here.
{ pkgs
, lib
, nextpnr-xilinx           # native: source revision and the prjxray-db derivation
, prjxray                  # native: provides prjxray python + fasm2frames/bit2fasm
, fasm                     # native python package (pulls textx -> arpeggio)
}:

let
  # mingw cross set, re-imported with allowUnsupportedSystem so the conservative
  # meta.platforms of header-only deps (eigen) don't block the cross eval.
  cross = import pkgs.path {
    localSystem = pkgs.system;
    crossSystem = pkgs.lib.systems.examples.mingwW64;
    config.allowUnsupportedSystem = true;
  };
  python = pkgs.python3;       # native interpreter, runs build-time scripts
  prjxrayDb = nextpnr-xilinx.prjxray-db;

  # -- Sources come from the native derivations, never re-declared here.
  nextpnrSrc = nextpnr-xilinx.src;
  prjxraySrc = prjxray.src;

  # 8 hex digits, same stamp as the native derivation: what `git describe
  # --always` prints for this revision, so --version reads the same on
  # every platform.
  gitVersion = lib.substring 0 8 nextpnr-xilinx.src.rev;

  commonFlags = [
    "-DARCH=himbaechel"
    "-DHIMBAECHEL_UARCH=xilinx"
    # No device: the chipdb bins are built on Linux and injected later.
    # The uarch's CMakeLists still requires the database path to configure.
    "-DHIMBAECHEL_XILINX_DEVICES="
    "-DHIMBAECHEL_PRJXRAY_DB=${prjxrayDb}"
    "-DBUILD_GUI=OFF" "-DBUILD_TESTS=OFF" "-DUSE_OPENMP=OFF"
    "-Wno-deprecated"
    "-DCURRENT_GIT_VERSION=${gitVersion}"
    "-DPython3_EXECUTABLE=${python.interpreter}"
  ];

  # boost without Python (the exe does not embed an interpreter) and without
  # zstd (zstd-mingw -> gnugrep -> bash-mingw doesn't cross). mingw pthreads:
  # boost::thread's headers include <pthread.h>.
  boostWin = (cross.boost.override { enablePython = false; }).overrideAttrs (o: {
    buildInputs =
      (builtins.filter (x: !(lib.hasInfix "zstd" (x.name or ""))) (o.buildInputs or []))
      ++ [ cross.windows.mingw_w64_pthreads ];
  });

  # The C++ runtime is linked into every .exe (-static), so the package
  # carries no libstdc++-6.dll, libgcc_s_seh-1.dll, libwinpthread-1.dll or
  # libmcfgthread-1.dll. apio puts the package's bin/ on the PATH ahead of
  # oss-cad-suite, whose tools find their own runtime DLLs through the PATH:
  # a copy of ours there was loaded in their place and, built by an older
  # gcc, lacked symbols they import (apio#1110). Our .exe never needed
  # the PATH for this: Windows looks next to the .exe first.
  # This gcc uses the mcf thread model; nixpkgs builds mcfgthread with
  # --disable-static, so -static needs its archive built as well.
  mcfgthreadsStatic = cross.windows.mcfgthreads.overrideAttrs { dontDisableStatic = true; };
  staticRuntime = "-DCMAKE_EXE_LINKER_FLAGS=-static";

  # Cross builds cannot run the bbasm they would compile. CMake includes a
  # native export unconditionally whenever CMAKE_CROSSCOMPILING is set
  # (cmake/../CMakeLists.txt, BBA_IMPORT), even when the device list is
  # empty and nothing invokes bbasm. The native tool is that import and
  # nothing else.
  bba = pkgs.stdenv.mkDerivation {
    pname = "nextpnr-xilinx-bbasm-native"; version = "unstable-2026-09-22";
    src = nextpnrSrc;
    nativeBuildInputs = [ pkgs.cmake pkgs.git pkgs.pkg-config python ];
    buildInputs = [ pkgs.boost pkgs.eigen ];
    cmakeFlags = commonFlags ++ [ "-DBUILD_PYTHON=OFF" ];
    buildFlags = [ "bbasm" ];
    installPhase = ''
      bb=$(find . -type f -name bbasm -perm -111 | head -1)
      test -n "$bb"
      test -f bba-export.cmake
      mkdir -p $out/bin
      cp "$bb" $out/bin/bbasm
      cp bba-export.cmake $out/bba-export.cmake
      chmod u+w $out/bba-export.cmake
      # The export records the build-directory path. Point it at the
      # installed binary, which is what the cross configure will import.
      sed -i "s|\"[^\"]*bbasm\"|\"$out/bin/bbasm\"|" $out/bba-export.cmake
      grep -q "\"$out/bin/bbasm\"" $out/bba-export.cmake || {
        echo "bba-export.cmake did not record the installed bbasm"
        cat $out/bba-export.cmake
        exit 1
      }
    '';
  };

  nextpnrWin = cross.stdenv.mkDerivation {
    pname = "nextpnr-xilinx-win"; version = "unstable-2026-09-22";
    src = nextpnrSrc;
    nativeBuildInputs = [ pkgs.cmake pkgs.git pkgs.pkg-config python ];
    # boost_iostreams is built against zlib, bzip2 and lzma. The embedded
    # interpreter used to pull those onto the link path; without it they
    # have to be named, and -static wants their archives (nixpkgs builds
    # bzip2 and xz shared-only here; zlib keeps its archive in .static).
    buildInputs = [
      boostWin cross.eigen cross.windows.mingw_w64_pthreads mcfgthreadsStatic
      cross.zlib cross.zlib.static
      (cross.bzip2.override { enableStatic = true; })
      (cross.xz.override { enableStatic = true; })
    ];
    enableParallelBuilding = true;
    postPatch = ''
      # The mingw crash of the nextpnr-xilinx fork was a flat_map whose
      # ordering broke under this compiler (bound_nets). This tree's
      # router does not use that container. Pip data is handed out by
      # const reference (the old by-value copy read off the end of the
      # file mapping). Fail the build if a bump brings either back,
      # instead of shipping an .exe that dies under wine.
      if grep -n flat_map common/route/router2.cc | grep -v '#include'; then
        echo "router2 uses flat_map; that container broke routing under mingw"
        exit 1
      fi
      grep -q 'inline const PipDataPOD &chip_pip_info' himbaechel/arch.h \
        || { echo "chipdb pip info is no longer a const reference"; exit 1; }
    '';
    cmakeFlags = commonFlags ++ [
      "-DBUILD_PYTHON=OFF"
      "-DBBA_IMPORT=${bba}/bba-export.cmake"
      # IPO defaults on. mingw's lto1 dies partitioning this binary
      # (add_symbol_to_partition_1) and, when it does get through, emits
      # boost::wrapexcept's destructor once per translation unit as a
      # strong symbol. The native build keeps IPO. Windows does not.
      "-DUSE_IPO=OFF"
      staticRuntime
    ];
    installPhase = ''
      mkdir -p $out/bin
      test -f nextpnr-himbaechel.exe || {
        echo "nextpnr-himbaechel.exe was not produced"
        find . -name '*.exe' | head
        exit 1
      }
      cp nextpnr-himbaechel.exe $out/bin/nextpnr-xilinx.exe
    '';
    dontStrip = true;
  };

  prjxrayWin = cross.stdenv.mkDerivation {
    pname = "prjxray-win"; version = prjxray.version;
    src = prjxraySrc;
    nativeBuildInputs = [ pkgs.cmake pkgs.git pkgs.pkg-config python ];
    buildInputs = [ boostWin cross.eigen cross.windows.mingw_w64_pthreads mcfgthreadsStatic ];
    enableParallelBuilding = true;
    # The Win32 ports (MemoryMappedFile, Database segbits) and the ODR fix for
    # the Configuration explicit specializations used to be applied here; they
    # are upstream since openXC7/prjxray#5, so only the deprecated-warning
    # suppression from nix/prjxray.nix remains.
    postPatch = ''
      sed -i '29 itarget_compile_options(libprjxray PUBLIC "-Wno-deprecated")' lib/CMakeLists.txt || true
    '';
    cmakeFlags = [
      "-DCMAKE_BUILD_TYPE=Release" "-Wno-deprecated"
      "-DPython3_EXECUTABLE=${python.interpreter}"
      staticRuntime
    ];
    installPhase = ''
      mkdir -p $out/bin
      for t in xc7frames2bit bitread xc7patch; do
        cp "$(find . -name "$t.exe" | head -1)" $out/bin/
      done
      test -f $out/bin/xc7frames2bit.exe
    '';
    dontStrip = true;
  };

  # families and parts to ship, from the shared manifest (same list as pack/)
  chipdbManifest = builtins.fromJSON (builtins.readFile ../../chipdb-parts.json);
  chipdbFamilies = builtins.attrNames chipdbManifest;
  objdump = "${cross.stdenv.cc.bintools.bintools}/bin/${cross.stdenv.cc.targetPrefix}objdump";

  # pure-python tool env (fasm pulls textx -> arpeggio; + prjxray's python deps).
  # withPackages keeps the *.dist-info metadata (textX needs version("textx")).
  # This is the TOOLS python (3.12) that assembles the pure-Python
  # packages fasm2frames imports. It is not an interpreter embedded in
  # nextpnr, and it is not the interpreter that runs the tools: that is
  # chosen at launch. The directory stays lib/python3.12 because the
  # packages are pure Python and PYTHONPATH points at it. Renaming it
  # to the suite's 3.11 would not change what gets imported.
  pyEnv = python.withPackages (ps: [
    fasm ps.simplejson ps.intervaltree ps.sortedcontainers ps.pyyaml
  ]);

  # The three launchers share one selector. They set PYTHONPATH and the
  # script path, then call it. They do not name an interpreter.
  cmdLauncher = name: ''
    printf '@echo off\r\nset "PKG=%%~dp0.."\r\nset "PYTHONPATH=%%PKG%%\\lib\\python3.12\\site-packages;%%PYTHONPATH%%"\r\nset "OPENXC7_SCRIPT=%%PKG%%\\libexec\\${name}"\r\ncall "%%PKG%%\\libexec\\openxc7-python.cmd" %%*\r\n' > $out/bin/${name}.cmd
  '';

in pkgs.runCommand "openxc7-toolchain-windows-amd64-tools" {
  # The cross-compiled binaries are exposed separately so the per-commit test
  # workflow can isolate nextpnr and prjxray compilation failures.
  # test.yaml builds .nextpnr and .prjxray; those names stay.
  passthru = { nextpnr = nextpnrWin; prjxray = prjxrayWin; };
} ''
  mkdir -p $out/bin $out/libexec
  mkdir -p $out/share/nextpnr/external/prjxray-db $out/lib/python3.12/site-packages

  # -- native Windows executables
  cp -L ${nextpnrWin}/bin/*.exe $out/bin/
  cp -L ${prjxrayWin}/bin/*.exe $out/bin/
  test -f $out/bin/nextpnr-xilinx.exe

  # -- no DLL next to the exes: the C++ runtime is linked in (see
  # -- mcfgthreadsStatic). Fail if an .exe still imports one of ours (a
  # -- lib*.dll); what is left are Windows' own DLLs.
  for exe in $out/bin/*.exe; do
    if ${objdump} -p "$exe" | grep -i 'DLL Name: lib'; then
      echo "$(basename "$exe") imports a runtime DLL the package does not carry"
      exit 1
    fi
  done
  # No libpython: the exe does not embed an interpreter.
  test ! -e $out/lib/python3.11

  # -- xc7pll (stdlib python). Shipped in libexec + .cmd launcher like
  # -- fasm2frames/bit2fasm: a bare shebang script in bin/ does not launch
  # -- from CMD/PowerShell (apio#914). The launcher uses the shared
  # -- selector (libexec/openxc7-python.cmd).
  cp ${../../xc7pll} $out/libexec/xc7pll
  chmod u+w $out/libexec/xc7pll

  # -- shared data (chipdb bins are injected later by CI). The native
  # -- output only symlinks the database; copy the files themselves.
  ${lib.concatMapStringsSep "\n  " (family:
      "cp -aL ${prjxrayDb}/${family} $out/share/nextpnr/external/prjxray-db/")
      chipdbFamilies}
  test ! -e $out/share/nextpnr/python
  # spartan7 in this database has no settings.sh (artix7 and zynq7 do).
  # The family directory itself is what fasm2frames needs.
  for family in ${lib.concatStringsSep " " chipdbFamilies}; do
    test -d "$out/share/nextpnr/external/prjxray-db/$family"
  done

  # -- pure-python tools (strip native extensions -> Windows uses textX fallback)
  # dirs/files copied from the store come read-only -> chmod, or the find
  # -delete and the parser rewrite fail.
  # -rL: pyEnv is a python.withPackages SYMLINK forest -- a plain cp -r
  # copies the per-package links pointing into the read-only store, so
  # (a) the find -delete below never actually stripped the native .so's
  # (find does not descend into symlinked dirs; the dead linux binaries
  # rode along dereferenced at tar time) and (b) the fasm parser patch
  # below dies with EACCES writing through the link (CI 2026-08-08).
  cp -rL ${pyEnv}/lib/python3.12/site-packages/. $out/lib/python3.12/site-packages/
  chmod -R u+w $out/lib/python3.12/site-packages
  find $out/lib/python3.12/site-packages \
       \( -name '*.so' -o -name '*.dylib' -o -name '*.pyd' -o -name 'libparse_fasm*' \) -delete
  # -- Strip Nix's Linux-host Python artifacts from site-packages: neither
  # -- sitecustomize.py (NIX_PYTHONPATH hook) nor the build host's Linux
  # -- _sysconfigdata belongs in a Windows package.
  rm -f $out/lib/python3.12/site-packages/sitecustomize.py \
        $out/lib/python3.12/site-packages/_sysconfigdata__*.py \
        $out/lib/python3.12/site-packages/__pycache__/sitecustomize.cpython-*.pyc \
        $out/lib/python3.12/site-packages/__pycache__/_sysconfigdata__*.pyc
  leftover=$(find $out/lib/python3.12/site-packages \( -name '*.so' -o -name '*.pyd' \) -print -quit)
  [ -z "$leftover" ] || { echo "native extension survived the strip: $leftover"; exit 1; }
  # -- With the antlr natives gone, fasm's parser __init__ would emit a
  # -- RuntimeWarning on EVERY fasm2frames run (apio#913). textX is the
  # -- INTENDED parser on Windows (the antlr extension is not cross-built;
  # -- PyPI fasm wheels stop at cp39, useless for this 3.12): import it
  # -- directly. The assert fails the build if upstream's file drifts.
  ${pyEnv}/bin/python3 - <<PYEOF
p = "$out/lib/python3.12/site-packages/fasm/parser/__init__.py"
s = open(p).read()
assert "from fasm.parser.antlr import" in s, "fasm parser __init__ drifted"
start = s.index("try:")
end = s.index("# The textx parser is available as a fallback.")
new = (
    "# openxc7 windows package: the antlr native extension is not\n"
    "# cross-built for mingw, so textX is the INTENDED parser here.\n"
    "# Import it directly -- the upstream try/except emitted a\n"
    "# RuntimeWarning on every fasm2frames run (apio#913).\n"
    "from fasm.parser.textx import parse_fasm_filename, parse_fasm_string, implementation  # noqa: E501\n\n"
)
open(p, "w").write(s[:start] + new + s[end:])
print("fasm parser: antlr fallback warning silenced (textX direct)")
PYEOF
  # prjxray python module + the python tool scripts
  cp -r ${prjxray}/usr/share/python3/prjxray $out/lib/python3.12/site-packages/
  chmod -R u+w $out/lib/python3.12/site-packages/prjxray
  cp ${prjxray}/bin/fasm2frames ${prjxray}/bin/bit2fasm $out/libexec/
  chmod u+w $out/libexec/fasm2frames $out/libexec/bit2fasm
  # -- Nix's patchShebangs rewrote these scripts' #! line to /nix/store/...
  # -- during the Linux prjxray build. Replace with a portable shebang so no
  # -- build-host store path ships in the Windows package.
  for pyscript in \
      $out/libexec/fasm2frames \
      $out/libexec/bit2fasm \
      $out/lib/python3.12/site-packages/prjxray/lms_solver.py; do
    if [ -f "$pyscript" ]; then
      sed -i '1s|^#!/nix/store/.*|#!/usr/bin/env python3|' "$pyscript"
    fi
  done
  # The Windows fixes to the python tools (fasm2frames defaulting to
  # sys.stdout instead of /dev/stdout, bit2fasm closing its temporary file
  # before bitread writes it, and OpenSafeFile working without fcntl) are
  # upstream since openXC7/prjxray#5. test.yaml:windows-native runs both
  # tools on Windows. Here, the tools must run from this tree alone and
  # without fcntl: each module imports and has a main(), and each libexec
  # script prints its usage. A grep for a line of their code broke this
  # build whenever upstream moved the code (prjxray #36, #48).
  ${python.interpreter} -I -B ${./check-python-tools.py} $out

  # -- Windows launchers. The selector is the only file that names an
  # -- interpreter. Source is LF; cmd.exe wants CR LF.
  cp ${./openxc7-python.cmd} $out/libexec/openxc7-python.cmd
  sed -i 's/$/\r/' $out/libexec/openxc7-python.cmd
  ${cmdLauncher "fasm2frames"}
  ${cmdLauncher "bit2fasm"}
  ${cmdLauncher "xc7pll"}

  # -- apio puts bin/ and lib/ on the PATH: no DLL anywhere in the tree
  leftover=$(find $out -iname '*.dll' -print -quit)
  [ -z "$leftover" ] || { echo "a DLL is in the package: $leftover"; exit 1; }

  chmod -R u+w $out
''

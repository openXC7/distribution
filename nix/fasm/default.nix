# https://github.com/NixOS/nixpkgs/blob/master/doc/languages-frameworks/python.section.md

{ lib
, buildPythonPackage
, fetchFromGitHub
, pythonOlder
, cmake
, jre_headless
, antlr4_9
, textx
, cython
, fetchpatch
}:

let
  # The revision and its hash: nix/revisions.json.
  # master 2026-12-23 (c72ea55b), over 2f57ccb1: the ANTLR parser reports
  # input it cannot take (not UTF-8, an address or a width beyond 32 bits, a
  # value that does not fit its address) as an error, where it aborted,
  # returned None or cut the number (#3); it reads a decimal value from 2^32
  # up whole (#4); and it builds with setuptools 84 (#2). The Windows
  # package uses the textX parser. The FASM that nextpnr writes reads the
  # same.
  # master 2026-12-30 (f178800f): the ANTLR parser reads a number with spaces
  # between its base and its digits (8'h 2a) as the textX one does; it took
  # the space for a digit (#5). nextpnr writes none there, so its FASM reads
  # the same. #6 is CI.
  source = (builtins.fromJSON (builtins.readFile ../revisions.json)).fasm;
in
buildPythonPackage rec {
  name = "fasm";
  version = "0.0.2.r98.g9a73d70";
  format = "setuptools";

  disabled = pythonOlder "3.7";

  src = fetchFromGitHub {
    inherit name;
    inherit (source) owner repo rev hash;
    fetchSubmodules = source.submodules;
  };

  nativeBuildInputs = [
    cmake
    jre_headless
    cython
  ];

  buildInputs = [
    antlr4_9.runtime.cpp
  ];

  propagatedBuildInputs = [
    textx
  ];

  env.ANTLR4_RUNTIME_INCLUDE = "${antlr4_9.runtime.cpp.dev}/include/antlr4-runtime";

  postPatch = ''
    substituteInPlace setup.py \
      --replace-fail "self.antlr_runtime = 'static'" "self.antlr_runtime = 'shared'"
  '';

  dontUseCmakeConfigure = true;

  # Broken upstream.
  # https://aur.archlinux.org/cgit/aur.git/tree/PKGBUILD?h=python-fasm-git#n76
  doCheck = false;

  meta = with lib; {
    changelog = "https://github.com/chipsalliance/fasm/releases/tag/${version}";
    homepage = "https://github.com/chipsalliance/fasm/";
    description = "FPGA Assembly (FASM) Parser and Generator";
    license = licenses.asl20;
    maintainers = with maintainers; [ jleightcap hansfbaier ];
  };
}

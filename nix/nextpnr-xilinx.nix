{ stdenv, cmake, git, lib, fetchFromGitHub, python312Packages, python312
, eigen, pkg-config, prjxray-db, ... }:
let
  # The revision and its hash live in nix/revisions.json, with the other
  # three sources of the package: one file to bump, and the one file the
  # upstream nightly rewrites with the HEAD of each repository.
  source = (builtins.fromJSON (builtins.readFile ./revisions.json)).nextpnr;
  # Kept in a let so the version stamp below can read .rev. If local
  # patches ever return, wrap this in applyPatches AT THE SOURCE so the
  # binary, the chipdb generator and the Windows cross see one tree.
  upstream = fetchFromGitHub {
    inherit (source) owner repo rev hash;
    # himbaechel/uarch/xilinx/meta (openXC7/nextpnr-xilinx-meta 0e64ad3c)
    # is what the chipdb generator reads the site and wire metadata from.
    fetchSubmodules = source.submodules;
  };
in
stdenv.mkDerivation rec {
  pname = "nextpnr-xilinx";
  version = "1.0.0-unstable-2026-12-30";

  # The himbaechel xilinx uarch of openXC7/nextpnr (apio#1070): the engine
  # the package moves to from the nextpnr-xilinx fork. The revision in
  # nix/revisions.json is main after the tag 1.0.0 (e860c9c8), which has no
  # newer tag yet.
  # Over 1.0.0, up to c68c1358, it brought a shared LUT that drives a CARRY4
  # S input placed at the carry site (#52), IFFDELMUXE3.P0 for an IDDR fed
  # by an IDELAYE2 (#58), ISERDES OFB_USED with the OFB pairs kept off the
  # _SING tiles (#62), the BSCAN site found by JTAG chain (#29) and the
  # -o preplaced / -o prerouted / -o holdbufs replay options (#30).
  # Since c68c1358 (26f5e17a): the RAMB data-in setup/hold follow each
  # port's WRITE_MODE (#65), the ODDR on a pad's tristate path (#72), RAM32M
  # / RAM64M contents and falling-edge SRLs (#70), RAMB INIT/SRVAL and the
  # 72-bit SDP write width (#69), the MMCM/PLL counters and loop filter
  # (#68), DSP48E1 inputs tied in the tile (#66), cascaded RAMB36 pairs
  # (#67), no HP-bank OBUF glue under an OLOGIC cell (#78), TMDS_33 and
  # LVDS_25 pairs, LVCMOS33 drive and IDDR Q3/Q4 init as Vivado writes them
  # (#71), and named errors where it crashed or aborted (#53, #54, #55,
  # #57). #65 changes the chipdb generator (the RAMB timing variants per
  # write mode); the constids do not change.
  # Since 26f5e17a (8006fbc6, merged 2026-10-10): a width-9 RAMB36E1 port
  # presents its parity on DIPxDIP1 as well (#63), routing does not go
  # through an unbound BUFGCTRL (#81), the chipdb generator reads virtex7
  # timing from the database instead of copying artix7 (#73), and the
  # stretch demo vc707-ocaml is in the tree (#35). #82 is CI only.
  # Since 8006fbc6 (f9e07df8, merged 2026-10-12): --device accepts the
  # speed grades the database names, including 1IL and 1Q, and aliases
  # xc7z035 to xc7z045 and xc7s75 to xc7s100 (#96). A GT tile does not
  # emit IBUFDS_GTE2.IN_USE (#97). A clock left at the default is warned
  # about, and a clock derived through IBUFDS_GTE2 is recognised (#98).
  # A GT LOC that contradicts its pads is an error (#99). The FASM file
  # is written atomically (#100). None of these changes the chipdb
  # generator or the constids.
  # Since f9e07df8 (d56c470f, merged 2026-10-13): a DSP48E1 whose D port
  # is unused sets ZADREG and ZDREG, and MASK is written at its all-ones
  # default when the netlist omits it, as Vivado does (#101). When both
  # halves of an HP input tile are pure inputs, each half writes its own
  # .IN (#102). Both change the FASM writer only, not the chipdb generator
  # or the constids.
  # Since d56c470f (4e89c503, merged 2026-10-14): the clocking cells' LOCs
  # are applied before the clock tree is preplaced, and the preplacement
  # walks clock routing only (#103). The chipdb generator keeps the
  # CK_BUFG_CASCO <- CK_BUFG_CASCIN pips of CLK_HROW_TOP, the way a clock
  # reaches the BUFG tile from a clock row that is not next to it: 32 more
  # pips in every die, where route_clocks used to give up and router2 took
  # the fabric (#104). An OSERDESE2 with T1 tied low no longer writes
  # ZINV_T1, which kept its pad tri-stated (#77). A DSP48E1 with
  # SEL_PATTERN "C" writes SEL_PATTERN_C (#95), and one with USE_SIMD
  # "FOUR12" writes USE_SIMD_FOUR12_TWO24 next to USE_SIMD_FOUR12 (#105),
  # as Vivado does. On an HP (RIOB18) bank, an LVCMOS output writes the
  # drive code of its own strength instead of the 12 mA one for all, an
  # input on IOB_Y0 writes only the long feature names, and an input no
  # longer describes a used IOB_Y1 as an unused pad with a pulldown
  # (#106). #104 is the one that changes the chipdb generator (gen/); #103
  # changes the packer; #77, #95, #105 and #106 change the FASM writer
  # only. The constids do not change.
  # Since 4e89c503 (62eff1cd, merged 2026-10-16): a DSP48E1 that does not
  # name ALUMODEREG, CARRYINREG, CARRYINSELREG, INMODEREG, MREG, OPMODEREG
  # or PREG keeps that register on, the UG479 default Vivado builds; they
  # were read with a default of 0, and the register was built off (#109).
  # A GTPE2_CHANNEL with TXPI_SYNFREQ_PPM = 0, its default, is accepted
  # instead of stopping the FASM writer (#111, fixes #88). An IBUFDS_GTE2
  # whose output feeds only a transceiver reference clock writes IN_USE,
  # which no buffer had written since #97 (#113). A GTPE2_COMMON writes the
  # PLL*_CFG, PLL*_INIT_CFG and PLL*_LOCK_CFG it is given instead of fixed
  # values (#114, fixes #84). A GT COMMON writes ENABLE_DRP when a channel
  # of its quad drives DRPWE, not when its own DRPCLK is connected (#115).
  # With --placer sa, the legaliser of relative constraints no longer
  # leaves a chain on bels the architecture rejects, which ended large
  # designs on an illegal logic tile, and the uarch names the cells of an
  # illegal logic tile (#112, fixes #92). #112 changes the legaliser every
  # architecture shares (common/place) and the xilinx placer's validity
  # check, on the path of --placer sa only: the default placer does not
  # run it. The other five change the FASM writer only. None changes the
  # chipdb generator or the constids.
  # Since 62eff1cd (5d8e3e43, merged 2026-10-18): a PLL or MMCM whose
  # CLKFBOUT comes back to CLKFBIN through a clock buffer, as Vivado's
  # clocking wizard builds it (a BUFG), has its VCO and output clocks
  # derived; only a direct feedback was followed, so such a PLL was
  # skipped and every domain it clocks was timed at the default 12 MHz,
  # where a design that misses its real frequency reports PASS (#116,
  # 39a39917). An ODELAYE2 whose DATAOUT drives a plain output buffer, the
  # type the packer gives every high-range output, stops on the real
  # reason, that a high-range bank has no ODELAY, instead of "unsupported
  # cell type IOB33_OUTBUF" (#116, e229044c). The two change the packer
  # only: pack_clocking.cc (the constraint derivation) and pack_io.cc (the
  # user of the ODELAYE2's DATAOUT). #108 adds an example (vc707-cdc6000)
  # and #117 is CI only (the demos LVS and its fasm2netlist submodule):
  # nothing of either enters the package. None changes the chipdb
  # generator or the constids.
  # Since 5d8e3e43 (e7a6fb0e, merged 2026-10-19): port B of an 18Kb TDP
  # block in x18 puts each byte enable on its pair of site pins, as Vivado
  # does (WEBWE[0] on WEBWE0 and WEBWE1, WEBWE[1] on WEBWE2 and WEBWE3).
  # The pins got we0, we1, we0, we1, so a 16-bit RAM with two write ports
  # and a byte enable, which yosys infers as a RAMB18E1 TDP x18, wrote a
  # byte of port B with the enable of the other byte (#119). It changes
  # pack.cc only (the byte enable rewrite of pack_bram()), not the chipdb
  # generator or the constids.
  # Since e7a6fb0e (96809c1a, merged 2026-10-22): a block RAM in simple
  # dual port leaves REGCLKB without a net, as Vivado does, so the output
  # register clock of port B is not inverted (#124): the narrow-port rule
  # set ZINV_REGCLKB on both halves of a RAMB36E1 in SDP, where Vivado
  # leaves the bit clear. The output registers of a block RAM are clocked
  # from the data clocks through their own site pins, REGCLKARDRCLK and
  # REGCLKB (#130): nothing reached them, so the register never loaded and
  # the output kept its initial value, with a clean exit. A DSP48E1 whose
  # AUTORESET_PATDET is "RESET_NOT_MATCH" writes AUTORESET_PATDET_RESET
  # as well as AUTORESET_PATDET_RESET_NOT_MATCH, the two features
  # prjxray's fuzzer tags it with (#129). BUFGMUX, BUFGMUX_1 and
  # BUFGMUX_CTRL are packed as a BUFGCTRL, as Vivado builds them, and the
  # IS_IGNORE*_INVERTED bits of a BUFGCTRL carry the polarity of the pin
  # (#132): the three names had no packing branch and stopped the placer
  # with "no BELs remaining to implement cell type 'BUFGMUX'". The
  # IBUFDS_GTE2 output ODIV2 can drive the fabric clock buffers of the
  # list, and the site type of the buffer names that output (#134, #131):
  # the meta submodule moves to 8a3f5a09, so the chipdb of the artix7
  # dies changes with it. #122, #123 and #128 are a warning's order, a
  # named error and the placer's beta setting.
  # Since 96809c1a (ab72e722, merged 2026-10-27): in an HP-bank IOB pair
  # whose IOB_Y0 pad is bidirectional and whose IOB_Y1 pad also receives,
  # IOB_Y0 writes its own LVCMOS12_LVCMOS15_LVCMOS18.IN, and the bank glue
  # IBUF_HP_BANK_GLUE is written on LIOB18 only (#34): RIOB18 has no such
  # feature, so on an RIOB18 bank such a pair stopped fasm2frames. It
  # changes the FASM writer only (fasm.cc), not the chipdb generator or
  # the constids. #135 and #136 are CI only (regression.yml, the runners'
  # Ubuntu release) and a paragraph of docs.
  # Since ab72e722 (ce3f7c18, merged 2026-11-03): an inverter that drives
  # the clock of a LUT-RAM, an SRL or a block RAM (WCLK, CLKARDCLK,
  # CLKBWRCLK) is folded into that port's IS_<port>_INVERTED; one left
  # without loads is removed instead of being placed as a LUT1 with the
  # clock routed to it, and a clock constraint on the inverted net goes to
  # the source net with its edges exchanged (#158, from
  # YosysHQ/nextpnr#1879, which also takes the write clock of a flip-flop's
  # cluster only from a LUT used as SRL or LUT-RAM). The FASM writer leaves
  # the width field of a block RAM port the design does not use clear, as
  # Vivado does, instead of copying another port's width; writes the
  # ZIS_*_INVERTED bits of a DSP48E1 as one vector; and writes the receiver
  # of a differential input on an LIOB18 bank (#133). #133 also models the
  # global clock insertion delay and places block RAMs by read-mux group,
  # both only on a die with measured clock delays (the xc7vx485t, which is
  # not in the manifest) unless forced, and adds -o timing-opt, off unless
  # given. Timing: the Fmax between the two edges of one clock keeps its
  # clock skew (#149); set_multicycle_path -setup N moves the capture edge
  # N-1 periods later instead of earlier (#145), the Fmax of such an
  # endpoint uses its N-cycle budget (#150), and a non-numeric
  # NEXTPNR_MCP_SETUP is an error (#154); LUT-RAM cells keep their macro's
  # multicycle tags, and only the macro that made a LUT-RAM's address cell
  # folds its SPO output into it (#152); and the XDC reader takes the
  # get_cells forms of set_multicycle_path -to, with -filter narrowing the
  # named cells and NAME == as an exact name, and skips get_pins, get_nets,
  # -start and an N beyond an int with a warning (#153). hold-fix erases the
  # net alias of a buffer it discards, which made the next buffer of that
  # net trip an assertion (#143). A clock buffer whose output drives nothing
  # no longer keeps a bound wire router1 reports as a stub (#142), and
  # router1 names the net, wire and pip of each stub it finds (#139). #160
  # removes an empty stray file from the tree; #144 and #155 are CI only.
  # None changes the chipdb generator or the constids.
  # Since ce3f7c18 (a9cfec76, merged 2026-11-08): router2 takes four
  # YosysHQ commits, so a check of the routed design and a timing analysis
  # replace its final router1 call, and it keeps an arc whose locked binding
  # runs back to the source, so a hold-fix detour cannot abort the next
  # route (#161). When --tmg-ripup is on, the repair route hold-fix runs
  # turns timing ripup off (#168). The PSEUDO_GND and PSEUDO_VCC bels are
  # hidden from the report (#170). The DI2 input of a LUT gets setup and
  # hold, and LUT-RAM and SRL outputs get clock-to-out arcs, so those paths
  # are timed (#157). --report keys a clock whose net has an internal name
  # by the top-level port it comes from (#169). The XDC reader splits the
  # selectors of get_ports, get_cells and get_nets into Tcl words, so
  # spaces inside braces work (#165). An instantiated SRLC16E packs like
  # an SRL16E (#166), and the Q31 of an SRLC32E reaches the fabric through
  # DOUTMUX when Q is also in use (#167). #170 and #157 change the chipdb
  # generator (the flags of those two bels; DI2 and the X_LUT_AS_DRAM and
  # X_LUT_AS_SRL timing variants); the constids do not change. #171 is
  # docs and #172 CI only. ZERO local patches.
  # Since a9cfec76 (0ff19db5, merged 2026-11-11): an inverted clock is
  # timed on the falling edge, so the fmax between the two edges of one
  # clock stays within half a period (#174). An inverter on the C input of
  # a slice flip-flop, or on the CLK input of an SRL, folds into the cell
  # the way Vivado does, and the design keeps an fmax (#177). #176 and
  # #178 are CI only. None of them changes the chipdb generator or the
  # constids.
  # Since 0ff19db5 (f784eab9, merged 2026-11-12): --report counts what each
  # part offers, each LUT once and the IO of the package, and a design that
  # does not fit the part stops after packing and again after -o holdbufs
  # and after -o hold-fix (#180). The chipdb generator and the constids do
  # not change.
  # Since f784eab9 (1ad95a74, merged 2026-11-17): the chipdb generator can
  # take delays for every speed grade from a timing directory (--timing,
  # #179); without it, which is how this package builds, the chipdb is the
  # same. A LUT5/LUT6 pair may read at most 5 distinct nets (#187).
  # --report counts a placed cell on the bel it occupies: no PSEUDO_GND /
  # PSEUDO_VCC rows, and an IDDR/ODDR in an HP bank counts in the E2 rows
  # (#191). A BEL attribute is honoured, also in the form NEXTPNR_BEL uses
  # (#192). set_property on get_nets / get_pins is skipped with a warning
  # (#193). The other pin of a differential pair is taken from the
  # package (#194). #186 is CI only. The constids do not change.
  # Since 1ad95a74 (42d06c5f, merged 2026-11-19): an OUTMUX in an otherwise
  # empty tile is written (#188), and IBUFDS_DIFF_OUT packs as a pair of
  # input buffers rather than producing a false build (#204). Six robustness
  # fixes are inert in the xilinx flow (#195, #196, #197, #199, #200, #201).
  # HeAP's attempt counter cannot overflow on 64-bit hosts (#205), router2
  # reports its actual worst slack (#206), and a use-after-free in pack_io
  # is fixed (#208). Hold-fix handles several ports on one net within a
  # thread (#209), and create_clock rejects a non-positive period (#210).
  # #207 is a test gate and #211 leaves identical object code. --report's
  # PAD row counts user I/O only (#212). The chipdb generator and constids
  # do not change.
  # Since 42d06c5f (8d6d112a, merged 2026-11-23): the timing arcs of a
  # RAMB36E1 name the clock pins the packed cell has, CLKARDCLKL/U and
  # CLKBWRCLKL/U. They named CLKARDCLK and CLKBWRCLK, which the timing
  # analysis drops without a warning, so the reads of every 36Kb block RAM
  # and the setup and hold of its address and data inputs went untimed: a
  # design with one now reports the lower fmax its read path really has.
  # The block RAM input hold of artix7, kintex7 and zynq7 comes from
  # Vivado's library instead of the SDF's device envelope (0.667 ns on the
  # data inputs), and the generator leaves out the block RAM address
  # cascade pips, which the router used to chain a high-fanout address net
  # from one block RAM to the next (#190). A LUT input the router permuted
  # is re-bound to the route of its physical pin, so it is timed with that
  # route instead of an estimate; the FASM is the same (#189). Several
  # IDELAYCTRLs on one REFCLK are merged into the copies the packer makes
  # for each clock region instead of stopping it (#215; #221 names its
  # conditions, with the same object code). An MMCM accepts
  # CLKFBOUT_MULT_F = 64 (#217), and 22 log messages end with a newline
  # (#214). #213 adds the xc7z015 to nextpnr's own CMake device list; this
  # package generates its dies from chipdb-parts.json. #190 changes the
  # chipdb generator: every chipdb is 12288 bytes smaller. The constids do
  # not change.
  # Since 8d6d112a (236eca70, merged 2026-11-24): an IOLOGIC cell accepts
  # an inverted clock without dropping the inversion (#216), ISERDESE2
  # inputs left open are tied to their defaults (#225), and a global clock
  # is marked active in every clock row it crosses (#228). The chipdb
  # generator, constids and nextpnr-xilinx-meta submodule do not change.
  # Since 236eca70 (7077312a, merged 2026-11-26): the IOLOGIC site walks
  # stay in the IO column and stop with a clear error when no site matches
  # (#229). A constant on ISERDESE2 SHIFTIN1/2 or OCLK/OCLKB is treated as
  # unconnected in NETWORKING mode and rejected with a clear error in
  # MEMORY*/OVERSAMPLE (#224; #237 names the conditions, interns the
  # IOLOGIC inversion names only when folding and guards the case in CI).
  # The nextpnr-xilinx-meta submodule moves from 8a3f5a09 to 6a354586
  # (#238), adding the four Zynq HP IOLOGIC site types so an ODDR/IDDR on
  # a Zynq HP bank builds: the chipdb of xc7z030, xc7z045 and xc7z100
  # changes (+177033 bytes each); the generator and constids do not change.
  # Since 7077312a (8f0c4902, merged 2026-12-17):
  # Timing. Interconnect is timed as Vivado times it: X-Ray's site pin
  # delays, the R and C of the nodes, the load of each pip, and a table per
  # speed grade where Vivado gives the factor (#318). The report used to be
  # 15 to 63 percent above what Vivado gives the same route and is now
  # within 2 to 14; by Vivado the new routes are not slower. So the fmax of
  # nearly every design changes, most of them down (the median of the
  # regression suite is -7.7 %), and a design whose create_clock it only
  # met on paper now stops.
  # Utilisation. --report counts the LUTs that hold a cell, not the LUT
  # cells (#290), about half as many in a design of carry chains, and the
  # limit of the part is checked on that number (#299).
  # I/O, each checked against Vivado: the pulls given as PULLUP TRUE
  # (#246), DCI on HP banks (#291, #296), the VREF of each SSTL standard
  # (#293), DIFF_TERM and IBUF_LOW_PWR only when asked (#295, #307, #309),
  # drive and slew of HP outputs (#297, #312), the tristate of an HP pad,
  # which came out inverted (#301), IOSTANDARD, DRIVE and SLEW given as
  # parameters of the buffer (#305), STEPDOWN (#306), the bank bits of LVDS
  # and TMDS_33 (#308, #314) and IS_D_INVERTED of an IDDR (#302). SSTL18,
  # HSTL, HSUL and the _R standards are configured, and a standard the
  # writer does not know is an error instead of a pad without its bits
  # (#304). #294, #303 and #313 are virtex7 only.
  # Primitives: XADC, DNA_PORT and the GTGREFCLK of a GTPE2_COMMON (#248,
  # #273), ICAPE2 (#255, #276), BUFH in its clock region (#275), the MMCM's
  # dynamic fine phase shift (#277), BUFMR to BUFR and BUFIO on artix7
  # (#283) and the clock region of a regional clock (#282, #320, #327).
  # An open carry input is tied low (#298), the slice check no longer
  # passes a LUT whose O5 leaves through a used output mux (#292), and an
  # instantiated CARRY4 keeps its BEL (#332).
  # XDC: values in braces or quotes (#279), set_clock_groups and
  # set_false_path between clocks (#323) and lines continued with a
  # backslash (#324).
  # hold-fix (only with -o hold-fix): hold violations it leaves fail the run
  # (#328), and it finds sites and detours it gave up on (#334, #337).
  # New options, all off unless given: replicate, sweep, sparse-refine,
  # macro-region, arc-delays, place-metrics, the pr-* windows (#256, #258,
  # #266, #267, #268), carry-both-slices (#339), and --placer-heap-seed,
  # --placer-heap-legalise-only and --placer-heap-legalise-effort (#257).
  # #329 and #341 act on dies with measured clock delays only (xc7vx485t,
  # not in the manifest). The rest is CI, docs, tests and style.
  # The generator (#259, #318) and three new constids change every chipdb,
  # about 2 MB more each, and the meta submodule moves from 6a354586 to
  # 0e64ad3c (the XADC and BUFMRCE site types of artix7).
  # Since 8f0c4902 (fbefa69e, merged 2026-12-23): the first three steps of
  # catching up with YosysHQ/nextpnr, and four fixes of the FASM writer and
  # the packer.
  # #343: the other architectures and the Himbaechel framework, with
  # YosysHQ/nextpnr#2010, which stores equal blocks of a chipdb once: the 15
  # chipdb files of this package go from 680 to 207 MB. The generator
  # changes, so every chipdb does; the constids and the meta submodule do
  # not. The FASM of a design does not change.
  # #344: the static placer (not the default of this uarch) and predictDelay
  # from locations; the FASM does not change. boost::thread is gone, and
  # with it libboost_thread from the Linux and macOS packages. The estimate
  # after placement is logged as "Estimated post-place max frequency", so
  # "Max frequency for clock" is only printed for a routed design.
  # #345: HeAP, the timing analysis and router2. The one that moves
  # placement and routes, and so the fmax of a design, most of them up.
  # With --tmg-ripup, router2 stops after ten timing rounds and logs a line
  # of its own instead of "tmgfail=". A path between two related clocks is
  # held to the higher of their two constraints, not the lower: on this
  # family nextpnr relates two clocks only when one comes out of logic and
  # reaches its registers without a clock buffer. --no-refine is new, off
  # unless given.
  # Primitives, each checked against Vivado 2026.1: an open CEAD, CED or CEP
  # of a DSP48E1 is tied to VCC, so the register behind it loads (#349), and
  # AREG or BREG at 1 writes its bit (#351); a GTXE2_COMMON takes its QPLL
  # parameters (#347) and, without them, the defaults of the primitive
  # (#350).
  # Since fbefa69e (23853bb4, merged 2026-12-30): one change of the timing
  # model, and fixes of the packer, the FASM writer and router2.
  # #359: the delay of the output mux, AMUX to DMUX, which a 5LUT, a 5FF,
  # F7/F8, a carry output and the Q31 of an SRL leave the slice through. It
  # was 20 ps and is now the figure of X-Ray, about 0.2 ns on an artix7 -1.
  # The report was optimistic by that much, so the fmax of many designs
  # goes down for the same routes, and one that met its create_clock only on
  # paper now stops. The placer sees the delay too.
  # #385: the clock to output of a block RAM port with its register on, and
  # the setup and hold of bit 14 of the upper address of a RAMB36E1.
  # Clocks. A PLL or an MMCM whose CLKFBIN is open or tied runs on its
  # internal feedback, and its outputs get their constraint (#388): it had
  # no feedback, and its clocks were timed at 12 MHz. With a COMPENSATION
  # other than INTERNAL an open CLKFBIN is now an error. A net with the
  # attribute untimed_clock is left out of the warning of a clock with no
  # constraint (#391). A global clock enables only the rebuffers it
  # passes (#364), and does not reach the I/O clock inputs through the fabric
  # (#373). Each IODELAY_GROUP gets its own IDELAYCTRL, a delay in a group
  # with none is an error, and kintex7, spartan7 and zynq7 route a BUFR and a
  # BUFMRCE (#386, with the rows of prjxray-db#67).
  # I/O. The pad at the top of an I/O column (a _SING tile): the clock of its
  # IDDR or ISERDESE2 was never written (#380), and a clock from the fabric
  # did not route to its ODDR (#389). An IDDR with R and S open no longer
  # stays in reset (#387), and one with either tied low is packed (#365). An
  # ISERDESE2 that does not use OCLK writes no polarity for it (#371). A
  # delayed input of an HP bank keeps its delay (#382). An IDELAYE2 fed from
  # the fabric is placed (#384).
  # Slices. An open CE of an SRL16E, SRLC16E or SRLC32E is tied low, as in
  # Vivado: it read as high. An open CE or WE is not mixed with a connected
  # one in a slice (#381). The unused half of the INIT of a lone 5LUT is
  # clear (#363).
  # The inputs of a PCIE_2_1 take their input delay (#383,
  # -o pcie-input-delay=off). router2 restarts its congestion weight after
  # ten iterations without progress (#370). #390 is the static placer, not
  # the default of this uarch. #369 and #372 are CI.
  # The generator (#359, #385, #386, #389) changes every chipdb, 207 to 226 MB
  # in the same 15 files, and the meta submodule moves from 0e64ad3c to
  # 97fecc0c (#386).
  # The parts, the file names and the --device names do not change.
  #
  # It installs as bin/nextpnr-xilinx, the name apio runs (the engine is
  # named in XILINX-PARTS-INDEX.json, not by the executable), and it
  # takes another command line than the fork: the part in --device, the
  # XDC and the FASM as uarch options (-o xdc=, -o fasm=), one chipdb per
  # die in --chipdb, and the metrics in --report.
  #
  # The chipdb files are not built here: pack/chipdb.py generates one per
  # die of the manifest with the generator of this very source tree
  # (passthru.chipdbGenerator) and this build's bbasm, and the release
  # publishes them. So the build is told about no device at all.
  src = upstream;

  nativeBuildInputs = [ cmake git pkg-config ];
  buildInputs = [ python312Packages.boost python312 eigen ];

  # Apple clang rejects a std::string passed to log_error (a variadic
  # function) as a hard error. GCC, which builds this tree on Linux and
  # for the mingw cross, accepts it. The call is the LUT-RAM clock
  # inversion disagreement diagnostic in the xilinx fasm writer; it is
  # not on the path that emits a bitstream. The flag lets clang compile
  # the same sources. It is not a change to those sources.
  preConfigure = lib.optionalString stdenv.isDarwin ''
    export NIX_CFLAGS_COMPILE="$NIX_CFLAGS_COMPILE -Wno-non-pod-varargs"
  '';

  cmakeFlags = [
    # 8 hex digits: what `git describe --always` prints for this tree, so
    # --version reads the same as a build from a checkout.
    "-DCURRENT_GIT_VERSION=${lib.substring 0 8 upstream.rev}"
    "-DARCH=himbaechel"
    "-DHIMBAECHEL_UARCH=xilinx"
    # Required by the uarch's CMakeLists even with no device to build.
    "-DHIMBAECHEL_PRJXRAY_DB=${prjxray-db}"
    "-DHIMBAECHEL_XILINX_DEVICES="
    "-DBUILD_GUI=OFF"
    "-DBUILD_TESTS=OFF"
    # The embedded interpreter is unused: metrics come from --report.
    # OFF drops libpython from the binary (and, on Windows, a cross-built
    # CPython from the tools tree). Canonical FASM of the manifest blinkys
    # and of the regression suite is byte-identical to the same sources
    # built with it ON, so the IdString order does not move.
    "-DBUILD_PYTHON=OFF"
    # USE_OPENMP stays at its default, OFF: that is the build the engine
    # was measured with against nextpnr-xilinx 0.9.5, and turning it on
    # is a factor of its own to measure before it ships.
    "-Wno-deprecated"
    # Point FindPython3 at the nix interpreter EXPLICITLY. Without these,
    # cmake's search can wander into the host (macOS SDK/CLT): the same
    # derivation built on a dev Mac (where an impure Python.h happened to
    # be findable) and died on the clean macos-14 runner with
    # "fatal error: 'Python.h' file not found" (first public CI run,
    # 2026-08-06). Purity means not depending on that luck anywhere.
    "-DPython3_EXECUTABLE=${python312}/bin/python3.12"
    "-DPython3_INCLUDE_DIR=${python312}/include/python3.12"
    "-DPython3_LIBRARY=${python312}/lib/libpython3.12${stdenv.hostPlatform.extensions.sharedLibrary}"
  ];

  # The release flags carry -g: ~88 of the 95 MB of nextpnr-himbaechel are
  # .debug_* sections. The fixup phase strips bin/ (nix's default), which
  # is what leaves a binary of a few MB.
  installPhase = ''
    runHook preInstall
    install -Dm755 nextpnr-himbaechel $out/bin/nextpnr-xilinx
    install -Dm755 bba/bbasm $out/bin/bbasm
    mkdir -p $out/share/nextpnr/external
    ln -s ${prjxray-db} $out/share/nextpnr/external/prjxray-db
    runHook postInstall
  '';

  passthru = {
    inherit prjxray-db;
    # Run with a python 3: --xray <db>/<family> --device <die> --bba <out>.
    # It reads the uarch's constids.inc and meta/ next to itself, so it is
    # used in place, from the source tree the binary was built from.
    chipdbGenerator = "${upstream}/himbaechel/uarch/xilinx/gen/xilinx_gen.py";
  };

  meta = with lib; {
    description = "Place and route for Xilinx 7-series FPGAs (the himbaechel xilinx uarch of nextpnr)";
    homepage = "https://github.com/openXC7/nextpnr";
    license = licenses.isc;
    platforms = platforms.all;
  };
}

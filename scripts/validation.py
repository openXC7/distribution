#!/usr/bin/env python3
"""The validation record of a release: VALIDATION.json.

A dated release is published whether its validation passed or not, and this
document says how it went, so that a client can decide before it moves to a
date. One record per platform job, composed into one document per release:

    scripts/validation.py platform --platform P [--result CHECK=OUTCOME]...
                                   [--not-validated CHECK=REASON]...
                                   [--l2-report regress-report.json] > validation-P.json
    scripts/validation.py compose --release-tag D --yosys-release-tag D --run URL
                                  validation-*.json > VALIDATION.json
    scripts/validation.py revise VALIDATION.json --verdict V --reason TEXT --by WHO
    scripts/validation.py headline VALIDATION.json        # first line of the release text
    scripts/validation.py title VALIDATION.json           # the release title
    scripts/validation.py rebody VALIDATION.json body.md  # the text with that first line

OUTCOME is a GitHub step outcome (success, failure, cancelled, skipped).
The checks: l1 (the package gate), e2e (synthesis to bitstream, with the
suite of the release), l2-state (every regression test held its
expectations), l2-drift (its metrics against the baselines), and on
windows-amd64 windows-native (the launchers on a real Windows runner).

Each check is pass, warn, fail or not-validated. The verdict of the release
is the worst of them, with not-validated counting as warn:

    fail   a check failed: L1, the E2E, windows-native, a regression test
           broke its flow or an expectation (l2-state), or a metric moved
           beyond the wide bounds below (l2-drift);
    warn   a metric moved beyond the tolerances of the suite but within the
           wide bounds, or some check could not run (not-validated);
    pass   everything else.

The document is the format of README.md, "Reading VALIDATION.json". A
revision only ever lowers the verdict: raising it is a new validation.
"""

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BASELINES = REPO_ROOT / "regress" / "baselines"
SCHEMA = 1
PLATFORMS = ("linux-x86-64", "darwin-arm64", "windows-amd64")
CHECKS = ("l1", "e2e", "l2-state", "l2-drift", "windows-native")
VERDICTS = ("pass", "warn", "fail")
RANK = {"pass": 0, "warn": 1, "not-validated": 1, "fail": 2}
ENV_NOTE = "baseline recorded with different tool versions"

# l2-drift. Relative change of a metric against the baseline, POSITIVE =
# worse (fmax down, anything else up). Beyond the suite's own tolerances
# (regress/harness/metrics.py, a WARN or DRIFT status) the check is warn;
# beyond these it is fail. A change for the better beyond IMPROVED is a warn
# too: half the LUTs is as suspicious as twice as many (a count that
# changed, logic optimised away).
FAIL_WORSE = {"fmax_mhz": 0.10, "luts": 0.30, "ffs": 0.30, "brams": 0.30, "dsps": 0.30}
IMPROVED = {"fmax_mhz": 0.20, "luts": 0.20, "ffs": 0.20, "brams": 0.20, "dsps": 0.20}
HIGHER_IS_BETTER = {"fmax_mhz"}


def check(result, summary):
    return {"result": result, "summary": summary}


WHAT = {"l1": "package gate", "e2e": "end-to-end run over the manifest",
        "windows-native": "launchers on a Windows runner"}


def step(outcome, name):
    what = WHAT.get(name, name)
    if outcome == "success":
        return check("pass", f"{what}: passed")
    if outcome in ("failure", "cancelled"):
        return check("fail", f"{what}: {outcome} (see the job log)")
    return check("not-validated", f"{what}: did not run ({outcome or 'no outcome'})")


def changes(entry, baseline):
    """metric -> (before, now, worse) for every metric both have."""
    before = baseline.get(entry["test"], {}).get(entry["part"]) or {}
    out = {}
    for metric in FAIL_WORSE:
        now, then = (entry.get("metrics") or {}).get(metric), before.get(metric)
        if now is None or then in (None, 0):
            continue
        delta = (now - then) / abs(then)
        out[metric] = (then, now, -delta if metric in HIGHER_IS_BETTER else delta)
    return out


def l2_checks(report, baseline):
    """(l2-state, l2-drift) from a regress.sh JSON report."""
    entries = report.get("results", [])
    broken = [e for e in entries if e["status"] == "FAIL"]
    skipped = [e for e in entries if e["status"] == "SKIP"]
    if broken:
        first = broken[0]
        why = (first.get("findings") or [first.get("error") or "flow failed"])[0]
        state = check("fail", f"{len(broken)} of {len(entries)} runs broke: "
                      f"{first['test']}/{first['part']} {why}"[:300])
    elif skipped:
        state = check("warn", f"{len(skipped)} of {len(entries)} tests not run: "
                      f"{skipped[0]['test']} {(skipped[0].get('notes') or [''])[0]}"[:300])
    else:
        state = check("pass", f"{len(entries)} runs held their expectations")

    tolerance, wide, better = [], [], []
    for entry in entries:
        if entry["status"] in ("DRIFT", "WARN") and any(n != ENV_NOTE for n in entry.get("notes", [])):
            tolerance.append(entry)
        for metric, (then, now, worse) in changes(entry, baseline).items():
            label = f"{entry['test']}/{entry['part']} {metric} {then:g}->{now:g} ({worse:+.0%} worse)"
            if worse > FAIL_WORSE[metric]:
                wide.append(label)
            elif -worse > IMPROVED[metric]:
                better.append(label)
    if wide:
        drift = check("fail", f"{len(wide)} beyond the wide bounds: {'; '.join(wide[:3])}"[:300])
    elif tolerance or better:
        parts = []
        if tolerance:
            parts.append(f"{len(tolerance)} beyond tolerance ("
                         + "; ".join(n for e in tolerance[:2] for n in e["notes"] if n != ENV_NOTE) + ")")
        if better:
            parts.append(f"{len(better)} much better: {'; '.join(better[:2])}")
        drift = check("warn", ", ".join(parts)[:300])
    else:
        drift = check("pass", "every metric within the tolerances of the suite")
    return state, drift


def platform_record(platform, results, not_validated, report_path):
    record = {}
    for item in results:
        name, _, outcome = item.partition("=")
        record[name] = step(outcome, name)
    for item in not_validated:
        name, _, reason = item.partition("=")
        record[name] = check("not-validated", reason)
    if report_path is not None:
        if "l2-state" in record and record["l2-state"]["result"] == "not-validated":
            record.setdefault("l2-drift", check("not-validated", record["l2-state"]["summary"]))
        elif Path(report_path).is_file():
            report = json.loads(Path(report_path).read_text())
            baseline_file = BASELINES / f"{platform}.json"
            baseline = json.loads(baseline_file.read_text()) if baseline_file.is_file() else {}
            record["l2-state"], record["l2-drift"] = l2_checks(report, baseline)
        else:
            record["l2-state"] = check("fail", "the regression suite wrote no report")
            record["l2-drift"] = check("not-validated", "no report")
    if "l2-state" in record and "l2-drift" not in record:
        record["l2-drift"] = check("not-validated", record["l2-state"]["summary"])
    unknown = sorted(set(record) - set(CHECKS))
    if unknown:
        raise SystemExit(f"unknown checks: {unknown}")
    return {"platform": platform, "checks": {k: record[k] for k in CHECKS if k in record}}


def verdict_of(checks):
    worst, reasons = "pass", []
    for platform, record in checks.items():
        for name, item in record.items():
            level = RANK[item["result"]]
            if level > RANK[worst]:
                worst, reasons = ("fail" if level == 2 else "warn"), []
            if level and level == RANK[worst]:
                reasons.append(f"{platform} {name}: {item['summary']}")
    if not reasons:
        return "pass", "every check passed on the three platforms"
    more = f" (+{len(reasons) - 1} more)" if len(reasons) > 1 else ""
    return worst, reasons[0][:300] + more


def compose(release_tag, yosys_tag, run, records, checked_at=None):
    checks = {}
    for record in records:   # a platform may come in several records (windows-native runs apart)
        checks.setdefault(record["platform"], {}).update(record["checks"])
    missing = [p for p in PLATFORMS if p not in checks]
    for platform in missing:
        checks[platform] = {"l1": check("not-validated", "no validation record from this platform")}
    checks = {p: {k: checks[p][k] for k in CHECKS if k in checks[p]} for p in PLATFORMS}
    verdict, reason = verdict_of(checks)
    return {
        "schema": SCHEMA,
        "release-tag": release_tag,
        "yosys-release-tag": yosys_tag,
        "verdict": verdict,
        "reason": reason,
        "checks": checks,
        "run": run,
        "checked-at": checked_at or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "revisions": [],
    }


def revise(document, verdict, reason, by, when=None):
    if document.get("schema") != SCHEMA:
        raise ValueError(f"schema {document.get('schema')!r}: this script writes schema {SCHEMA}")
    if verdict not in VERDICTS:
        raise ValueError(f"verdict {verdict!r}: one of {', '.join(VERDICTS)}")
    if RANK[verdict] <= RANK[document["verdict"]]:
        raise ValueError(f"{document['release-tag']} is {document['verdict']}: a revision only lowers "
                         f"the verdict ({verdict!r} is not lower); to raise it, validate again")
    if not reason.strip() or not by.strip():
        raise ValueError("a revision needs a reason and who made it")
    when = when or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    revised = dict(document)
    revised["revisions"] = list(document.get("revisions", [])) + [
        {"date": when, "verdict": verdict, "reason": reason.strip(), "by": by.strip()}]
    revised["verdict"], revised["reason"] = verdict, reason.strip()
    return revised


def headline(document):
    revised = f", lowered on {document['revisions'][-1]['date'][:10]}" if document.get("revisions") else ""
    return (f"**Validation: {document['verdict']}**{revised} — {document['reason']} "
            "(details in `VALIDATION.json`)")


def rebody(document, body):
    """The release text with its first line set to the headline: replaced if
    it already is one, put on top otherwise."""
    lines = body.splitlines()
    if lines and lines[0].startswith("**Validation:"):
        lines = lines[1:]
    return "\n".join([headline(document)] + lines) + "\n"


def title(document):
    tag = document["release-tag"]
    return f"{tag} (validation: fail)" if document["verdict"] == "fail" else tag


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("platform")
    p.add_argument("--platform", required=True, choices=PLATFORMS)
    p.add_argument("--result", action="append", default=[], metavar="CHECK=OUTCOME")
    p.add_argument("--not-validated", action="append", default=[], metavar="CHECK=REASON")
    p.add_argument("--l2-report", type=Path)
    c = sub.add_parser("compose")
    c.add_argument("--release-tag", required=True)
    c.add_argument("--yosys-release-tag", required=True)
    c.add_argument("--run", required=True)
    c.add_argument("records", nargs="*", type=Path)
    r = sub.add_parser("revise")
    r.add_argument("document", type=Path)
    r.add_argument("--verdict", required=True)
    r.add_argument("--reason", required=True)
    r.add_argument("--by", required=True)
    for name in ("headline", "title"):
        sub.add_parser(name).add_argument("document", type=Path)
    b = sub.add_parser("rebody")
    b.add_argument("document", type=Path)
    b.add_argument("body", type=Path)
    args = parser.parse_args(argv)

    if args.command == "platform":
        out = platform_record(args.platform, args.result, args.not_validated, args.l2_report)
    elif args.command == "compose":
        out = compose(args.release_tag, args.yosys_release_tag, args.run,
                      [json.loads(path.read_text()) for path in args.records])
    elif args.command == "revise":
        try:
            out = revise(json.loads(args.document.read_text()), args.verdict, args.reason, args.by)
        except ValueError as error:
            sys.exit(f"validation: {error}")
    elif args.command == "rebody":
        document = json.loads(args.document.read_text())
        sys.stdout.write(rebody(document, args.body.read_text(encoding="utf-8")))
        return 0
    else:
        document = json.loads(args.document.read_text())
        print(headline(document) if args.command == "headline" else title(document))
        return 0
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Generate receive-eight stimuli and score captured pins with the frozen profiles.

Pass the root of the extracted 538e86d tree, one tree per Python process.
Use Python 3.11+ with -B. No chip simulator or Docker is needed for prepare
or grade. audit_peer separately runs the offline sigrok input cross-check.
"""
from copy import deepcopy
from decimal import Decimal
from fractions import Fraction
from importlib import import_module
import json
from os import PathLike
from pathlib import Path
import sys


def _trial(root):
    if not __debug__:
        raise RuntimeError("verification requires Python assertions")
    root = Path(root).resolve()
    if not sys.path or sys.path[0] != str(root):
        sys.path.insert(0, str(root))
    run = import_module("experiments.build7.receive_eight.run")
    if run.HERE != root / "experiments/build7/receive_eight":
        raise RuntimeError(f"wrong trial source: {run.HERE}")
    return run


def roles(trial_root):
    return _trial(trial_root).roles()


def prepare(trial_root, seed_hex, role, outdir):
    """Write the original host.txt (50 MHz cycles) and expect.json."""
    run = _trial(trial_root)
    seed = bytes.fromhex(seed_hex)
    if seed == run.PUBLIC_SEED:
        raise ValueError("the public-example seed is reserved")
    outdir = Path(outdir)
    run.make(role, seed, outdir)
    return json.loads((outdir / "expect.json").read_text())


def _capture(run, role, outdir, pins):
    """Require complete ordered pins and the exact host history for every role."""
    from experiments.build7.receive_eight.profiles.native_trace_support import PinTrace

    expected = json.loads((Path(outdir) / "expect.json").read_text())
    if expected["role"] != role:
        raise ValueError("wrong expectation for role")
    points = [(int(c), int(h, 16), int(d, 16))
              for c, h, d in (line.split() for line in (Path(outdir) / "host.txt").read_text().splitlines())]
    rows = run.read_trace(pins) if isinstance(pins, (str, PathLike)) else list(pins)
    for t, *fields in rows:
        if not isinstance(t, (int, Fraction)) or (t * 1000).denominator != 1:
            raise ValueError(f"expected integer or picosecond-precision Fraction in ns, got {t}")
        if len(fields) != 5 or any(type(v) is not int or not 0 <= v < 256 for v in fields):
            raise ValueError(f"expected five pin octets at {t} ns")
    diagnostic = run.task_rows()[role]["kind"] == "report"
    PinTrace(rows, points, 8 if diagnostic else 255)
    return rows, expected["metadata"], diagnostic


def _ns(value):
    # Keep exact timestamps through scoring. Only the JSON summary needs strings.
    if not isinstance(value, Fraction):
        raise TypeError(type(value).__name__)
    if value.denominator == 1:
        return value.numerator
    return format(Decimal(value.numerator) / value.denominator, "f")


def grade(trial_root, role, outdir, pins):
    """Score an ns CSV path or (ns,host,drive,pads,oe,out) rows, including controls.

    Exact Fraction(ps,1000) nanoseconds are supported. The diagnostic profiles
    normally also invoke Docker on the peer's input. Run audit_peer separately
    for that cross-check. Both functional diagnostic checks are unchanged.
    """
    run = _trial(trial_root)
    mod = run.profile(role)
    from experiments.build7.receive_eight.grade import score

    def check(trace, plan):
        if not diagnostic:
            return mod.check(trace, plan)
        # PinTrace above checked all OE, pull, drive and resolution constraints.
        fields = mod.check_parts(trace, plan, mod.decode_wire)
        return dict(wire_fields=fields, reports=score(trace, plan["windows"]))

    try:
        rows, meta, diagnostic = _capture(run, role, outdir, pins)
        observed = check(rows, deepcopy(meta))
    except (ValueError, AssertionError, IndexError, KeyError) as exc:
        return dict(outcome="failed", reason=str(exc) or type(exc).__name__)

    stripped = [(t, h, d, h, 0, 0) for t, h, d, p, o, v in rows]
    controls = {}
    for name, trace, plan in (
        ("changed_expected_data", rows, mod.wrong(deepcopy(meta))),
        ("all_dut_replies_removed", stripped, meta),
    ):
        try:
            check(trace, deepcopy(plan))
        except (ValueError, AssertionError) as exc:
            controls[name] = dict(rejected=True, reason=str(exc))
        else:
            controls[name] = dict(rejected=False)
    ok = all(result["rejected"] for result in controls.values())
    return dict(outcome="pass" if ok else "checker control failed",
                observed=json.loads(json.dumps(observed, default=_ns)), controls=controls)


def audit_peer(trial_root, role, outdir, pins):
    """Run the original extra sigrok audit on the actual diagnostic input pin.

    A missing or changed decoder raises an infrastructure error, never a pass.
    """
    run = _trial(trial_root)
    mod = run.profile(role)
    rows, meta, diagnostic = _capture(run, role, outdir, pins)
    if not diagnostic:
        raise ValueError("external input audit applies only to the report roles")
    from experiments.build7.receive_eight.replay import decoder_images
    from experiments.build7.receive_eight.profiles import report_case, report_session

    original, installed = decoder_images()
    report_case.initialize()
    # The decoder projects only pad 0. Remove DUT-only activity on pad 3 so
    # every remaining transition is an exact integer ns, without rounding.
    peer = []
    for row in rows:
        if not peer or row[3] & 1 != peer[-1][3] & 1:
            peer.append(row[:5])
    if peer[-1][0] != rows[-1][0]:
        peer.append(rows[-1][:5])
    if any(t.denominator != 1 for t, *_ in peer):
        raise ValueError("nonintegral peer transition")
    peer = [(int(t), *fields) for t, *fields in peer]
    checks = []
    for case in meta["cases"]:
        part = report_session.section(peer, case["start_ns"], case["end_ns"])
        result = mod.peer.request_audit(role, case["raw"], part, case["negative"])
        checks.append({k: v for k, v in result.items() if k not in ("annotations", "decoder_image")})
    return dict(outcome="pass" if all(c["passed"] for c in checks) else "failed",
                registered_image=original, decoder_image=installed, request_checks=checks)

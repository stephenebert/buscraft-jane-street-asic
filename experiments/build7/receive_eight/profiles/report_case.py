"""Build one four-case session, independently decode its inputs and grade reports."""
from pathlib import Path
from . import catalog_peer as peer
from . import report_session
from experiments.build7.receive_eight import grade

def initialize():
    if not hasattr(peer, "catalogue"):
        from experiments.build7.census import run
        peer.source_tree(Path(run.__file__).resolve().parents[3])


def make_report(role, frame, values, phase, **settings):
    initialize()
    frames = [frame(x, i == 2) for i, x in enumerate(values)]
    points, cases, windows = report_session.stitch(frames, phase, **settings)
    for case, value in zip(cases, values):
        case["raw"] = value
    return points, {"role": role, "cases": cases, "windows": windows,
                    "allowed_oe": 8}


def check_report(rows, meta):
    for t, host, drive, pads, oe, out in rows:
        if oe & ~8 or oe & drive:
            raise ValueError(f"unexpected DUT pad driver at {t} ns")
        if ((pads ^ host) & ~oe) or ((pads ^ out) & oe):
            raise ValueError(f"resolved levels do not match drivers at {t} ns")
    initialize()
    # Rebase each actual wire recording, preserving resolved pad values.
    seen = []
    for case in meta["cases"]:
        part = report_session.section([r[:5] for r in rows], case["start_ns"], case["end_ns"])
        result = peer.request_audit(meta["role"], case["raw"], part, case["negative"])
        if not result["passed"]:
            raise ValueError(f"request {case['index']} decoded {result['decoded_fields']} from "
                             f"{result['annotation_count']} annotations, expected raw {case['raw']}, "
                             f"negative={case['negative']}")
        seen.append(result)
    return {"request_checks": seen, "reports": grade.score(rows, meta["windows"])}


def prefix(points, cycle, idle, drive=None):
    """Stop before the transition at cycle and hold idle until original end."""
    end = points[-1][0]
    if not 0 < cycle < end:
        raise ValueError("truncation outside peer waveform")
    kept = [p for p in points if p[0] < cycle]
    mask = kept[-1][2] if drive is None else drive
    rest = (idle, mask)
    if kept[-1][1:] != rest:
        kept.append((cycle, *rest))
    kept.append((end, *rest))
    return kept


def wrong_report(meta):
    from copy import deepcopy
    copy = deepcopy(meta)
    copy["windows"][0]["value"] ^= 1
    return copy

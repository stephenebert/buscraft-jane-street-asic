"""Stitch externally generated frame traces into one uninterrupted input stream."""
from bisect import bisect_right
from dataclasses import dataclass


@dataclass
class Frame:
    points: list
    anchor_cycle: int
    release_cycle: int
    expected: int


def section(rows, start_ns, end_ns):
    """Exact framed peer-input capture from the actual physical pins.

    Rebase the interval and synthesize stable boundary samples from the most
    recent row. Erase diagnostic output levels only when the decoder itself
    projects its required pin subset.
    """
    times = [r[0] for r in rows]
    if not times or start_ns < times[0] or end_ns > times[-1]:
        raise ValueError("trace does not cover the requested interval")
    lo = bisect_right(times, start_ns)
    hi = bisect_right(times, end_ns)
    result = [(0, *rows[lo - 1][1:])]
    result.extend((r[0] - start_ns, *r[1:]) for r in rows[lo:hi] if r[0] < end_ns)
    result.append((end_ns-start_ns, *rows[hi - 1][1:]))
    return result


def stitch(frames, phase, *, quiet=2000, response=1250):
    """Each peer frame carries its own specified idle and complete-field anchor.

    'phase', 'quiet', 'response', anchors and host points are 50 MHz cycles.
    Captures and scoring windows use nanoseconds. The initial idle phase is
    independent of the frame data. 'quiet' includes > a full 1 Mbaud report.
    'response' bounds the start-time slack for the diagnostic answer.
    """
    if len(frames) != 4 or not 0 < response < quiet:
        raise ValueError("expected two good, one bad and one recovery frame")
    start = phase
    points = [(0, frames[0].points[0][1], frames[0].points[0][2])]
    cases = []
    windows = []
    for i, frame in enumerate(frames):
        events = frame.points
        if not events or events[0][0] != 0 or any(b[0] <= a[0] for a,b in zip(events,events[1:])):
            raise ValueError("unordered wire events")
        for rel, level, drive in events:
            if (level, drive) != points[-1][1:]:
                points.append((start + rel, level, drive))
        end = start + events[-1][0]
        if not 0 <= frame.anchor_cycle <= frame.release_cycle <= events[-1][0]:
            raise ValueError("invalid frame anchor")
        cases.append({"index": i, "negative": i == 2, "start_ns": start * 20,
                      "end_ns": end * 20})
        if i != 2:
            windows.append({"value": frame.expected,
                            "first_ns": (start + frame.anchor_cycle) * 20,
                            "last_ns": (end + response) * 20})
        start = end + quiet
    points.append((start, *points[-1][1:]))
    return points, cases, windows

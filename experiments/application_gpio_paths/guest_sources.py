# SPDX-License-Identifier: GPL-2.0-only
"""Observe the actual V2 event metadata without changing stimulus or decisions."""
from experiments.both_edge_repair.guest_sources import guest as original_guest, physical_outputs
from experiments.both_edge_repair.patches import once


def guest(spec):
    text = original_guest(spec)
    if spec["abi"] == "v2":
        old = '            printf("LI_EVENT id=%u timestamp=%llu\\n", data.id, (unsigned long long)data.timestamp_ns);'
        new = old + '\n' + '            printf("AP_V2 offset=%u seqno=%u line_seqno=%u timestamp=%llu\\n", data.offset, data.seqno, data.line_seqno, (unsigned long long)data.timestamp_ns);'
        text = once(text, old, new)
    return text

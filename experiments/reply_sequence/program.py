"""Compatibility entry for the qualified sequence experiment.

The production generator lives in tools.reply_sequence. Historical experiments
retain assembled_program(..., watchdog=64); the production convenience API/CLI
selects an explicit clock profile and defaults to40MHz. No hardware I/O occurs.
"""
from tools.reply_sequence import (
    MAX_FRAMES, HEALTHY_FAULT_RECOVERY, assembled_program,
)

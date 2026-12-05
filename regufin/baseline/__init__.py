"""Deterministic earliest-deadline-first baseline (RF-4-004).

`construct(spec)` returns a result document the independent checker accepts unchanged. The baseline is a
producer: it never imports `coptpy`, `regufin.model`, the adapter, or the checker, and it never claims
optimality or infeasibility.
"""

from .edf import RULES, construct, construct_file, construct_json, load, record_digest

__all__ = ["RULES", "construct", "construct_file", "construct_json", "load", "record_digest"]

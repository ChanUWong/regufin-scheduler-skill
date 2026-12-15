"""Deterministic template front end for the scheduling specification.

A human-readable, line-oriented template is compiled into the *existing* specification document shape --
no network, no model, no paid service, standard library only -- and the result is handed to
``regufin.spec.validate``. Refusals carry the line that caused them and the JSON Pointer the missing value
would have occupied, and nothing is written when one is raised.

The package deliberately imports no language-model layer and no HTTP client: it is the deterministic path.
"""
from __future__ import annotations

from .build import build_document, compile_file, compile_text
from .errors import TemplateRefusal, item
from .mapping import FIELDS, GENERATED_STATUS, PROVENANCE, REPEATABLE, SECTIONS, SOURCES, TEMPLATE_ONLY
from .parser import parse_text

__all__ = ["TemplateRefusal", "FIELDS", "GENERATED_STATUS", "PROVENANCE", "REPEATABLE", "SECTIONS",
           "SOURCES", "TEMPLATE_ONLY", "build_document", "compile_file", "compile_text", "item",
           "parse_text"]

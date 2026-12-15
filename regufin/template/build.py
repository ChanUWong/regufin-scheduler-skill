"""Assemble a specification document from parsed template blocks.

Two rules hold everything together:

* **Nothing is invented.** A key a template does not state is a key the document does not state, so a
  missing required value is a refusal that names the JSON Pointer it would have occupied and the template
  key that would have filled it -- never a default.
* **The specification validator decides validity.** This module only assembles; the document it returns is
  handed to ``regufin.spec.validate`` by the caller, and a document that validator refuses is not written.
  There is no second, looser set of rules here.
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .errors import TemplateRefusal, item, refuse
from .mapping import (FIELDS, GENERATED_STATUS, PROVENANCE, REPEATABLE, SECTIONS, SOURCES,
                      TEMPLATE_ONLY)
from .parser import parse_text

_STRING_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:+/\-]*$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_BOOLS = {"true": True, "false": False}
_LIST_KINDS = ("string_list", "int_list", "date_list")

#: Where each section's object lives. ``batch`` is the document root.
BASE = {"batch": "", "planning_window": "/planning_window", "calendar": "/calendar",
        "budget": "/budget", "employee": "/employees", "task": "/tasks",
        "route": "/tasks/0/outsourcing/routes"}

_MISSING = object()


def _states_zero(entry):
    """True only when the template *literally* states zero for this key.

    The three states are kept apart on purpose: absent (``entry is None``) is not zero, a stated
    ``0`` / ``0.0`` / ``-0`` is zero, and anything unparsable is left to ``_convert`` so it is refused
    with its own message rather than silently counted as absent.
    """
    if entry is None:
        return False
    try:
        return Decimal(entry[0]) == 0
    except InvalidOperation:
        return False


def compile_text(text: str, origin: str = "<template>"):
    return build_document(parse_text(text, origin), origin=origin)


def compile_file(path):
    text = Path(path).read_text(encoding="utf-8")
    return build_document(parse_text(text, str(path)), origin=str(path))


# ---------------------------------------------------------------------------------------------------------------
# values
# ---------------------------------------------------------------------------------------------------------------

def _convert(kind, raw, *, section, key, line, origin, pointer):
    def bad(problem, reason="bad-value"):
        refuse(reason, problem, template=origin, line=line, pointer=pointer,
               template_key="%s.%s" % (section, key))

    if kind in _LIST_KINDS:
        if raw == "":
            return []
        tokens = [token.strip() for token in raw.split(",")]
        if any(token == "" for token in tokens):
            bad("a list may not contain an empty item; write `%s =` for the empty list" % key)
        element_kind = kind[: -len("_list")]
        return [_convert(element_kind, token, section=section, key=key, line=line, origin=origin,
                         pointer=pointer) for token in tokens]
    if kind == "string":
        if not raw:
            bad("`%s` is empty" % key)
        if not _STRING_RE.match(raw):
            bad("`%s` must be a single token without whitespace, got %r" % (key, raw))
        return raw
    if kind == "text":
        if not raw:
            bad("`%s` is empty" % key)
        return raw
    if kind == "bool":
        if raw not in _BOOLS:
            bad("`%s` must be exactly `true` or `false`, got %r" % (key, raw))
        return _BOOLS[raw]
    if kind == "date":
        if not _DATE_RE.match(raw):
            bad("`%s` must be written as YYYY-MM-DD, got %r" % (key, raw))
        try:
            date.fromisoformat(raw)
        except ValueError:
            bad("`%s`: %r is not a calendar date" % (key, raw))
        return raw
    if kind in ("number", "int"):
        try:
            value = Decimal(raw)
        except InvalidOperation:
            refuse("unparsable-number", "`%s`: %r is not a number" % (key, raw), template=origin,
                   line=line, pointer=pointer, template_key="%s.%s" % (section, key))
        if not value.is_finite():
            refuse("unparsable-number", "`%s`: %r is not a finite number" % (key, raw), template=origin,
                   line=line, pointer=pointer, template_key="%s.%s" % (section, key))
        if value < 0:
            refuse("out-of-range", "`%s` is negative (%s); this field is a non-negative amount" % (key, raw),
                   template=origin, line=line, pointer=pointer, template_key="%s.%s" % (section, key))
        if kind == "int":
            if value != value.to_integral_value():
                bad("`%s` must be a whole number, got %r" % (key, raw))
            number = int(value)
            if key == "working_weekdays" and (number < 1 or number > 7):
                refuse("out-of-range", "`%s` is %d; ISO weekday numbering runs 1..7" % (key, number),
                       template=origin, line=line, pointer=pointer,
                       template_key="%s.%s" % (section, key))
            return number
        return float(value)
    refuse("bad-value", "the format does not define kind %r" % (kind,), template=origin, line=line,
           pointer=pointer, template_key="%s.%s" % (section, key))


class _Assembler:
    """Collects values, remembers every missing required leaf, and keeps the line that stated each one."""

    def __init__(self, origin):
        self.origin = origin
        self.items = []

    def value(self, block, key, required=None):
        section = block["section"]
        relative, kind, declared_required = FIELDS[section][key]
        if required is None:
            required = declared_required
        pointer = _base_of(block, key) + relative
        if key not in block["entries"]:
            if required:
                self.items.append(item(
                    "missing-leaf",
                    "`%s` is not stated in this `[%s]` block and it has no default" % (key, section),
                    pointer=pointer, template_key="%s.%s" % (section, key), line=block["line"]))
            return None
        raw, line = block["entries"][key]
        return _convert(kind, raw, section=section, key=key, line=line, origin=self.origin,
                        pointer=pointer)


def _base_of(block, key=None):
    """The pointer prefix of a block, computed from the block itself (index assigned in document order)."""
    return block["base"]


# ---------------------------------------------------------------------------------------------------------------
# document
# ---------------------------------------------------------------------------------------------------------------

def build_document(blocks, origin="<template>"):
    grouped = {}
    for block in blocks:
        grouped.setdefault(block["section"], []).append(block)

    assembly = _Assembler(origin)

    # Index every repeatable block before any value is converted, so a refusal can name its final pointer.
    for section in REPEATABLE:
        for index, block in enumerate(grouped.get(section, [])):
            block["base"] = "%s/%d" % (BASE[section], index)
    for section in SECTIONS:
        for block in grouped.get(section, []):
            block["base"] = BASE[section]
    for block in grouped.get(SOURCES, []):
        block["base"] = "/_sources/%s" % block["name"]

    for section in ("employee", "task"):
        if section not in grouped:
            first_key = next(iter(FIELDS[section]))
            assembly.items.append(item(
                "missing-section", "the template has no `[%s]` block" % section,
                pointer="%s/0%s" % (BASE[section], FIELDS[section][first_key][0]),
                template_key="[%s]" % section, line=None))

    batch = grouped["batch"][0]
    document = {"spec_version": assembly.value(batch, "spec_version"),
                "schema_version": assembly.value(batch, "schema_version"),
                "status": GENERATED_STATUS,
                "currency": assembly.value(batch, "currency"),
                "hours_unit": assembly.value(batch, "hours_unit")}

    window = grouped["planning_window"][0]
    document["planning_window"] = {"start_date": assembly.value(window, "start_date"),
                                  "end_date": assembly.value(window, "end_date")}

    calendar = grouped["calendar"][0]
    document["calendar"] = {"working_weekdays": assembly.value(calendar, "working_weekdays"),
                            "non_working_dates": assembly.value(calendar, "non_working_dates")}

    budget = grouped["budget"][0]
    document["budget"] = {"approved_amount_hkd": assembly.value(budget, "approved_amount_hkd")}

    employees = []
    for block in grouped.get("employee", []):
        employee = {}
        # An employee with zero overtime capacity may not state a rate: `docs/INPUT_SCHEMA.md` BLK-06
        # forbids `overtime_rate_hkd_per_hour` whenever `overtime_cap_hours = 0`, so requiring the rate
        # unconditionally made that employee unrepresentable in a template -- either the rate was
        # omitted and the template refused, or it was supplied and the validator refused. The rate is
        # therefore required exactly when the cap is positive; with a zero cap it is simply not stated,
        # which is a third state, not a default of 0. A stated rate with a zero cap is still handed to
        # the validator, which refuses it (BLK-06) -- this module does not invent a second rule.
        zero_capacity = _states_zero(block["entries"].get("overtime_cap_hours"))
        for key in FIELDS["employee"]:
            relaxed = (key == "overtime_rate_hkd_per_hour" and zero_capacity)
            value = assembly.value(block, key, required=False if relaxed else None)
            if key in block["entries"]:
                employee[key] = value
        employees.append(employee)
    document["employees"] = employees

    tasks = []
    for block in grouped.get("task", []):
        task = {}
        for key in FIELDS["task"]:
            if key.startswith("outsourcing."):
                continue
            value = assembly.value(block, key)
            if key in block["entries"]:
                task[key] = value
        # A task states its deadline one of two ways; silence is not one of them.
        if "deadline_date" not in block["entries"] and "statutory_deadline_date" not in block["entries"]:
            assembly.items.append(item(
                "missing-leaf",
                "this task states no deadline: give `deadline_date`, or `statutory_deadline_date` together "
                "with `deadline_buffer_days`",
                pointer=block["base"] + "/deadline_date", template_key="task.deadline_date",
                line=block["line"]))
        outsourcing = {}
        for key in ("outsourcing.permitted", "outsourcing.price_override_hkd"):
            value = assembly.value(block, key)
            if key in block["entries"]:
                outsourcing[key.split(".", 1)[1]] = value
        outsourcing["routes"] = []
        task["outsourcing"] = outsourcing
        tasks.append(task)
    document["tasks"] = tasks

    index_of = {}
    for index, task in enumerate(tasks):
        if "task_id" in task:
            index_of.setdefault(task["task_id"], index)

    for block in grouped.get("route", []):
        entry = block["entries"].get("task")
        if entry is None:
            assembly.items.append(item(
                "missing-leaf",
                "a `[route]` block must name its task with `task = <task_id>`",
                pointer=block["base"], template_key="route.task", line=block["line"]))
            continue
        raw, line = entry
        parent = index_of.get(raw)
        if parent is None:
            assembly.items.append(item(
                "bad-value",
                "`task = %s` does not name a task_id declared by a `[task]` block" % raw,
                pointer=block["base"], template_key="route.task", line=line))
            continue
        routes = tasks[parent]["outsourcing"]["routes"]
        block["base"] = "/tasks/%d/outsourcing/routes/%d" % (parent, len(routes))
        route = {}
        for key in FIELDS["route"]:
            if key in TEMPLATE_ONLY["route"]:
                continue
            value = assembly.value(block, key)
            if key in block["entries"]:
                route[key] = value
        routes.append(route)

    sources = {}
    for block in grouped.get(SOURCES, []):
        name = block["name"]
        if name in sources:
            assembly.items.append(item(
                "duplicate-source",
                "`[source:%s]` is defined twice (first at line %d)" % (name, sources[name][1]),
                pointer="/_sources/%s" % name, template_key="source.%s" % name, line=block["line"]))
            continue
        body = {}
        for key in FIELDS[SOURCES]:
            value = assembly.value(block, key)
            if key in block["entries"]:
                body[key] = value
        sources[name] = (body, block["line"])

    document_sources = []
    for block in grouped.get(PROVENANCE, []):
        for pointer, (raw, line) in block["entries"].items():
            if not pointer.startswith("/"):
                assembly.items.append(item(
                    "unknown-pointer",
                    "a `[provenance]` key must be a JSON Pointer beginning with `/`, got %r" % pointer,
                    pointer=pointer, template_key="provenance", line=line))
                continue
            if raw not in sources:
                assembly.items.append(item(
                    "unknown-source",
                    "`%s` is not defined by any `[source:%s]` block" % (raw, raw),
                    pointer=pointer, template_key="provenance", line=line))
                continue
            document_sources.append((pointer, sources[raw][0], line))

    if assembly.items:
        raise TemplateRefusal(assembly.items[0]["kind"], assembly.items, template=origin)

    document["_sources"] = {}
    dangling = []
    for pointer, body, line in document_sources:
        if _resolve(document, pointer) is _MISSING:
            dangling.append(item("unknown-pointer",
                                 "nothing in the compiled document sits at this pointer",
                                 pointer=pointer, template_key="provenance", line=line))
            continue
        document["_sources"][pointer] = body
    if dangling:
        raise TemplateRefusal("unknown-pointer", dangling, template=origin)
    return document


def _resolve(document, pointer):
    node = document
    for token in pointer.split("/")[1:]:
        token = token.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict):
            if token not in node:
                return _MISSING
            node = node[token]
        elif isinstance(node, list):
            if not token.isdigit() or int(token) >= len(node):
                return _MISSING
            node = node[int(token)]
        else:
            return _MISSING
    return node

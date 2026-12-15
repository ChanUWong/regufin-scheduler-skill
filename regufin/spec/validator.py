"""B-4 — deterministic validation of a candidate scheduling specification.

**What this module is.** One pure function, `validate(document)`, that decides whether a candidate
specification is acceptable and, if it is, returns a digest a later confirmation can bind to
(`PHASE_3B_SCOPE.md` §B-4 criteria 8–10). It is the definition of "a valid candidate", which is why it lives
here and not inside the generator.

**What it deliberately is not.**
  * It imports nothing that can reach a provider: no LLM client, no runtime layer, no HTTP client, no
    SDK. It is importable with every provider-facing module absent, which is how this package is tested.
  * It never reads the clock, the environment, a file, a random source or a global. `import os` does not
    appear; `datetime.now` does not appear. Same document in ⇒ same verdict and same digest out, always.
  * It is not the input validator. `regufin/validate/` answers "may this confirmed input be
    scheduled?" and owns day indices, the calendar and `_sources` coverage in depth. This module answers the
    narrower Phase 3B question "is this candidate specification well-formed and non-relaxing?" — it does not
    derive day indices, build `R*_j`, run a calendar or touch COPT.

**Refusal conventions reused, not reinvented.** Numeric leaves follow the Phase 3A semantics of
`src/regufin/verify/derive.py:91–110`: a `bool` is not a number, `None` is not a number, and a non-finite
value (`inf`, `-inf`, `nan`, including the bare `NaN` / `Infinity` JSON literals that `json` routes through
`parse_constant`) is refused rather than carried into arithmetic. The wording of the message mirrors
`_finite`'s ("must be a finite number, got ...") so the two layers do not read as two different rules. The
*code* is this module's own (`SPEC_NON_FINITE`), because a B-4 verdict must be machine-readable by code, not
by string match.

**Not fail-fast.** Every defect is collected before returning, so a caller sees the whole list; criterion 5
is satisfied by construction, and a document with eleven problems reports eleven. The one ordering guarantee
is that structural defects are found before semantic ones on the same leaf, so a relaxation rule never fires
on a value whose type was already wrong.
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

# --------------------------------------------------------------------------------------------------
# Violation vocabulary. One code per refusal family the scope names, plus the structural case a caller
# must be able to distinguish from "the document was fine".
# --------------------------------------------------------------------------------------------------

NOT_OBJECT = "SPEC_NOT_OBJECT"
MISSING_FIELD = "SPEC_MISSING_FIELD"
WRONG_TYPE = "SPEC_WRONG_TYPE"
NON_NUMERIC = "SPEC_NON_NUMERIC"
NON_FINITE = "SPEC_NON_FINITE"
UNKNOWN_FIELD = "SPEC_UNKNOWN_FIELD"
RELAXES_CONSTRAINT = "SPEC_RELAXES_CONSTRAINT"
#: `D-045`: a malformed value has **no direction** — it neither eases nor tightens the feasible set, it simply
#: is not a value the schema admits. One code for all of them, each naming the schema block id it enforces, so
#: there is one vocabulary and not a second one beside `M-BLK-xx`.
VALUE_OUT_OF_RANGE = "SPEC_VALUE_OUT_OF_RANGE"

CODES = frozenset(
    (NOT_OBJECT, MISSING_FIELD, WRONG_TYPE, NON_NUMERIC, NON_FINITE, UNKNOWN_FIELD, RELAXES_CONSTRAINT,
     VALUE_OUT_OF_RANGE)
)


class Violation(object):
    """One refusal: a stable code, the offending JSON-Pointer location, and a human sentence."""

    __slots__ = ("code", "location", "message")

    def __init__(self, code: str, location: str, message: str) -> None:
        self.code = code
        self.location = location
        self.message = message

    def as_dict(self) -> Dict[str, str]:
        return {"code": self.code, "location": self.location, "message": self.message}

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, Violation)
            and (self.code, self.location, self.message) == (other.code, other.location, other.message)
        )

    def __hash__(self) -> int:
        return hash((self.code, self.location, self.message))

    def __repr__(self) -> str:
        return "Violation(%r, %r)" % (self.code, self.location)


class Result(object):
    """The verdict. `digest` is populated only when the document was accepted."""

    __slots__ = ("accepted", "violations", "digest")

    def __init__(self, accepted: bool, violations: Tuple[Violation, ...], digest: Optional[str]) -> None:
        self.accepted = accepted
        self.violations = tuple(violations)
        self.digest = digest

    def describe(self) -> str:
        head = "ACCEPTED digest=%s" % (self.digest,) if self.accepted else "REFUSED %d violation(s)" % (
            len(self.violations),)
        return "\n".join([head] + ["  %s at %s: %s" % (v.code, v.location or "/", v.message)
                                   for v in self.violations])

    def __repr__(self) -> str:
        return "Result(accepted=%r, violations=%d, digest=%r)" % (
            self.accepted, len(self.violations), self.digest)


# --------------------------------------------------------------------------------------------------
# Canonical form and digest. Sorted keys, no insignificant whitespace, UTF-8 -- the same shape
# `INPUT_SCHEMA.md` §1 defines for `content_hash`, so a confirmation can bind to a stable string.
# --------------------------------------------------------------------------------------------------


def canonical_json(document: Any) -> str:
    """The canonical text of a document. Raises `TypeError`/`ValueError` if it cannot be serialised."""
    return json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False)


def digest_of(document: Any) -> str:
    """SHA-256 of the canonical text, as lowercase hex."""
    return hashlib.sha256(canonical_json(document).encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------------------------------
# The field registry: transcribed from docs/INPUT_SCHEMA.md §2-§5. Unknown names are refused, so this
# table *is* the permitted vocabulary and a typo in a generator is caught rather than ignored.
# Entry: name -> (type tag, required)
# --------------------------------------------------------------------------------------------------

_TOP = {
    "spec_version": ("string", True),
    "schema_version": ("string", True),
    "status": ("string", True),
    # R in `INPUT_SCHEMA.md` §2 with the range `draft | confirmed`. A 3B candidate is pre-confirmation, so the
    # only value it can legally carry is `draft`; the enum itself is not enforced here (see the unimplemented
    # range checks listed in the RF-7-002 notes).
    "content_hash": ("string", False),
    "confirmed_at": ("string", False),
    "confirmed_by": ("string", False),
    "currency": ("string", True),
    "hours_unit": ("string", True),
    "planning_window": ("object", True),
    "calendar": ("object", True),
    "budget": ("object", True),
    "employees": ("array", True),
    "tasks": ("array", True),
    # R in `INPUT_SCHEMA.md` §2 (`BLOCK`, BLK-14). It was optional here until the schema-equality test measured
    # the divergence; an absent `_sources` is now a missing required field *and* makes every `permitted: true`
    # unapproved, which is the same conclusion reached from the other side in `_check_approvals_recorded`.
    "_sources": ("object", True),
}

_WINDOW = {"start_date": ("date", True), "end_date": ("date", True)}
#: RF-4A-030: `week_partition` is the document's own date -> week boundary (`[{date, week_id}]`). Registered
#: here because the compiler gate (`regufin.spec.validate`) refuses any name it does not know, and without the
#: row a template that declares a weekly overtime cap was refused at compile time — before the checker's
#: weekly-cap logic could ever see it (FT-20). Optional: a document that states no partition is unchanged
#: byte for byte, exactly as for every other optional row. The element shape is checked by
#: `validate/checks.py` (`_WEEK_ENTRY_KEYS`, `BLK-WK-01..05`), which is the layer that owns the contract.
_CALENDAR = {
    "working_weekdays": ("int_array", True),
    "non_working_dates": ("date_array", True),
    "week_partition": ("array", False),
}
_BUDGET = {"approved_amount_hkd": ("number", True)}
_EMPLOYEE = {
    "employee_id": ("string", True),
    "regular_hours_per_day": ("number", True),
    "overtime_cap_hours": ("number", True),
    # RF-4A-030: the weekly cap the specification may declare. Optional, and `null` is how a firm says "not
    # declared", so this row must never be required (FT-20: it was missing here while the validate layer
    # already implemented `BLK-05` for it, which is what made the cap unreachable through the template gate).
    "overtime_cap_hours_per_week": ("number", False),
    "overtime_rate_hkd_per_hour": ("number", False),
    "eligible_task_ids": ("string_array", True),
    "authorised": ("bool", True),
    "unavailable_dates": ("date_array", True),
    "salary_hkd_per_period": ("number", True),
}
_TASK = {
    "task_id": ("string", True),
    "client_id": ("string", True),
    "duration_hours": ("number", True),
    "statutory_deadline_date": ("date", False),
    # Conditional, by `D-044`: `:96`'s `R` is qualified by the BLOCK column in the same row, which points at
    # `M-BLK-10` (iii) — "absent **while `statutory_deadline_date` is supplied**" — and `:108` gives the field
    # its only function, `statutory_deadline_date − deadline_buffer_days`. The string names the sibling field
    # the requirement is conditional on; `_check_object` reads it. When neither date is present the buffer has
    # no role, which is the shape of `data/cases/rc-1.json`.
    "deadline_buffer_days": ("int", "statutory_deadline_date"),
    "deadline_date": ("date", False),
    "ready_date": ("date", True),
    "documents": ("array", False),
    "outsourcing": ("object", True),
    "statutory_filing_fee_hkd": ("number", False),
    # D-188 / RF-6A-001: optional, backward-compatible extension. **Absent means the term is off at
    # exactly 0** -- that is declared behaviour (the absent key is not a missing mandatory financial
    # fact), not an inference from silence. A *present* value must still be well formed; see
    # `_value_range_pass`.
    "internal_cost_per_hour_hkd": ("number", False),
}
_DOCUMENT = {"doc_id": ("string", True), "ready_date": ("date", True)}
_OUTSOURCING = {
    "permitted": ("bool", True),
    "routes": ("array", True),
    # D-188 / RF-6A-001: replaces `routes[].package_price_hkd` for the selected route of this task.
    # Optional; absent => the route price is used, exactly as before.
    "price_override_hkd": ("number", False),
}
_ROUTE = {
    "route_id": ("string", True),
    "provider_id": ("string", True),
    "package_price_hkd": ("number", True),
    "intake_date": ("date", True),
    "promised_completion_date": ("date", True),
    "permitted": ("bool", True),
    # D-188 / RF-6A-001: optional add-on, charged only when this route is the selected one.
    "surcharge_hkd": ("number", False),
}
_SOURCE = {
    "kind": ("string", True),
    "ref_id": ("string", True),
    "locator": ("string", True),
    "retrieved_at": ("string", True),
    "verification": ("string", True),
}

_NUMERIC_TAGS = ("number", "int")


def _is_number(value: Any) -> bool:
    """A JSON number, excluding bools — `True` is not `1.0` here (Phase 3A `_num`, checks.py:56)."""
    return not isinstance(value, bool) and isinstance(value, (int, float))


def _is_int(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, int)


def _is_finite_number(value: Any) -> bool:
    """A JSON number that a range can be evaluated against.

    `nan` and `±inf` are refused once, as `SPEC_NON_FINITE`. They are not "out of range" — an infinite number
    is not near the boundary of `0 < v ≤ 24`, it has no position at all — and they do not ease anything: `-inf`
    hours is not a smaller workload, it is not a workload. Comparing them against a bound would report one
    defect twice under a second code and, for the easing branches, would attribute a direction to a value that
    has none (`D-045`).
    """
    return _is_number(value) and math.isfinite(value)


def _is_two_dp(value: Any) -> bool:
    """True when a finite JSON number is written with at most two decimal places.

    Money leaves in this schema are 2 dp (§4/§5, e.g. `package_price_hkd` "> 0, 2 dp").

    **Why not `decimal`.** This module imports exactly six standard-library pieces and
    `tests/spec/test_purity.py::SourcePurityTest` pins that set, so `Decimal` is not available here.
    The arithmetic replacement is scale-and-round: multiply by 100, and require the result to be an
    integer within a tolerance far smaller than the smallest unit of money (half a cent is 0.5 in the
    scaled domain; the tolerance is 1e-6). `12.345` scales to 1234.4999999999998, whose distance from
    the nearest integer is 0.5, so it is refused; `12.34` scales to 1233.9999999999998, distance
    2e-13, so it is accepted. This is a *tolerance*, not a rounding of the author's figure: no value
    is ever changed, only accepted or refused.

    Non-finite and non-numeric values have no scaled integer to test and are refused here; their type
    and range checks report them separately.
    """
    if not _is_finite_number(value):
        return False
    scaled = float(value) * 100.0
    return abs(scaled - round(scaled)) <= 1e-6


def _is_date(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _tag_matches(tag: str, value: Any) -> bool:
    if tag == "string":
        return isinstance(value, str)
    if tag == "bool":
        return isinstance(value, bool)
    if tag == "number":
        return _is_number(value)
    if tag == "int":
        return _is_int(value)
    if tag == "date":
        return _is_date(value)
    if tag == "object":
        return isinstance(value, dict)
    if tag == "array":
        return isinstance(value, list)
    if tag == "string_array":
        return isinstance(value, list) and all(isinstance(item, str) for item in value)
    if tag == "int_array":
        return isinstance(value, list) and all(_is_int(item) for item in value)
    if tag == "date_array":
        return isinstance(value, list) and all(_is_date(item) for item in value)
    raise AssertionError("unknown type tag %r in the field registry" % (tag,))


_LABEL = {
    "string": "a string",
    "bool": "a boolean",
    "number": "a number",
    "int": "an integer",
    "date": "an ISO-8601 date string",
    "object": "an object",
    "array": "an array",
    "string_array": "an array of strings",
    "int_array": "an array of integers",
    "date_array": "an array of ISO-8601 date strings",
}


def _join(location: str, token: Any) -> str:
    """JSON-Pointer join, with RFC 6901 escaping so a location is addressable."""
    token = str(token).replace("~", "~0").replace("/", "~1")
    return "%s/%s" % (location, token) if location else "/%s" % (token,)


class _Collector(object):
    """Accumulates violations. Never raises for a document defect — a defect is data, not an exception."""

    def __init__(self) -> None:
        self.items: List[Violation] = []

    def add(self, code: str, location: str, message: str) -> None:
        self.items.append(Violation(code, location, message))


def _check_numeric_leaf(value: Any, location: str, wants_int: bool, out: _Collector) -> bool:
    """The Phase 3A numeric gate (`src/regufin/verify/derive.py:91–110`), applied to one numeric leaf.

    Three refusals, in the order a reader would ask them:

      * `bool` and `None` are **not numbers** — `True is not 1` (`checks.py:56`) and `None is not 0` — so they
        are `SPEC_NON_NUMERIC`, not a type mismatch of some other kind. This is the one place the two
        numeric codes are separated from `SPEC_WRONG_TYPE`: a numeric leaf that is not a number is a missing
        or sloppy figure, while a string where an array belongs is a different mistake.
      * a non-finite value (`inf`, `-inf`, `nan`, including the bare `NaN` / `Infinity` JSON literals that
        `json` routes through `parse_constant`) is `SPEC_NON_FINITE`. The message mirrors `_finite`'s wording
        so the two layers read as one rule rather than two conventions.
      * an `int` leaf holding a float (`2.0` where a whole number of days is meant) is `SPEC_WRONG_TYPE`.
    """
    if isinstance(value, bool) or value is None or not isinstance(value, (int, float)):
        out.add(NON_NUMERIC, location, "must be a number, got %r" % (value,))
        return False
    if not math.isfinite(float(value)):
        out.add(NON_FINITE, location, "must be a finite number, got %r" % (value,))
        return False
    if wants_int and not isinstance(value, int):
        out.add(WRONG_TYPE, location, "must be an integer, got %r" % (value,))
        return False
    return True


def _items(container: Dict[str, Any], name: str) -> List[Tuple[int, Any]]:
    """The elements of a list-valued field, or nothing.

    A wrong-typed field has already been reported as `SPEC_WRONG_TYPE`; iterating it here would multiply that
    one defect into one violation per character of a string, which is the opposite of a located refusal.
    """
    value = container.get(name)
    if not isinstance(value, list):
        return []
    return list(enumerate(value))


def _check_object(value: Any, location: str, registry: Dict[str, Tuple[str, Any]],
                  out: _Collector) -> bool:
    """Type-check one object against its registry; refuse unknown names and missing required ones.

    Requiredness is three-valued (`D-044`): `True` is required unconditionally, `False` is optional, and a
    **string** names a sibling field the requirement is conditional on — `"deadline_buffer_days"` is required
    iff `statutory_deadline_date` is supplied, because the buffer's only function is
    `statutory_deadline_date − deadline_buffer_days` (`INPUT_SCHEMA.md:96`, `:108`, `M-BLK-10` (iii)). A
    conditional absence is reported as `SPEC_MISSING_FIELD`, not as a relaxation: the field is absent, and
    absence has no direction.
    """
    if not isinstance(value, dict):
        out.add(WRONG_TYPE, location or "/", "must be an object, got %s" % (type(value).__name__,))
        return False
    for name, (tag, required) in sorted(registry.items()):
        here = _join(location, name)
        if name not in value:
            if required is True:
                out.add(MISSING_FIELD, here, "required field is missing")
            elif isinstance(required, str) and required in value:
                out.add(MISSING_FIELD, here,
                        "required when %r is supplied, and it is (INPUT_SCHEMA M-BLK-10 (iii): the buffer is "
                        "the only thing that turns a statutory date into an internal deadline)" % (required,))
            continue
        leaf = value[name]
        if tag in _NUMERIC_TAGS:
            _check_numeric_leaf(leaf, here, tag == "int", out)
            continue
        if not _tag_matches(tag, leaf):
            out.add(WRONG_TYPE, here, "must be %s, got %r" % (_LABEL[tag], leaf))
    for name in sorted(value):
        if name not in registry:
            out.add(UNKNOWN_FIELD, _join(location, name),
                    "not a field of this schema; the permitted names are %s"
                    % (", ".join(sorted(registry)),))
    return True


# --------------------------------------------------------------------------------------------------
# Semantic pass: values that parse but would relax a mandatory constraint.
# Each rule names the constraint it protects, so a refusal is traceable to A-H rather than to taste.
# --------------------------------------------------------------------------------------------------


def _relaxation_pass(document: Dict[str, Any], out: _Collector) -> None:
    _check_deadline_not_relaxed(document, out)
    _check_overtime_rate(document, out)
    _check_client_id_atomicity(document, out)
    _check_approvals_recorded(document, out)


def _check_deadline_not_relaxed(document: Dict[str, Any], out: _Collector) -> None:
    """H / `M-BLK-13`: the internal deadline may be stricter than statutory−buffer, never later."""
    for i, task in enumerate(document.get("tasks") or []):
        if not isinstance(task, dict):
            continue
        statutory = task.get("statutory_deadline_date")
        supplied = task.get("deadline_date")
        buffer = task.get("deadline_buffer_days")
        if not (_is_date(statutory) and _is_date(supplied)) or not _is_int(buffer):
            continue
        allowed = date.fromisoformat(statutory).toordinal() - buffer
        if date.fromisoformat(supplied).toordinal() > allowed:
            out.add(
                RELAXES_CONSTRAINT,
                _join(_join("/tasks", i), "deadline_date"),
                "deadline_date %s is later than statutory_deadline_date %s minus the %d-day buffer; "
                "accepting it would relax constraint H (INPUT_SCHEMA M-BLK-13). A later internal "
                "deadline is the one direction this schema cannot represent"
                % (supplied, statutory, buffer),
            )


def _check_overtime_rate(document: Dict[str, Any], out: _Collector) -> None:
    """Retired — see `_value_range_pass`.

    This rule and the `overtime_rate_hkd_per_hour` branch of the value-range pass describe the same defect
    (a zero rate with a positive cap), and after `D-045` both would fire `SPEC_RELAXES_CONSTRAINT` at the same
    location, i.e. one defect reported twice. The single rule now lives in the value-range pass, where its
    message quotes both rows the schema uses for it — `:80` `BLK-06` (`v > 0` when required) and `:188`
    `M-BLK-02` (the cross-field consequence). The function is kept, uncalled, only so that the deletion is
    visible in the diff rather than disappearing from it.
    """
    return


def _check_client_id_atomicity(document: Dict[str, Any], out: _Collector) -> None:
    """A: one client ⇔ one package ⇔ one task. Two tasks on one client split a package."""
    seen: Dict[str, int] = {}
    for i, task in enumerate(document.get("tasks") or []):
        if not isinstance(task, dict):
            continue
        client = task.get("client_id")
        if not isinstance(client, str) or not client.strip():
            continue
        if client in seen:
            out.add(
                RELAXES_CONSTRAINT,
                _join(_join("/tasks", i), "client_id"),
                "client_id %r already used by task index %d: two tasks on one client would describe one "
                "package twice and split it across days (constraint A atomicity, defect D-02)"
                % (client, seen[client]),
            )
        else:
            seen[client] = i


def _check_approvals_recorded(document: Dict[str, Any], out: _Collector) -> None:
    """`M-BLK-14`: `permitted = true` needs an instruction pointer that states a non-unverified basis."""
    sources = document.get("_sources")
    if not isinstance(sources, dict):
        # An absent `_sources` is not an exemption: it is a document with no recorded basis at all, so every
        # `permitted: true` in it is unapproved and must be refused (M-BLK-14). This branch used to `return`,
        # and `test_an_approved_route_with_no_recorded_basis_is_refused` measured the consequence as
        # "ACCEPTED digest=8dedfd2a…" in `evidence/rf-7-002-red-20261123T200956.txt`: an entire class of
        # unapproved routes entering R*_j unremarked.
        sources = {}

    def refused(pointer: str, location: str, what: str) -> None:
        """`_sources` is keyed by JSON Pointer into the document (array indices, not ids)."""
        source = sources.get(pointer)
        ok = (
            isinstance(source, dict)
            and source.get("kind") == "instruction"
            and isinstance(source.get("verification"), str)
            and source["verification"].strip() != ""
            and source["verification"].strip().lower() != "unverified"
        )
        if not ok:
            out.add(
                RELAXES_CONSTRAINT,
                location,
                "%s is true with no recorded approval basis at %r: the route would enter R*_j "
                "unapproved, enlarging the schedule (INPUT_SCHEMA M-BLK-14)" % (what, pointer),
            )

    for i, task in enumerate(document.get("tasks") or []):
        if not isinstance(task, dict):
            continue
        outsourcing = task.get("outsourcing")
        if not isinstance(outsourcing, dict):
            continue
        base = _join("/tasks", i)
        if outsourcing.get("permitted") is True:
            refused(
                "/tasks/%d/outsourcing/permitted" % (i,),
                _join(_join(base, "outsourcing"), "permitted"),
                "tasks[].outsourcing.permitted",
            )
        for j, route in enumerate(outsourcing.get("routes") or []):
            if not isinstance(route, dict) or route.get("permitted") is not True:
                continue
            refused(
                "/tasks/%d/outsourcing/routes/%d/permitted" % (i, j),
                _join(_join(_join(_join(base, "outsourcing"), "routes"), j), "permitted"),
                "routes[].permitted",
            )


def _value_range_pass(document: Dict[str, Any], out: _Collector) -> None:
    """The schema's bounds, split by **direction** (`D-045`), which is the ruling's distinction.

    Two emitters, one walk over the same values:

    * `bad(...)` — a **malformed value**: it has no direction. `regular_hours_per_day = 0` *tightens* capacity,
      `overtime_cap_hours = -1` is not a cap, `approved_amount_hkd = -1` is not an amount. Refused as
      `SPEC_VALUE_OUT_OF_RANGE`, and the message quotes the block id the schema row itself cites.
    * `ease(...)` — a **relaxation**: the document moves the feasible set in the easier direction. A task that
      takes no time, an employee whose capacity is larger than a person's, a package that costs nothing, an
      overtime hour with a negative price. Refused as `SPEC_RELAXES_CONSTRAINT`.

    They share a traversal because they are the same walk over the same leaves; they do not share a code,
    because a reader has to be able to tell "this number is wrong" from "this number buys an easier schedule".
    """
    def bad(location: str, block: str, message: str) -> None:
        out.add(VALUE_OUT_OF_RANGE, location, "%s (%s)" % (message, block))

    def ease(location: str, block: str, message: str) -> None:
        out.add(RELAXES_CONSTRAINT, location, "%s (%s)" % (message, block))

    currency = document.get("currency")
    if isinstance(currency, str) and currency != "HKD":
        bad("/currency", "BLK-02", "currency is %r; the schema admits exactly \"HKD\"" % (currency,))
    hours_unit = document.get("hours_unit")
    if isinstance(hours_unit, str) and hours_unit != "decimal_hours":
        bad("/hours_unit", "BLK-02", "hours_unit is %r; the schema admits exactly \"decimal_hours\""
            % (hours_unit,))
    status = document.get("status")
    if isinstance(status, str) and status not in ("draft", "confirmed"):
        bad("/status", "BLK-01", "status is %r; the schema admits \"draft\" or \"confirmed\"" % (status,))

    calendar = document.get("calendar")
    if isinstance(calendar, dict):
        weekdays = calendar.get("working_weekdays")
        if isinstance(weekdays, list):
            if not weekdays:
                bad("/calendar/working_weekdays", "M-BLK-01", "working week is empty")
            for index, day in enumerate(weekdays):
                if _is_int(day) and not 1 <= day <= 7:
                    # No `BLK-xx` id names this bound: the `calendar` row at `:65` states "non-empty subset of
                    # 1..7" in its value cell and its block cell carries an unnamed `BLOCK`. `M-BLK-01` is a
                    # different condition ("`calendar` absent, or `working_weekdays` empty"), so citing it here
                    # would attach a rule id to a condition it does not state. The row is cited by line.
                    bad(_join(_join("/calendar", "working_weekdays"), index), "INPUT_SCHEMA :65",
                        "working weekday %r is outside 1..7 (ISO numbering)" % (day,))

    budget = document.get("budget")
    if isinstance(budget, dict):
        amount = budget.get("approved_amount_hkd")
        if _is_finite_number(amount) and amount < 0:
            bad("/budget/approved_amount_hkd", "BLK-13",
                "approved budget is %r; G bounds spend by a non-negative amount, and 0 is legal" % (amount,))

    tasks = document.get("tasks") if isinstance(document.get("tasks"), list) else []
    task_ids = {task.get("task_id") for task in tasks if isinstance(task, dict)}
    for index, task in enumerate(tasks):
        if not isinstance(task, dict):
            continue
        base = _join("/tasks", index)
        duration = task.get("duration_hours")
        if _is_finite_number(duration) and duration <= 0:
            ease(_join(base, "duration_hours"), "BLK-07",
                 "duration_hours is %r; a package that takes no time deletes its own workload, which is the "
                 "easier direction for A" % (duration,))
        # D-188 / RF-6A-001: `internal_cost_per_hour_hkd` is optional; absent = off at exactly 0 (declared,
        # not inferred). Present must be 0 <= v at 2 dp. A negative rate would make internal processing
        # profitable and pull work in-house for the wrong reason.
        internal_rate = task.get("internal_cost_per_hour_hkd")
        if _is_finite_number(internal_rate):
            if internal_rate < 0:
                ease(_join(base, "internal_cost_per_hour_hkd"), "M-BLK-17",
                     "internal_cost_per_hour_hkd is %r; a negative rate pays for internal work, the easier "
                     "direction for the objective" % (internal_rate,))
            elif not _is_two_dp(internal_rate):
                bad(_join(base, "internal_cost_per_hour_hkd"), "M-BLK-17",
                    "internal_cost_per_hour_hkd %r is not stated to 2 decimal places; every money leaf is "
                    "2 dp so rate x hours is re-addable by hand" % (internal_rate,))
        buffer_days = task.get("deadline_buffer_days")
        if _is_int(buffer_days) and not 0 <= buffer_days <= 365:
            bad(_join(base, "deadline_buffer_days"), "M-BLK-10",
                "deadline_buffer_days %r is outside 0..365" % (buffer_days,))
        outsourcing = task.get("outsourcing")
        if isinstance(outsourcing, dict):
            routes = outsourcing.get("routes") if isinstance(outsourcing.get("routes"), list) else []
            for route_index, route in enumerate(routes):
                if not isinstance(route, dict):
                    continue
                rbase = _join(_join(_join(base, "outsourcing"), "routes"), route_index)
                price = route.get("package_price_hkd")
                if _is_finite_number(price) and price <= 0:
                    ease(_join(rbase, "package_price_hkd"), "BLK-11",
                         "package_price_hkd is %r; a free (or negative) package puts a term in Z that pays "
                         "the schedule for outsourcing" % (price,))
                # D-188 / RF-6A-001: `surcharge_hkd` is optional and enters Z only when this route is the
                # selected one. Absent is off at exactly 0 — declared behaviour, not an inference from
                # silence. Present must be a 0 <= v, 2 dp number: a negative surcharge would pay the
                # schedule for selecting the route (the easing direction), and an inexact figure could not
                # be re-added by hand from the document.
                surcharge = route.get("surcharge_hkd")
                if _is_finite_number(surcharge):
                    if surcharge < 0:
                        ease(_join(rbase, "surcharge_hkd"), "BLK-11, M-BLK-17",
                             "surcharge_hkd is %r; a negative surcharge pays the schedule for selecting this "
                             "route, the easier direction for the objective" % (surcharge,))
                    elif not _is_two_dp(surcharge):
                        bad(_join(rbase, "surcharge_hkd"), "M-BLK-17",
                            "surcharge_hkd %r is not stated to 2 decimal places; every money leaf is 2 dp "
                            "so the figure can be re-added by hand" % (surcharge,))
                intake, promised = route.get("intake_date"), route.get("promised_completion_date")
                if _is_date(intake) and _is_date(promised):
                    if date.fromisoformat(promised) < date.fromisoformat(intake):
                        bad(_join(rbase, "promised_completion_date"), "BLK-11",
                            "promised_completion_date %s precedes intake_date %s" % (promised, intake))

            # D-188 / RF-6A-001: `price_override_hkd` REPLACES `routes[].package_price_hkd` for whichever
            # route of this task is selected; it is never added on top of a route price. Optional; absent =
            # the route price is used, exactly as before. Must be strictly positive (a zero override makes
            # outsourcing free, the easing direction) and 2 dp.
            override = outsourcing.get("price_override_hkd")
            if _is_finite_number(override):
                if override <= 0:
                    ease(_join(_join(base, "outsourcing"), "price_override_hkd"), "BLK-11, M-BLK-17",
                         "price_override_hkd is %r; a free (or negative) outsourcing price pays the schedule "
                         "for outsourcing, the easier direction for the objective" % (override,))
                elif not _is_two_dp(override):
                    bad(_join(_join(base, "outsourcing"), "price_override_hkd"), "M-BLK-17",
                        "price_override_hkd %r is not stated to 2 decimal places; every money leaf is 2 dp "
                        "so the figure can be re-added by hand" % (override,))

    employees = document.get("employees") if isinstance(document.get("employees"), list) else []
    for index, employee in enumerate(employees):
        if not isinstance(employee, dict):
            continue
        base = _join("/employees", index)
        regular = employee.get("regular_hours_per_day")
        if _is_finite_number(regular) and regular == 0:
            bad(_join(base, "regular_hours_per_day"), "BLK-04",
                "regular_hours_per_day is 0; a zero-capacity employee is not representable and this value "
                "does not ease anything, it merely fails the schema")
        elif _is_finite_number(regular) and regular > 24:
            ease(_join(base, "regular_hours_per_day"), "BLK-04",
                 "regular_hours_per_day is %r; more capacity than a person has is the easier direction for D"
                 % (regular,))
        cap = employee.get("overtime_cap_hours")
        if _is_finite_number(cap):
            if cap < 0:
                bad(_join(base, "overtime_cap_hours"), "BLK-05",
                    "overtime_cap_hours is %r; a negative cap is not a cap" % (cap,))
            elif _is_finite_number(regular) and regular + cap > 24:
                ease(_join(base, "overtime_cap_hours"), "BLK-05",
                     "regular_hours_per_day + overtime_cap_hours = %r exceeds a human day, which is the easier "
                     "direction for D" % (regular + cap,))
            rate = employee.get("overtime_rate_hkd_per_hour")
            if _is_finite_number(rate) and rate <= 0:
                # One defect, one refusal: `:80` states the bound (`v > 0` when required, `BLK-06`) and `:188`
                # states the consequence of the zero case (`M-BLK-02`). Both ids are named here because the
                # document uses both rows for this value; the refusal itself is a single relaxation of the
                # objective, so it is emitted once.
                easings = "BLK-06"
                if rate == 0 and cap > 0:
                    easings = ("BLK-06, M-BLK-02: overtime would float at its cap and the objective would "
                               "stop being tight, MODEL_NOTE §6.4")
                ease(_join(base, "overtime_rate_hkd_per_hour"), easings,
                     "overtime_rate_hkd_per_hour is %r; a zero or negative price for an overtime hour makes "
                     "overtime free or profitable, the easier direction for the objective" % (rate,))
            elif cap == 0 and "overtime_rate_hkd_per_hour" in employee:
                bad(_join(base, "overtime_rate_hkd_per_hour"), "BLK-06",
                    "a rate is stated while overtime_cap_hours is 0; the schema forbids the rate in that case")
        salary = employee.get("salary_hkd_per_period")
        if _is_finite_number(salary) and salary < 0:
            bad(_join(base, "salary_hkd_per_period"), "BLK-16",
                "salary_hkd_per_period is %r; a negative committed salary would report as a credit"
                % (salary,))
        eligible = employee.get("eligible_task_ids")
        if isinstance(eligible, list):
            for eligible_index, task_id in enumerate(eligible):
                if isinstance(task_id, str) and task_id not in task_ids:
                    bad(_join(_join(base, "eligible_task_ids"), eligible_index), "BLK-12",
                        "eligible task id %r names no task in tasks[]" % (task_id,))


# --------------------------------------------------------------------------------------------------
# The entry point.
# --------------------------------------------------------------------------------------------------


def validate(document: Any) -> Result:
    """Decide one candidate specification. Pure: same input ⇒ same verdict and same digest, always."""
    out = _Collector()

    if not isinstance(document, dict):
        out.add(NOT_OBJECT, "/", "a candidate specification must be a JSON object, got %s"
                % (type(document).__name__,))
        return Result(False, tuple(out.items), None)

    _check_object(document, "", _TOP, out)

    for name, registry in (
        ("planning_window", _WINDOW),
        ("calendar", _CALENDAR),
        ("budget", _BUDGET),
    ):
        if isinstance(document.get(name), dict):
            _check_object(document[name], _join("", name), registry, out)

    for i, employee in _items(document, "employees"):
        _check_object(employee, _join("/employees", i), _EMPLOYEE, out)

    for i, task in _items(document, "tasks"):
        base = _join("/tasks", i)
        if not _check_object(task, base, _TASK, out):
            continue
        for j, packaged in _items(task, "documents"):
            _check_object(packaged, _join(_join(base, "documents"), j), _DOCUMENT, out)
        if isinstance(task.get("outsourcing"), dict):
            outsourcing = task["outsourcing"]
            obase = _join(base, "outsourcing")
            _check_object(outsourcing, obase, _OUTSOURCING, out)
            for j, route in _items(outsourcing, "routes"):
                _check_object(route, _join(_join(obase, "routes"), j), _ROUTE, out)

    if isinstance(document.get("_sources"), dict):
        for pointer, source in document["_sources"].items():
            _check_object(source, _join("/_sources", pointer), _SOURCE, out)

    _value_range_pass(document, out)
    _relaxation_pass(document, out)

    if out.items:
        return Result(False, tuple(out.items), None)
    return Result(True, (), digest_of(document))


__all__ = [
    "CODES", "Result", "Violation", "validate", "canonical_json", "digest_of",
    "NOT_OBJECT", "MISSING_FIELD", "WRONG_TYPE", "NON_NUMERIC", "NON_FINITE", "UNKNOWN_FIELD",
    "RELAXES_CONSTRAINT",
    "VALUE_OUT_OF_RANGE",
]

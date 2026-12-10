"""The rules.  One finding, one rule id.

Rule families
-------------
`BLK-01..16`  Agent 2's specification-level blocking conditions, carried into the adapter.
`M-BLK-01..15` the adapter-local conditions of `docs/INPUT_SCHEMA.md` §7.

Stage numbering follows `docs/INPUT_SCHEMA.md` §8:

  1 structural (types, literals, patterns, ranges, uniqueness)
  2 semantic (readiness <= deadline, eligibility, one-day fit, sources, approval basis)
  3 adapter-local (`M-BLK-*`)
  4 derivation -- only reached when 1-3 produced nothing blocking

Within stages 1-3 **every** finding is collected rather than aborting on the first one: a
validator that reports one error per run makes an independent suite O(n) runs for n rules.
Stage 4 is skipped entirely when any stage 1-3 finding is blocking, so nothing is ever
derived from an unusable document.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import math
import re
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from . import provenance as prov
from .dates import FirmCalendar, parse_iso_date, parse_timestamp
from .result import (
    BLOCK,
    INFEASIBLE,
    INADMISSIBLE,
    REJECTED_INPUT,
    INFEASIBLE_PROVEN,
    ValidationResult,
    Violation,
)

S1, S2, S3, S4 = 1, 2, 3, 4

SPEC_VERSION_RE = re.compile(r"^spec-\d{4}$")
SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
#: `content_hash` must be a hex SHA-256 digest (INPUT_SCHEMA §2).
CONTENT_HASH_RE = re.compile(r"^[0-9a-fA-F]{64}$")

#: The schema revision this validator enforces.  A different major or minor must fail
#: loudly -- the adapter never adapts on the fly (INPUT_SCHEMA §2).
SUPPORTED_SCHEMA_MAJOR = 0
#: RF-4A-030 bumped the schema to **0.2.0**: two new keys, both optional —
#: `calendar.week_partition` and `employees[].overtime_cap_hours_per_week`. Minor **1 stays supported on
#: purpose**: every frozen benchmark input and every frozen evidence record in this repository is 0.1.0, and
#: rejecting them in order to "bump the version" would destroy reproducibility to record a change that is
#: backwards compatible by construction (absent optional key ⇒ the old behaviour, exactly). The set is closed:
#: a minor that is not listed is still refused rather than adapted to on the fly.
SUPPORTED_SCHEMA_MINORS = (1, 2)
SUPPORTED_SCHEMA_MINOR = SUPPORTED_SCHEMA_MINORS[-1]

#: F-5 (RF-4A-029): a confirmation identity is judged **structurally**, never by scanning for words. The value
#: carries a type tag -- `human:<name>` for a person, `test-only:<label>` for a synthetic confirmation -- and a
#: value carrying no usable tag is refused on that fact alone. The keyword scan this replaces was not a gate: it
#: refused `human:Agent 2` and `"NOT HUMAN-CONFIRMED: signed off by Dana"` alike, while a value that named no
#: person at all but happened to contain no keyword of the list passed unchanged. Structural judgement can bind a
#: **claim**; it can never prove the claimer is a person -- any agent can write `human:Bob`.
CONFIRMATION_HUMAN_TAG = "human:"
CONFIRMATION_TEST_ONLY_TAG = "test-only:"

#: A closed set, applied to the name **after** the tag has been stripped: a record writing `human:Agent 2` is
#: refused for mislabelling an agent identity as a person. This is a named identity rule, not a substring scan --
#: the whole name is compared, so `human:Dana Agent-Free` is untouched while `human:Agent 2` is not.
CONFIRMATION_AGENT_IDENTITIES = frozenset((
    "agent", "agent 0", "agent 1", "agent 2", "agent 3",
    "agent-0", "agent-1", "agent-2", "agent-3",
    "assistant", "system", "model", "llm", "bot", "none", "n/a",
))


def confirmation_identity(value: Any) -> Tuple[Optional[str], Optional[str]]:
    """`(kind, name)` read off a tagged identity; `(None, None)` when the value carries no usable tag.

    `kind` is `"human"` or `"test-only"`. A tag with an empty name behind it is also `(None, None)`: a tag with
    nothing after it is not an identity, so it is refused on the same footing as an untagged value rather than
    being reported as a valid name that happens to be blank.
    """
    if not isinstance(value, str):
        return (None, None)
    text = value.strip()
    for tag, kind in ((CONFIRMATION_HUMAN_TAG, "human"), (CONFIRMATION_TEST_ONLY_TAG, "test-only")):
        if text[: len(tag)].lower() == tag:
            name = text[len(tag):].strip()
            return (kind, name) if name else (None, None)
    return (None, None)


def _num(value: Any) -> Optional[float]:
    """A **finite** JSON number, excluding bools (True is not 1.0 here).

    F-1: `NaN`, `Infinity` and `-Infinity` are not JSON numbers. RFC 8259 has no production for them, and a
    permissive parser (Python's `json.loads` among them) will hand them to us as floats. They used to pass this
    gate, because `isinstance((int, float))` is true of them — and an infinite budget or duration then flowed
    into comparisons that all resolve one way, so the document sailed through with a verdict of `ACCEPTED`.

    Refusing them here, in the one helper every numeric leaf goes through, is what makes the treatment uniform:
    each leaf is then refused by its own family rule (`BLK-13` budget, `BLK-04`/`BLK-05` capacity, `BLK-06` rate,
    `BLK-07` duration, `BLK-11` package price) at its own location, with that rule's own reason.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value):
        return None
    return float(value)


def _two_dp(value: float) -> bool:
    """True when the **written** number has at most two decimal places.

    Money leaves are 2 dp (§4/§5). `Decimal(str(value))` reads the digits the author wrote (`str(700.0)`
    is `"700.0"`), so `700.005` is refused while `700.0` and `700` pass. Comparing `round(v, 2) == v`
    instead would accept `0.1 + 0.2 == 0.30000000000000004` by luck of binary representation.
    """
    exponent = Decimal(str(value)).as_tuple().exponent
    return isinstance(exponent, int) and exponent >= -2


def _dicts(value: Any) -> List[Dict[str, Any]]:
    """The object elements of a list-valued field, or nothing (a wrong-typed field is reported elsewhere)."""
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


#: The closed field sets the schema defines, one per object level, each transcribed from its table in
#: `docs/INPUT_SCHEMA.md`: §2 top level `:57`–`:69`, §3 employee `:77`–`:84`, §4 task `:92`–`:101`,
#: §5 outsourcing `:128`–`:129` and route `:130`–`:135`, with the three inline shapes at `:64`, `:65`, `:66`
#: and the `documents[]` element shape at `:99`.
#:
#: F-2: a name that is not in its set is refused. Before this, an unknown key was simply inert: the document
#: still validated `ACCEPTED`, so a typo (`regular_hours_per_days`) or a key from a different shape of the spec
#: dropped a fact and left a green verdict behind. `_sources` is free-form by design — its keys are JSON
#: Pointers — so its *contents* are deliberately not a field set; only the top-level name is.
_TOP_KEYS = frozenset((
    "spec_version", "schema_version", "status", "content_hash", "confirmed_at", "confirmed_by",
    "currency", "hours_unit", "planning_window", "calendar", "budget", "employees", "tasks", "_sources",
))
_WINDOW_KEYS = frozenset(("start_date", "end_date"))
#: RF-4A-030: the week boundary is an INPUT. `week_partition` is an explicit date -> week_id map so that no
#: code path may infer ISO weeks, a Monday start or a 7-day slide; see the RF-4A-030 week-contract note.
#: Absent means "no partition declared", which is
#: only legal while no per-person weekly overtime cap is declared.
_CALENDAR_KEYS = frozenset(("working_weekdays", "non_working_dates", "week_partition"))
_WEEK_ENTRY_KEYS = frozenset(("date", "week_id"))
_BUDGET_KEYS = frozenset(("approved_amount_hkd",))
_EMPLOYEE_KEYS = frozenset((
    "employee_id", "regular_hours_per_day", "overtime_cap_hours", "overtime_rate_hkd_per_hour",
    "eligible_task_ids", "authorised", "unavailable_dates", "salary_hkd_per_period",
    "overtime_cap_hours_per_week",
))
_TASK_KEYS = frozenset((
    "task_id", "client_id", "duration_hours", "statutory_deadline_date", "deadline_buffer_days",
    "deadline_date", "ready_date", "documents", "outsourcing", "statutory_filing_fee_hkd",
    # D-188 / RF-6A-001: optional; absent means the internal-processing term is off at exactly 0.
    "internal_cost_per_hour_hkd",
))
_DOCUMENT_KEYS = frozenset(("doc_id", "ready_date"))
_OUTSOURCING_KEYS = frozenset((
    "permitted", "routes",
    # D-188 / RF-6A-001: optional; replaces routes[].package_price_hkd for the selected route.
    "price_override_hkd",
))
_ROUTE_KEYS = frozenset((
    "route_id", "provider_id", "package_price_hkd", "intake_date", "promised_completion_date", "permitted",
    # D-188 / RF-6A-001: optional; charged only when this route is the selected one.
    "surcharge_hkd",
))


def _is_bool(value: Any) -> bool:
    return isinstance(value, bool)


def _nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and value.strip() != ""


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_content_hash(doc: Dict[str, Any], drop_confirmation: bool = False) -> str:
    body = {k: v for k, v in doc.items() if k != "content_hash"}
    if drop_confirmation:
        body = {k: v for k, v in body.items() if k not in ("confirmed_at", "confirmed_by")}
    return hashlib.sha256(canonical_json(body).encode("utf-8")).hexdigest()


class TaskDeadline:
    """One task's internal deadline and how it was obtained (D-018 `deadline_basis`)."""

    __slots__ = ("day", "basis", "statutory", "buffer", "snapped_from", "snapped_to",
                 "snap_days", "checked_restatement")

    def __init__(self) -> None:
        self.day: Optional[_dt.date] = None
        self.basis: str = ""
        self.statutory: Optional[_dt.date] = None
        self.buffer: Optional[int] = None
        self.snapped_from: Optional[_dt.date] = None
        self.snapped_to: Optional[_dt.date] = None
        self.snap_days: int = 0
        self.checked_restatement: bool = False

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"deadline_basis": self.basis}
        if self.day is not None:
            out["deadline_date"] = self.day.isoformat()
        if self.statutory is not None:
            out["statutory_deadline_date"] = self.statutory.isoformat()
        if self.buffer is not None:
            out["deadline_buffer_days"] = self.buffer
        if self.snapped_from is not None:
            out["deadline_snapped"] = True
            out["snapped_from"] = self.snapped_from.isoformat()
            out["snapped_to"] = self.snapped_to.isoformat() if self.snapped_to else None
            out["snap_days"] = self.snap_days
        return out


class Context:
    """Everything stage 4 needs, built while stages 1-3 walk the document."""

    def __init__(self, doc: Dict[str, Any]) -> None:
        self.doc = doc
        self.sources: Any = doc.get("_sources")
        self.window_start: Optional[_dt.date] = None
        self.window_end: Optional[_dt.date] = None
        self.calendar: Optional[FirmCalendar] = None
        self.working_weekdays: List[int] = []
        self.non_working: List[_dt.date] = []
        self.budget: Optional[float] = None
        self.employees: List[Dict[str, Any]] = []
        self.tasks: List[Dict[str, Any]] = []
        #: RF-4A-030. `week_of_day` is only ever filled from the document's own `week_partition`; a day
        #: that is not in it has NO week, and nothing derives one. `week_problem` is the named reason the
        #: partition is unusable (None when it is usable, or when none was declared).
        self.week_of_day: Dict[_dt.date, str] = {}
        self.week_ids: List[str] = []
        self.week_problem: Optional[str] = None
        self.emp_index: Dict[str, int] = {}
        self.task_index: Dict[str, int] = {}
        self.deadlines: Dict[int, TaskDeadline] = {}
        self.route_sets: Dict[int, List[str]] = {}
        self.excluded: Dict[int, List[Dict[str, Any]]] = {}


class Validator:
    def __init__(self, doc: Any, previous_spec_version: Optional[str] = None) -> None:
        self.doc = doc
        self.previous_spec_version = previous_spec_version
        self.result = ValidationResult()
        self.ctx = Context(doc if isinstance(doc, dict) else {})
        self.blocking = False

    # -- emission ----------------------------------------------------------
    def add(
        self,
        rule_id: str,
        stage: int,
        path: str,
        reason: str,
        severity: str = BLOCK,
        also: Tuple[str, ...] = (),
        detail: Optional[Dict[str, Any]] = None,
    ) -> None:
        if severity == INADMISSIBLE:
            # VD-09 / D-024.2: a non-blocking finding belongs in `warnings`, never in
            # `violations`.  A verdict field and a findings list must not disagree about
            # whether the input passed, and `verdict: ACCEPTED` beside `violations: 1` is
            # exactly that disagreement.  The rule id travels with the warning so the
            # exclusion is still attributable (CD-01).
            item: Dict[str, Any] = {
                "rule_id": rule_id,
                "stage": stage,
                "path": path,
                "reason": reason,
                "severity": INADMISSIBLE,
            }
            if also:
                item["also"] = list(also)
            for key, value in (detail or {}).items():
                item.setdefault(key, value)
            self.result.warnings.append(item)
            return
        if severity in (BLOCK, INFEASIBLE):
            self.blocking = True
        self.result.violations.append(
            Violation(
                rule_id=rule_id,
                stage=stage,
                path=path,
                reason=reason,
                severity=severity,
                also=also,
                detail=detail or {},
            )
        )

    def warn(self, path: str, reason: str, **extra: Any) -> None:
        item = {"path": path, "reason": reason}
        item.update(extra)
        self.result.warnings.append(item)

    # == stage 1 ===========================================================
    def stage1(self) -> None:
        doc = self.doc
        if not isinstance(doc, dict):
            self.add("BLK-01", S1, "", "document is not a JSON object")
            return
        self._top_level()
        self._unknown_fields()
        self._window_and_calendar()
        self._week_partition()
        self._employees()
        self._tasks()
        self._uniqueness()

    def _top_level(self) -> None:
        doc = self.doc
        spec_version = doc.get("spec_version")
        if not _nonempty_str(spec_version):
            self.add("BLK-01", S1, "/spec_version", "missing spec_version")
        elif not SPEC_VERSION_RE.match(spec_version):
            self.add(
                "BLK-01", S1, "/spec_version",
                "spec_version %r does not match ^spec-\\d{4}$" % (spec_version,),
            )
        elif self.previous_spec_version and spec_version < self.previous_spec_version:
            self.add(
                "BLK-01", S1, "/spec_version",
                "spec_version %s is older than the last consumed version %s; a stale "
                "version must be flagged, never silently accepted"
                % (spec_version, self.previous_spec_version),
            )

        schema_version = doc.get("schema_version")
        if not _nonempty_str(schema_version):
            self.add("BLK-01", S1, "/schema_version", "missing schema_version")
        else:
            m = SEMVER_RE.match(schema_version)
            if not m:
                self.add("BLK-01", S1, "/schema_version",
                         "schema_version %r is not semver MAJOR.MINOR.PATCH" % (schema_version,))
            else:
                major, minor = int(m.group(1)), int(m.group(2))
                if major != SUPPORTED_SCHEMA_MAJOR:
                    self.add("BLK-01", S1, "/schema_version",
                             "schema major %d is not the supported major %d"
                             % (major, SUPPORTED_SCHEMA_MAJOR))
                elif minor not in SUPPORTED_SCHEMA_MINORS:
                    self.add("BLK-01", S1, "/schema_version",
                             "schema minor %d is not one of the supported minors %s; an unknown "
                             "minor is never adapted to on the fly"
                             % (minor, list(SUPPORTED_SCHEMA_MINORS)))

        status = doc.get("status")
        if status not in ("draft", "confirmed"):
            self.add("BLK-01", S1, "/status",
                     "status %r is not one of draft | confirmed" % (status,))
        elif status == "draft":
            self.add("M-BLK-09", S3, "/status",
                     "status is draft: unconfirmed input is not processed",
                     also=("BLK-01",))
        else:
            # BLK-01, three distinct faults, three distinct reasons (D-024's "a rejection must
            # name the actual fault").  An absent key and a present-but-empty value collapapsed
            # into one branch before: an input whose `content_hash` was visibly present was
            # reported as "missing", sending the reader after a key that had never been deleted.
            stated = doc.get("content_hash")
            if "content_hash" not in doc:
                self.add("BLK-01", S1, "/content_hash",
                         "missing content_hash; a confirmed specification must be hashable")
            elif not isinstance(stated, str) or stated.strip() == "":
                self.add("BLK-01", S1, "/content_hash",
                         "content_hash is present but empty (value %r): the key exists and "
                         "carries no digest, so the confirmation is unstamped; a confirmed "
                         "specification must carry its 64-hex SHA-256 digest"
                         % (stated,))
            elif not CONTENT_HASH_RE.match(stated):
                self.add("BLK-01", S1, "/content_hash",
                         "content_hash is present but is not 64 hexadecimal characters "
                         "(length %d, value %r), so it cannot be a SHA-256 digest of the "
                         "canonical document; this branch previously reported nothing at all "
                         "because stage 2 assumed stage 1 had caught it"
                         % (len(stated), stated))
            if not parse_timestamp(doc.get("confirmed_at")):
                self.add("BLK-01", S1, "/confirmed_at",
                         "missing or unparseable confirmed_at")
            # RF-4A-029: the identity is structural (type tag + whole-name set), never a keyword scan. The
            # digest binding is deliberately NOT re-implemented here: `content_hash` is recomputed in stage 4
            # with the confirmation fields **dropped** (`compute_content_hash(doc,
            # drop_confirmation=True)`), and that direction is mandatory. A digest taken *with*
            # `confirmed_at`/`confirmed_by` inside it would move whenever the confirmation moved, so the
            # confirmation would forever bind a document that no longer exists -- a self-referential
            # deadlock. What this branch proves is that the specification was *declared* confirmed under a
            # human identity and that the digest has not moved since; it cannot prove the claimer is a person,
            # because any agent can write `human:Bob`.
            confirmed_by = doc.get("confirmed_by")
            kind, name = confirmation_identity(confirmed_by)
            if not _nonempty_str(confirmed_by):
                self.add("BLK-01", S1, "/confirmed_by",
                         "missing confirmed_by; a confirmation must carry a type tag and a name, "
                         "'human:<name>' or 'test-only:<label>'")
            elif kind is None:
                self.add("BLK-01", S1, "/confirmed_by",
                         "confirmed_by %r carries no usable type tag; the structural forms are "
                         "'human:<name>' (a person's decision) and 'test-only:<label>' (a synthetic "
                         "confirmation that is never a human approval). An untagged value is refused on that "
                         "fact alone: a value that describes itself in prose -- including one that says it is "
                         "NOT human-confirmed -- names no identity a reader can check, and a tag with an "
                         "empty name behind it is refused the same way"
                         % (confirmed_by,))
            elif kind == "human" and name.lower() in CONFIRMATION_AGENT_IDENTITIES:
                # KNOWN RESIDUAL (F-13, RF-4A-040) -- DELIBERATELY NOT CLOSED HERE. This branch still decides the
                # document-layer identity by subtracting a closed deny list, so `human:<any unlisted name>` passes
                # this layer. It is left as it is on purpose: closing it means a confirmer roster parameter threaded
                # through `validate()`, plus re-stamping every frozen fixture that carries `confirmed_by`
                # (`data/cases/**`, `evidence/**`). The authoritative control is the record-level gate
                # upstream, which is now positive: an unregistered identity, or one whose
                # token does not verify, cannot confirm anything -- so this layer's acceptance is not sufficient for
                # a specification to be solved. What this layer must NOT be read as: "the identity was checked".
                # Recorded as an open residual in the RF-4A-040 review.
                self.add("BLK-01", S1, "/confirmed_by",
                         "confirmed_by %r tags the agent identity %r as a person; an agent identity is never "
                         "a human decision" % (confirmed_by, name))
            elif kind == "test-only":
                self.warn("/confirmed_by",
                          "confirmation %r is tagged test-only: it is a synthetic confirmation, not a human "
                          "approval of this specification, and no run may present it as one" % (confirmed_by,))

        if doc.get("currency") != "HKD":
            self.add("BLK-02", S1, "/currency",
                     "currency is %r; only \"HKD\" is supported" % (doc.get("currency"),))
        if doc.get("hours_unit") != "decimal_hours":
            self.add("BLK-02", S1, "/hours_unit",
                     "hours_unit is %r; only \"decimal_hours\" is supported"
                     % (doc.get("hours_unit"),))

        sources = doc.get("_sources")
        if sources is None:
            self.add("BLK-14", S1, "/_sources",
                     "missing _sources: no leaf carrying a regulatory or instruction value "
                     "can be checked")
        elif not isinstance(sources, dict):
            self.add("BLK-14", S1, "/_sources", "_sources is not an object of pointers")

    def _unknown_fields(self) -> None:
        """Stage 1 (F-2): every object level of the document is closed.

        One finding per unknown name, located at the name rather than at the object, because the repair is to
        rename or delete that name. Rule id `BLK-01`: the schema has no id for this condition -- its rule table
        defines what must be present, not what must be absent -- and `BLK-01` is the id it uses for "this is not
        an instance of the specification" (`:58` `schema_version`, `:59` `status`). Minting a new id would be a
        change to the rule vocabulary, which needs a ruling rather than a decision taken here.
        """
        doc = self.doc
        self._closed(doc, _TOP_KEYS, "", "the top level")
        self._closed(doc.get("planning_window"), _WINDOW_KEYS, "/planning_window", "planning_window")
        self._closed(doc.get("calendar"), _CALENDAR_KEYS, "/calendar", "calendar")
        calendar = doc.get("calendar")
        if isinstance(calendar, dict):
            for k, entry in enumerate(_dicts(calendar.get("week_partition"))):
                self._closed(entry, _WEEK_ENTRY_KEYS, "/calendar/week_partition/%d" % k,
                             "a week_partition[] element")
        self._closed(doc.get("budget"), _BUDGET_KEYS, "/budget", "budget")
        for i, emp in enumerate(_dicts(doc.get("employees"))):
            self._closed(emp, _EMPLOYEE_KEYS, "/employees/%d" % i, "an employee")
        for i, task in enumerate(_dicts(doc.get("tasks"))):
            base = "/tasks/%d" % i
            self._closed(task, _TASK_KEYS, base, "a task")
            outsourcing = task.get("outsourcing")
            self._closed(outsourcing, _OUTSOURCING_KEYS, base + "/outsourcing", "outsourcing")
            routes = outsourcing.get("routes") if isinstance(outsourcing, dict) else None
            for j, route in enumerate(_dicts(routes)):
                self._closed(route, _ROUTE_KEYS, base + "/outsourcing/routes/%d" % j, "a route")
            for k, document in enumerate(_dicts(task.get("documents"))):
                self._closed(document, _DOCUMENT_KEYS, base + "/documents/%d" % k,
                             "a documents[] element")

    def _closed(self, obj: Any, allowed: frozenset, base: str, label: str) -> None:
        if not isinstance(obj, dict):
            return
        for name in sorted(obj, key=str):
            if name in allowed:
                continue
            self.add("BLK-01", S1, base + "/" + str(name),
                     "unknown field %r on %s; the schema defines exactly %s, and a name outside that "
                     "set is either a typo that silently drops a fact or a key from a different shape "
                     "of the spec" % (name, label, ", ".join(sorted(allowed))))

    def _window_and_calendar(self) -> None:
        doc = self.doc
        window = doc.get("planning_window")
        if not isinstance(window, dict):
            self.add("BLK-08", S1, "/planning_window", "missing planning_window")
        else:
            start = parse_iso_date(window.get("start_date"))
            end = parse_iso_date(window.get("end_date"))
            if start is None:
                self.add("BLK-08", S1, "/planning_window/start_date",
                         "missing or non-ISO-8601 start_date")
            if end is None:
                self.add("BLK-08", S1, "/planning_window/end_date",
                         "missing or non-ISO-8601 end_date")
            if start and end:
                if start > end:
                    self.add("BLK-08", S1, "/planning_window",
                             "start_date %s is after end_date %s"
                             % (start.isoformat(), end.isoformat()))
                else:
                    self.ctx.window_start, self.ctx.window_end = start, end

        calendar = doc.get("calendar")
        if not isinstance(calendar, dict):
            self.add("M-BLK-01", S3, "/calendar",
                     "calendar absent: day indices are undefined, so every deadline and "
                     "readiness test would be arbitrary")
        else:
            ww = calendar.get("working_weekdays")
            if not isinstance(ww, list) or not ww:
                self.add("M-BLK-01", S3, "/calendar/working_weekdays",
                         "working_weekdays is empty or not an array")
            else:
                bad = [w for w in ww if not isinstance(w, int) or isinstance(w, bool)
                       or w < 1 or w > 7]
                if bad:
                    self.add("M-BLK-01", S3, "/calendar/working_weekdays",
                             "working_weekdays contains values outside ISO 1..7: %r" % (bad,))
                else:
                    self.ctx.working_weekdays = sorted(set(ww))
            nwd = calendar.get("non_working_dates", [])
            if nwd is None:
                nwd = []
            if not isinstance(nwd, list):
                self.add("M-BLK-01", S3, "/calendar/non_working_dates",
                         "non_working_dates is not an array")
                nwd = []
            for i, entry in enumerate(nwd):
                day = parse_iso_date(entry)
                if day is None:
                    self.add("M-BLK-01", S3, "/calendar/non_working_dates/%d" % i,
                             "%r is not an ISO-8601 date" % (entry,))
                else:
                    self.ctx.non_working.append(day)

        if self.ctx.working_weekdays and self.ctx.window_start and self.ctx.window_end:
            cal = FirmCalendar(self.ctx.working_weekdays, self.ctx.non_working)
            self.ctx.calendar = cal
            days = cal.working_days(self.ctx.window_start, self.ctx.window_end)
            if not days:
                self.add("BLK-08", S1, "/planning_window",
                         "the window contains no working day, so there is no day index 1",
                         also=("M-BLK-01",))
            for entry in self.ctx.non_working:
                if entry < self.ctx.window_start or entry > self.ctx.window_end:
                    self.warn(
                        "/calendar/non_working_dates",
                        "date %s lies outside the planning window and changes no day index"
                        % entry.isoformat(),
                    )

        budget = doc.get("budget")
        if not isinstance(budget, dict) or budget.get("approved_amount_hkd") is None:
            self.add("BLK-13", S1, "/budget/approved_amount_hkd",
                     "missing approved budget: absent-as-unlimited would delete constraint G")
        else:
            amount = _num(budget.get("approved_amount_hkd"))
            if amount is None:
                self.add("BLK-13", S1, "/budget/approved_amount_hkd",
                         "approved_amount_hkd is not a number")
            elif amount < 0:
                self.add("BLK-13", S1, "/budget/approved_amount_hkd",
                         "approved_amount_hkd %r is negative" % (amount,))
            else:
                self.ctx.budget = amount

    def _week_partition(self) -> None:
        """RF-4A-030: read the declared week boundary; never infer one.

        Contract: the RF-4A-030 week-contract note §1-§2. Four structural tests
        (V1 coverage, V2 one id per date, V3 inside the window, V4 every id binds a working day) and one
        dependency test (V5, raised in `_employees`). The only thing computed here is *which day indices
        belong to a declared `week_id`* -- the grouping itself is copied from the document. No
        `isocalendar()`, no Monday start, no 7-day slide: a day the document does not group has no week.
        """
        calendar = self.doc.get("calendar")
        if not isinstance(calendar, dict):
            return
        wp = calendar.get("week_partition")
        if wp is None:
            return                        # nothing declared: legal only while no weekly cap is declared
        if not isinstance(wp, list):
            self.add("BLK-WK-01", S1, "/calendar/week_partition",
                     "week_partition is not an array of {date, week_id} objects")
            self.ctx.week_problem = "week_partition is not an array"
            return
        if not wp:
            self.add("BLK-WK-01", S1, "/calendar/week_partition",
                     "week_partition is empty: a declared partition that divides no day")
            self.ctx.week_problem = "week_partition is empty"
            return
        problem = False
        seen: Dict[_dt.date, str] = {}
        for i, entry in enumerate(wp):
            base = "/calendar/week_partition/%d" % i
            if not isinstance(entry, dict):
                self.add("BLK-WK-01", S1, base, "entry is not an object")
                problem = True
                continue
            day = parse_iso_date(entry.get("date"))
            wid = entry.get("week_id")
            if day is None:
                self.add("BLK-WK-01", S1, base + "/date", "missing or non-ISO-8601 date")
                problem = True
                continue
            if not _nonempty_str(wid):
                self.add("BLK-WK-01", S1, base + "/week_id",
                         "missing week_id: a date without a week cannot be grouped")
                problem = True
                continue
            if day in seen:
                self.add("BLK-WK-02", S1, base + "/date",
                         "date %s carries two week_ids (%r and %r); one working day belongs to "
                         "exactly one week" % (day.isoformat(), seen[day], wid))
                problem = True
                continue
            seen[day] = wid
        if self.ctx.window_start is not None and self.ctx.window_end is not None:
            working: List[_dt.date] = []
            if self.ctx.calendar is not None:
                working = self.ctx.calendar.working_days(self.ctx.window_start, self.ctx.window_end)
            working_set = set(working)
            for day in sorted(seen):
                if not (self.ctx.window_start <= day <= self.ctx.window_end):
                    self.add("BLK-WK-03", S1, "/calendar/week_partition",
                             "date %s lies outside the planning window %s..%s and groups no working "
                             "day" % (day.isoformat(), self.ctx.window_start.isoformat(),
                                      self.ctx.window_end.isoformat()))
                    problem = True
            missing = [d for d in working if d not in seen]
            if missing:
                self.add("BLK-WK-01", S1, "/calendar/week_partition",
                         "%d working day(s) in the window carry no week_id: %s"
                         % (len(missing), ", ".join(d.isoformat() for d in missing)))
                problem = True
            used: Dict[str, List[_dt.date]] = {}
            for day, wid in seen.items():
                if day in working_set:
                    used.setdefault(wid, []).append(day)
            for wid in sorted({w for w in seen.values()}):
                if wid not in used:
                    self.add("BLK-WK-04", S1, "/calendar/week_partition",
                             "week_id %r binds no working day inside the window: an empty week cannot "
                             "carry a constraint" % (wid,))
                    problem = True
            self.ctx.week_of_day = {d: w for d, w in seen.items() if d in working_set}
            self.ctx.week_ids = sorted(used)
        if problem:
            self.ctx.week_problem = "week_partition does not divide the planning window into weeks"

    def _employees(self) -> None:
        employees = self.doc.get("employees")
        if not isinstance(employees, list) or not employees:
            self.add("BLK-03", S1, "/employees", "employees is empty or not an array")
            return
        self.ctx.employees = [e for e in employees if isinstance(e, dict)]

        for i, emp in enumerate(employees):
            base = "/employees/%d" % i
            if not isinstance(emp, dict):
                self.add("BLK-03", S1, base, "employee entry is not an object")
                continue
            if not _nonempty_str(emp.get("employee_id")):
                self.add("BLK-01", S1, base + "/employee_id", "missing employee_id")

            reg = _num(emp.get("regular_hours_per_day"))
            if reg is None:
                self.add("BLK-04", S1, base + "/regular_hours_per_day",
                         "regular_hours_per_day is absent or is not a finite JSON number")
            elif reg <= 0:
                self.add("BLK-04", S1, base + "/regular_hours_per_day",
                         "regular_hours_per_day %r is not strictly positive" % (reg,))
            elif reg > 24:
                self.add("BLK-04", S1, base + "/regular_hours_per_day",
                         "regular_hours_per_day %r exceeds 24 h in a day" % (reg,))

            cap_present = "overtime_cap_hours" in emp
            cap = _num(emp.get("overtime_cap_hours"))
            if not cap_present or cap is None:
                self.add("BLK-05", S1, base + "/overtime_cap_hours",
                         "overtime_cap_hours is absent or is not a finite JSON number: "
                         "absent-as-0 and absent-as-unlimited are both fabrications")
            elif cap < 0:
                self.add("BLK-05", S1, base + "/overtime_cap_hours",
                         "overtime_cap_hours %r is negative" % (cap,))
            elif reg is not None and reg + cap > 24:
                self.add("BLK-05", S1, base + "/overtime_cap_hours",
                         "regular %r + overtime cap %r exceeds 24 h in a day" % (reg, cap))

            rate_present = "overtime_rate_hkd_per_hour" in emp
            rate = _num(emp.get("overtime_rate_hkd_per_hour"))
            if cap is not None and cap > 0:
                if not rate_present or rate is None:
                    self.add("BLK-06", S1, base + "/overtime_rate_hkd_per_hour",
                             "overtime_cap_hours > 0 but overtime_rate_hkd_per_hour is absent "
                             "or is not a finite JSON number: the optimised quantity would be "
                             "invented")
                elif rate == 0:
                    self.add("M-BLK-02", S3, base + "/overtime_rate_hkd_per_hour",
                             "overtime rate is 0 with a positive cap: the tightness "
                             "property of MODEL_NOTE §6.4 fails and overtime would float "
                             "at its cap")
                elif rate < 0:
                    self.add("BLK-06", S1, base + "/overtime_rate_hkd_per_hour",
                             "overtime rate %r is negative" % (rate,))
            elif cap is not None and cap == 0 and rate_present:
                self.add("BLK-06", S1, base + "/overtime_rate_hkd_per_hour",
                         "overtime_rate_hkd_per_hour is supplied while "
                         "overtime_cap_hours = 0; the field is forbidden there")

            eligible = emp.get("eligible_task_ids")
            if not isinstance(eligible, list):
                self.add("BLK-12", S1, base + "/eligible_task_ids",
                         "missing eligible_task_ids")
            else:
                seen = set()
                for j, tid in enumerate(eligible):
                    if not _nonempty_str(tid):
                        self.add("BLK-12", S1, base + "/eligible_task_ids/%d" % j,
                                 "eligible_task_ids contains a non-string entry")
                    elif tid in seen:
                        self.add("BLK-12", S1, base + "/eligible_task_ids/%d" % j,
                                 "duplicate eligible task id %r" % (tid,))
                    else:
                        seen.add(tid)

            if not _is_bool(emp.get("authorised")):
                self.add("BLK-12", S1, base + "/authorised",
                         "missing authorised: absent is neither true nor false")

            unavailable = emp.get("unavailable_dates")
            if not isinstance(unavailable, list):
                self.add("BLK-05", S1, base + "/unavailable_dates",
                         "missing unavailable_dates: absent is not \"available\"")
            else:
                seen_dates = set()
                for j, entry in enumerate(unavailable):
                    day = parse_iso_date(entry)
                    if day is None:
                        self.add("M-BLK-01", S3, base + "/unavailable_dates/%d" % j,
                                 "%r is not an ISO-8601 date" % (entry,))
                    elif day in seen_dates:
                        self.add("M-BLK-01", S3, base + "/unavailable_dates/%d" % j,
                                 "duplicate unavailable date %s" % day.isoformat())
                    else:
                        seen_dates.add(day)
                        if (self.ctx.window_start and self.ctx.window_end
                                and not (self.ctx.window_start <= day <= self.ctx.window_end)):
                            self.warn(
                                base + "/unavailable_dates/%d" % j,
                                "date %s lies outside the planning window and removes no "
                                "capacity" % day.isoformat(),
                            )

            salary = _num(emp.get("salary_hkd_per_period"))
            if "salary_hkd_per_period" not in emp or salary is None:
                self.add("BLK-16", S1, base + "/salary_hkd_per_period",
                         "salary_hkd_per_period is absent or is not a finite JSON number: the "
                         "committed-salary reporting line would vanish or be guessed")
            elif salary < 0:
                self.add("BLK-16", S1, base + "/salary_hkd_per_period",
                         "salary_hkd_per_period %r is negative" % (salary,))

            # RF-4A-030: the weekly cap is optional; `null` means "not declared", and nothing else may
            # stand in for it (absent-as-unlimited and absent-as-zero are both fabrications, exactly as
            # for the daily cap).
            if "overtime_cap_hours_per_week" in emp and emp.get("overtime_cap_hours_per_week") is not None:
                week_cap = _num(emp.get("overtime_cap_hours_per_week"))
                if week_cap is None:
                    self.add("BLK-05", S1, base + "/overtime_cap_hours_per_week",
                             "overtime_cap_hours_per_week is neither a finite JSON number nor null; "
                             "null is how a firm says 'not declared'")
                elif week_cap < 0:
                    self.add("BLK-05", S1, base + "/overtime_cap_hours_per_week",
                             "overtime_cap_hours_per_week %r is negative" % (week_cap,))

        # V5 (RF-4A-030): a declared weekly cap without a usable week boundary is a REJECTED_INPUT, never a
        # silently dropped row. The refusal names the missing input, because "data inconsistent" would send
        # the reader looking for a value when the boundary itself is what is absent.
        capped = [e for e in employees if isinstance(e, dict)
                  and e.get("overtime_cap_hours_per_week") is not None]
        if capped:
            calendar = self.doc.get("calendar")
            declared = isinstance(calendar, dict) and calendar.get("week_partition") is not None
            if not declared:
                self.add("BLK-WK-05", S1, "/calendar/week_partition",
                         "%d employee(s) declare overtime_cap_hours_per_week but no week_partition is "
                         "supplied: the missing input is the week boundary (/calendar/week_partition), "
                         "and a weekly cap cannot be enforced without one" % (len(capped),))
            elif self.ctx.week_problem is not None:
                self.add("BLK-WK-05", S1, "/calendar/week_partition",
                         "%d employee(s) declare overtime_cap_hours_per_week but the week boundary is "
                         "unusable (%s): the missing input is a usable week boundary"
                         % (len(capped), self.ctx.week_problem))

    def _tasks(self) -> None:
        tasks = self.doc.get("tasks")
        if not isinstance(tasks, list) or not tasks:
            self.add("BLK-03", S1, "/tasks", "tasks is empty or not an array")
            return
        self.ctx.tasks = [t for t in tasks if isinstance(t, dict)]

        for i, task in enumerate(tasks):
            base = "/tasks/%d" % i
            if not isinstance(task, dict):
                self.add("BLK-03", S1, base, "task entry is not an object")
                continue
            if not _nonempty_str(task.get("task_id")):
                self.add("BLK-01", S1, base + "/task_id", "missing task_id")
            if not _nonempty_str(task.get("client_id")):
                self.add("M-BLK-08", S3, base + "/client_id",
                         "missing client_id: the atomicity unit is undefined")

            duration = _num(task.get("duration_hours"))
            if "duration_hours" not in task or duration is None:
                self.add("BLK-07", S1, base + "/duration_hours",
                         "duration_hours is absent or is not a finite JSON number")
            elif duration <= 0:
                self.add("BLK-07", S1, base + "/duration_hours",
                         "duration_hours %r is not strictly positive" % (duration,))

            if parse_iso_date(task.get("ready_date")) is None:
                self.add("BLK-10", S1, base + "/ready_date",
                         "missing or non-ISO-8601 ready_date")

            sd_raw = task.get("statutory_deadline_date")
            if sd_raw is not None and parse_iso_date(sd_raw) is None:
                self.add("BLK-08", S1, base + "/statutory_deadline_date",
                         "%r is not an ISO-8601 date" % (sd_raw,))
            dl_raw = task.get("deadline_date")
            if dl_raw is not None and parse_iso_date(dl_raw) is None:
                self.add("BLK-08", S1, base + "/deadline_date",
                         "%r is not an ISO-8601 date" % (dl_raw,))
            if sd_raw is None and dl_raw is None:
                self.add("BLK-08", S1, base,
                         "neither statutory_deadline_date nor deadline_date is supplied: "
                         "no deadline can be established")

            buf = task.get("deadline_buffer_days")
            if buf is not None:
                if isinstance(buf, bool) or not isinstance(buf, int):
                    self.add("M-BLK-10", S3, base + "/deadline_buffer_days",
                             "deadline_buffer_days must be a non-negative integer")
                elif buf < 0 or buf > 365:
                    self.add("M-BLK-10", S3, base + "/deadline_buffer_days",
                             "deadline_buffer_days %r is outside 0..365" % (buf,))
            elif parse_iso_date(sd_raw) is not None:
                self.add("M-BLK-10", S3, base + "/deadline_buffer_days",
                         "statutory_deadline_date is supplied but deadline_buffer_days is "
                         "absent, so the internal deadline cannot be established and an "
                         "unsourced buffer would silently move a mandatory date")

            fee = task.get("statutory_filing_fee_hkd")
            if fee is not None:
                amount = _num(fee)
                if amount is None or amount < 0:
                    self.add("BLK-01", S1, base + "/statutory_filing_fee_hkd",
                             "statutory_filing_fee_hkd must be a number >= 0")

            documents = task.get("documents")
            if documents is not None:
                if not isinstance(documents, list):
                    self.add("BLK-10", S1, base + "/documents",
                             "documents is not an array")
                else:
                    for j, entry in enumerate(documents):
                        if not isinstance(entry, dict):
                            self.add("BLK-10", S1, base + "/documents/%d" % j,
                                     "document entry is not an object")
                            continue
                        if not _nonempty_str(entry.get("doc_id")):
                            self.add("BLK-10", S1, base + "/documents/%d/doc_id" % j,
                                     "missing doc_id")
                        if parse_iso_date(entry.get("ready_date")) is None:
                            self.add("BLK-10", S1, base + "/documents/%d/ready_date" % j,
                                     "missing or non-ISO-8601 ready_date")

            out = task.get("outsourcing")
            if not isinstance(out, dict):
                self.add("BLK-11", S1, base + "/outsourcing",
                         "missing outsourcing object: absent-as-\"not allowed\" hides an "
                         "approved option; record {\"permitted\": false, \"routes\": []}")
                continue
            if not _is_bool(out.get("permitted")):
                self.add("BLK-11", S1, base + "/outsourcing/permitted",
                         "missing or non-boolean outsourcing.permitted")
            routes = out.get("routes")
            if not isinstance(routes, list):
                self.add("BLK-11", S1, base + "/outsourcing/routes",
                         "missing outsourcing.routes array")
                continue
            if out.get("permitted") is True and not routes:
                self.add("BLK-11", S1, base + "/outsourcing/routes",
                         "permitted = true with no route: an approved option with no price "
                         "cannot be costed")

            seen_routes = set()
            for j, route in enumerate(routes):
                rbase = base + "/outsourcing/routes/%d" % j
                if not isinstance(route, dict):
                    self.add("BLK-11", S1, rbase, "route entry is not an object")
                    continue
                rid = route.get("route_id")
                if not _nonempty_str(rid):
                    self.add("BLK-01", S1, rbase + "/route_id", "missing route_id")
                elif rid in seen_routes:
                    self.add("BLK-01", S1, rbase + "/route_id",
                             "duplicate route_id %r within one task" % (rid,))
                else:
                    seen_routes.add(rid)
                if not _nonempty_str(route.get("provider_id")):
                    self.add("BLK-01", S1, rbase + "/provider_id", "missing provider_id")
                price = _num(route.get("package_price_hkd"))
                if "package_price_hkd" not in route or price is None:
                    self.add("BLK-11", S1, rbase + "/package_price_hkd",
                             "package_price_hkd is absent or is not a finite JSON number")
                elif price <= 0:
                    self.add("BLK-11", S1, rbase + "/package_price_hkd",
                             "package_price_hkd %r is not strictly positive" % (price,))
                # D-188 / RF-6A-001: `surcharge_hkd` is optional. Absent is off at exactly 0 — declared
                # behaviour, not an inference from silence. Present must be a finite, >= 0, 2 dp number;
                # a negative or imprecise one is refused here rather than rounded or ignored.
                if "surcharge_hkd" in route:
                    surcharge = _num(route.get("surcharge_hkd"))
                    if surcharge is None:
                        self.add("M-BLK-17", S1, rbase + "/surcharge_hkd",
                                 "surcharge_hkd is present but is not a finite JSON number; an optional "
                                 "leaf that is stated must be a value, not a placeholder")
                    elif surcharge < 0:
                        self.add("M-BLK-17", S1, rbase + "/surcharge_hkd",
                                 "surcharge_hkd %r is negative; a negative surcharge pays the schedule for "
                                 "selecting this route, which is the easier direction for Z" % (surcharge,))
                    elif not _two_dp(surcharge):
                        self.add("M-BLK-17", S1, rbase + "/surcharge_hkd",
                                 "surcharge_hkd %r is not stated to 2 decimal places; every money leaf is "
                                 "2 dp so the contribution can be re-added by hand" % (surcharge,))
                intake = parse_iso_date(route.get("intake_date"))
                promised = parse_iso_date(route.get("promised_completion_date"))
                if intake is None or promised is None:
                    missing = []
                    if intake is None:
                        missing.append("intake_date")
                    if promised is None:
                        missing.append("promised_completion_date")
                    self.add("M-BLK-04", S3, rbase,
                             "route lacks %s: outsourced work would be uncheckable for B "
                             "and C" % " and ".join(missing),
                             also=("BLK-11",))
                elif promised < intake:
                    self.add("M-BLK-04", S3, rbase + "/promised_completion_date",
                             "promised_completion_date %s precedes intake_date %s"
                             % (promised.isoformat(), intake.isoformat()),
                             also=("BLK-11",))
                if not _is_bool(route.get("permitted")):
                    self.add("BLK-11", S1, rbase + "/permitted",
                             "missing or non-boolean routes[].permitted")

    def _uniqueness(self) -> None:
        emp_seen: Dict[str, int] = {}
        for i, emp in enumerate(self.ctx.employees):
            eid = emp.get("employee_id")
            if not _nonempty_str(eid):
                continue
            if eid in emp_seen:
                self.add("BLK-01", S1, "/employees/%d/employee_id" % i,
                         "duplicate employee_id %r (first at index %d)"
                         % (eid, emp_seen[eid]))
            else:
                emp_seen[eid] = i
        self.ctx.emp_index = emp_seen

        task_seen: Dict[str, int] = {}
        client_seen: Dict[str, int] = {}
        for i, task in enumerate(self.ctx.tasks):
            tid = task.get("task_id")
            if _nonempty_str(tid):
                if tid in task_seen:
                    self.add("BLK-01", S1, "/tasks/%d/task_id" % i,
                             "duplicate task_id %r (first at index %d)"
                             % (tid, task_seen[tid]))
                else:
                    task_seen[tid] = i
            cid = task.get("client_id")
            if _nonempty_str(cid):
                if cid in client_seen:
                    self.add("M-BLK-08", S3, "/tasks/%d/client_id" % i,
                             "client_id %r is shared with tasks[%d]: two tasks would "
                             "jointly describe one package and satisfy constraint (A) twice "
                             "while every constraint still reported satisfied (D-02)"
                             % (cid, client_seen[cid]))
                else:
                    client_seen[cid] = i
        self.ctx.task_index = task_seen

    # == stage 2 ===========================================================
    def stage2(self) -> None:
        self._content_hash()
        self._sources_of_shared_leaves()
        for i, task in enumerate(self.ctx.tasks):
            self._task_semantics(i, task)
        self._eligibility()

    def _content_hash(self) -> None:
        stated = self.doc.get("content_hash")
        if not isinstance(stated, str) or not CONTENT_HASH_RE.match(stated):
            # Absent, empty or malformed is reported at stage 1 with its own reason; there is
            # no digest here to compare against, and inventing one would be the defect.
            return
        for drop in (False, True):
            if compute_content_hash(self.doc, drop_confirmation=drop) == stated.lower():
                return
        self.add("M-BLK-09", S3, "/content_hash",
                 "content_hash does not match the canonical document: the input was edited "
                 "after confirmation (I-4 violation)",
                 also=("BLK-01",))

    def _sources_of_shared_leaves(self) -> None:
        sources = self.ctx.sources
        for i, day in enumerate(self.ctx.non_working):
            ptrs = ["/calendar/non_working_dates/%d" % i,
                    "/calendar/non_working_dates/%s" % day.isoformat()]
            if prov.lookup(sources, ptrs) is None:
                self.add("M-BLK-12", S3, "/calendar/non_working_dates/%d" % i,
                         "non-working date %s has no _sources pointer: an invented holiday "
                         "changes capacity and therefore every deadline test (D-08)"
                         % day.isoformat())

    def _task_semantics(self, i: int, task: Dict[str, Any]) -> None:
        base = "/tasks/%d" % i
        tid = task.get("task_id")
        ready = parse_iso_date(task.get("ready_date"))
        dl = self._resolve_deadline(i, task, base)
        self._statutory_source(i, task, base)
        self._buffer_source(i, task, base)
        # D-188 / RF-6A-001: the three optional cost extensions, present-only. Absent leaves are not
        # defects and not missing data; a present one must be well formed and carry its own pointer.
        self._cost_extensions(i, task, base)

        if ready is not None and dl is not None and dl.day is not None:
            if ready > dl.day:
                self.add("M-BLK-06", S2, base + "/ready_date",
                         "ready_date %s is after deadline_date %s: infeasibility under "
                         "C and B with a gap of %d calendar day(s); the model never runs"
                         % (ready.isoformat(), dl.day.isoformat(), (ready - dl.day).days),
                         severity=INFEASIBLE)
        if ready is not None and self.ctx.window_start and ready < self.ctx.window_start:
            self.warn(base + "/ready_date",
                      "ready_date %s precedes the window; it maps to day index 1"
                      % ready.isoformat(), task_id=tid)

        documents = task.get("documents")
        if isinstance(documents, list) and documents and ready is not None:
            dates = [parse_iso_date(d.get("ready_date")) for d in documents
                     if isinstance(d, dict)]
            known = [d for d in dates if d is not None]
            if known:
                latest = max(known)
                if latest != ready:
                    self.add("BLK-10", S2, base + "/ready_date",
                             "ready_date %s does not equal max(documents[].ready_date) = %s "
                             "(C1)" % (ready.isoformat(), latest.isoformat()))
                if not any(d == ready for d in known):
                    self.add("BLK-10", S2, base + "/documents",
                             "no document attains ready_date %s; readiness would be "
                             "asserted by a package whose documents are not all ready"
                             % ready.isoformat())

        self._duration_gate(i, task, base, ready, dl)
        self._permissions(i, task, base, ready, dl)

    def _resolve_deadline(
        self, i: int, task: Dict[str, Any], base: str
    ) -> Optional[TaskDeadline]:
        """M-BLK-05/10/11/13/15.  Returns None when no usable deadline exists."""
        sd = parse_iso_date(task.get("statutory_deadline_date"))
        supplied = parse_iso_date(task.get("deadline_date"))
        buf_raw = task.get("deadline_buffer_days")
        buf = None if isinstance(buf_raw, bool) or not isinstance(buf_raw, int) else buf_raw
        window_start = self.ctx.window_start

        info = TaskDeadline()
        info.statutory, info.buffer = sd, buf

        if supplied is not None:
            info.basis = "supplied"
            day = supplied
            if self.ctx.calendar is not None and not self.ctx.calendar.is_working(day):
                previous = self.ctx.calendar.previous_working_day(day, floor=window_start)
                advice = previous.isoformat() if previous else "none inside the window"
                self.add("M-BLK-15", S3, base + "/deadline_date",
                         "supplied deadline_date %s is not a firm working day and therefore "
                         "has no day index; a date a human stated is never adjusted. "
                         "Previous working day (advice only): %s"
                         % (day.isoformat(), advice))
                info.day = None
                self.ctx.deadlines[i] = info
                return None
            if window_start is not None and day < window_start:
                self.add("M-BLK-05", S3, base + "/deadline_date",
                         "deadline_date %s is before planning_window.start_date %s: a rule "
                         "violation, never a clamp" % (day.isoformat(), window_start.isoformat()))
            if sd is not None and buf is not None:
                allowed = sd - _dt.timedelta(days=buf)
                if day > allowed:
                    self.add("M-BLK-13", S3, base + "/deadline_date",
                             "deadline_date %s is later than statutory_deadline_date %s "
                             "minus the %d-day buffer (%s): the deadline handed to the model "
                             "would already be relaxed (D-03)"
                             % (day.isoformat(), sd.isoformat(), buf, allowed.isoformat()))
                elif day < allowed:
                    ptrs = prov.array_leaf(["tasks"], i, ["deadline_date"],
                                           task.get("task_id"))
                    src = prov.lookup(self.ctx.sources, ptrs)
                    if not prov.is_instruction(src):
                        self.add("M-BLK-11", S3, base + "/deadline_date",
                                 "deadline_date %s is earlier than statutory_deadline_date %s "
                                 "minus the %d-day buffer (%s) with no instruction-kind "
                                 "_sources pointer recording the divergence as a stricter "
                                 "deadline (%s)"
                                 % (day.isoformat(), sd.isoformat(), buf,
                                    allowed.isoformat(), prov.describe(src)))
                    else:
                        info.checked_restatement = True
                else:
                    info.checked_restatement = True
            info.day = day
            self.ctx.deadlines[i] = info
            self._horizon_check(day, base)
            return info

        # -- derived path ---------------------------------------------------
        if sd is None or buf is None:
            self.ctx.deadlines[i] = info
            return None  # already reported (BLK-08 / M-BLK-10)
        info.basis = "derived"
        target = sd - _dt.timedelta(days=buf)
        if self.ctx.calendar is not None and not self.ctx.calendar.is_working(target):
            snapped = self.ctx.calendar.previous_working_day(target, floor=None)
            if snapped is None:
                self.add("M-BLK-15", S3, base + "/deadline_date",
                         "derived deadline %s is not a working day and no earlier working "
                         "day could be found" % target.isoformat())
                self.ctx.deadlines[i] = info
                return None
            info.snapped_from, info.snapped_to = target, snapped
            info.snap_days = (target - snapped).days
            day = snapped
        else:
            day = target
        info.day = day
        if window_start is not None and day < window_start:
            self.add("M-BLK-15", S3, base + "/deadline_date",
                     "derived deadline %s snaps back before planning_window.start_date %s, "
                     "so it has no day index" % (day.isoformat(), window_start.isoformat()))
            info.day = None
            self.ctx.deadlines[i] = info
            return None
        self.ctx.deadlines[i] = info
        self._horizon_check(day, base)
        return info

    def _horizon_check(self, day: _dt.date, base: str) -> None:
        end = self.ctx.window_end
        if end is not None and day > end:
            self.add("BLK-08", S2, base + "/deadline_date",
                     "deadline %s lies outside the planning window (ends %s): the horizon "
                     "must contain every deadline it is asked to schedule"
                     % (day.isoformat(), end.isoformat()))

    def _statutory_source(self, i: int, task: Dict[str, Any], base: str) -> None:
        sd = parse_iso_date(task.get("statutory_deadline_date"))
        if sd is None:
            # DEF-02 / D-024.1: a supplied deadline with no statutory date is VALID input (the
            # firm may be reporting the operative deadline it has already determined), so it is
            # never a block -- but constraint H is then unchecked, and silence about that is the
            # defect.  Exactly one disclosure branch is reachable: this schema has no
            # anniversary-of-incorporation field, so there is no "computable and not computed"
            # case to report.
            supplied = parse_iso_date(task.get("deadline_date"))
            if supplied is not None:
                self.warn(
                    base + "/statutory_deadline_date",
                    "statutory_deadline_date is not supplied for task %r while deadline_date %s "
                    "is: the statutory basis is unavailable and constraint H is therefore "
                    "UNCHECKED for this task. The supplied date is accepted as the firm's "
                    "operative deadline (deadline_basis = supplied); this disclosure is "
                    "non-blocking (D-024.1)"
                    % (task.get("task_id"), supplied.isoformat()),
                    rule_id="DEF-02",
                    task_id=task.get("task_id"),
                    deadline_basis="supplied",
                    disclosure="statutory basis unavailable; H unchecked",
                )
            return
        ptrs = prov.array_leaf(["tasks"], i, ["statutory_deadline_date"], task.get("task_id"))
        src = prov.lookup(self.ctx.sources, ptrs)
        if not prov.is_verified_rule(src):
            self.add("BLK-09", S2, base + "/statutory_deadline_date",
                     "statutory_deadline_date does not cite a verified rule (%s): an "
                     "uncited or unverified mandatory date blocks"
                     % prov.describe(src))

    def _buffer_source(self, i: int, task: Dict[str, Any], base: str) -> None:
        if task.get("deadline_buffer_days") is None:
            return
        ptrs = prov.array_leaf(["tasks"], i, ["deadline_buffer_days"], task.get("task_id"))
        src = prov.lookup(self.ctx.sources, ptrs)
        if not prov.is_instruction(src):
            self.add("M-BLK-10", S3, base + "/deadline_buffer_days",
                     "deadline_buffer_days has no instruction-kind _sources pointer (%s): "
                     "an unsourced buffer silently moves a mandatory deadline"
                     % prov.describe(src))

    def _duration_gate(
        self,
        i: int,
        task: Dict[str, Any],
        base: str,
        ready: Optional[_dt.date],
        dl: Optional[TaskDeadline],
    ) -> None:
        duration = _num(task.get("duration_hours"))
        if duration is None or duration <= 0:
            return
        ceiling = 0.0
        for emp in self.ctx.employees:
            reg = _num(emp.get("regular_hours_per_day"))
            cap = _num(emp.get("overtime_cap_hours"))
            if reg is not None and cap is not None:
                ceiling = max(ceiling, reg + cap)
        if duration <= ceiling:
            return
        routes = self._admissible_routes(i, task, ready, dl, emit=False)
        if routes:
            return
        self.add("BLK-07", S2, base + "/duration_hours",
                 "duration_hours %.2f exceeds the largest single employee-day %.2f and no "
                 "admissible route exists: refused by the adapter before any model is built, "
                 "reported as infeasibility under D. The duration is never truncated, rounded "
                 "down or split to fit" % (duration, ceiling),
                 severity=INFEASIBLE,
                 detail={"duration_hours": duration, "max_employee_day_hours": ceiling})

    def _admissible_routes(
        self,
        i: int,
        task: Dict[str, Any],
        ready: Optional[_dt.date],
        dl: Optional[TaskDeadline],
        emit: bool,
    ) -> List[str]:
        """`R*_j` including the M-BLK-14 exclusions.  Emits M-BLK-14/12 when `emit`."""
        out = task.get("outsourcing")
        if not isinstance(out, dict):
            return []
        routes = out.get("routes")
        if not isinstance(routes, list):
            return []
        base = "/tasks/%d/outsourcing" % i
        tid = task.get("task_id")
        obj_permitted = out.get("permitted") is True
        obj_ptr = prov.array_leaf(["tasks"], i, ["outsourcing", "permitted"], tid)
        obj_src = prov.lookup(self.ctx.sources, obj_ptr)
        obj_ok = obj_permitted and prov.is_instruction(obj_src)

        admitted: List[str] = []
        excluded: List[Dict[str, Any]] = []
        for j, route in enumerate(routes):
            if not isinstance(route, dict):
                continue
            rid = route.get("route_id")
            rbase = base + "/routes/%d" % j
            if route.get("permitted") is not True:
                excluded.append({"route_id": rid, "reason": "permitted is false"})
                continue
            ptrs = prov.array_leaf(["tasks"], i,
                                   ["outsourcing", "routes", j, "permitted"], tid)
            if rid is not None:
                ptrs.append("/tasks/%s/outsourcing/routes/%s/permitted"
                            % (_esc(tid) if tid else i, _esc(rid)))
            src = prov.lookup(self.ctx.sources, ptrs)
            if not prov.is_instruction(src):
                if emit:
                    self.add("M-BLK-14", S2, rbase + "/permitted",
                             "permitted = true with no recorded approval basis (%s): the "
                             "route is inadmissible, excluded from R*_j, and the run "
                             "continues with this warning" % prov.describe(src),
                             severity=INADMISSIBLE,
                             detail={"task_id": tid, "route_id": rid,
                                     "exclusion_reason": "no recorded approval basis"})
                excluded.append({"route_id": rid,
                                 "reason": "no recorded approval basis"})
                continue
            if not obj_ok:
                if emit:
                    reason = ("object-level permitted is false" if not obj_permitted
                              else "object-level permitted has no recorded approval basis")
                    self.add("M-BLK-14", S2, base + "/permitted",
                             "%s: every route beneath it is excluded from R*_j" % reason,
                             severity=INADMISSIBLE,
                             detail={"task_id": tid, "route_id": rid,
                                     "exclusion_reason": reason})
                excluded.append({"route_id": rid, "reason": reason})
                continue
            intake = parse_iso_date(route.get("intake_date"))
            promised = parse_iso_date(route.get("promised_completion_date"))
            if intake is None or promised is None:
                excluded.append({"route_id": rid, "reason": "dates missing"})
                continue
            if ready is not None and intake < ready:
                excluded.append({"route_id": rid,
                                 "reason": "intake_date %s precedes ready_date %s"
                                           % (intake.isoformat(), ready.isoformat())})
                continue
            if dl is not None and dl.day is not None and promised > dl.day:
                excluded.append({"route_id": rid,
                                 "reason": "promised_completion_date %s is after deadline %s"
                                           % (promised.isoformat(), dl.day.isoformat())})
                continue
            if emit:
                self._route_value_sources(i, tid, j, rid, rbase, route)
            admitted.append(rid)
        if emit:
            self.ctx.route_sets[i] = admitted
            if excluded:
                self.ctx.excluded[i] = excluded
        return admitted

    def _route_value_sources(
        self, i: int, tid: Optional[str], j: int, rid: Optional[str], rbase: str,
        route: Optional[Dict[str, Any]] = None,
    ) -> None:
        #: D-188: `surcharge_hkd` joins the leaf set **only when it is stated** — an absent optional leaf
        #: is the extension off at 0 and needs no citation, while a present one enters Z and must be
        #: marked. The three route facts are mandatory, so they are always checked.
        leaves = ["package_price_hkd", "intake_date", "promised_completion_date"]
        if isinstance(route, dict) and "surcharge_hkd" in route:
            leaves.append("surcharge_hkd")
        for leaf in leaves:
            ptrs = prov.array_leaf(["tasks"], i,
                                   ["outsourcing", "routes", j, leaf], tid)
            if rid is not None:
                ptrs.append("/tasks/%s/outsourcing/routes/%s/%s"
                            % (_esc(tid) if tid else i, _esc(rid), leaf))
            if prov.lookup(self.ctx.sources, ptrs) is None:
                self.add("M-BLK-12", S3, rbase + "/" + leaf,
                         "%s has no _sources pointer at this exact leaf: it sets the "
                         "outsourcing half of Z and would enter the objective unmarked "
                         "(D-12)" % leaf)

    def _cost_extensions(self, i: int, task: Dict[str, Any], base: str) -> None:
        """D-188 / RF-6A-001: the optional cost leaves that are stated at the task level.

        Three declared facts, one rule:
          * an **absent** optional leaf is the extension switched off at exactly 0 — declared behaviour,
            never an inference from silence, and never reported as missing data;
          * a **present** leaf must be a finite number in range and 2 dp. A malformed one is refused
            (`M-BLK-17`), never coerced, rounded or dropped; the withdrawn budget-provenance id is not
            reused for it (D-025/D-048);
          * a present leaf feeds the incremental cost Z, so it needs its own `_sources` pointer at that
            exact leaf (`M-BLK-12`, D-12) — an unmarked number must not enter the objective.

        `price_override_hkd` additionally contradicts `outsourcing.permitted = false`: a price for an
        option that is not approved cannot be modelled, and the two facts are refused together rather
        than one silently winning.
        """
        tid = task.get("task_id")

        if "internal_cost_per_hour_hkd" in task:
            path = base + "/internal_cost_per_hour_hkd"
            rate = _num(task.get("internal_cost_per_hour_hkd"))
            if rate is None:
                self.add("M-BLK-17", S1, path,
                         "internal_cost_per_hour_hkd is present but is not a finite JSON number")
            elif rate < 0:
                self.add("M-BLK-17", S1, path,
                         "internal_cost_per_hour_hkd %r is negative; a negative rate pays for internal work "
                         "and would pull tasks in-house for the wrong reason" % (rate,))
            elif not _two_dp(rate):
                self.add("M-BLK-17", S1, path,
                         "internal_cost_per_hour_hkd %r is not stated to 2 decimal places; every money leaf "
                         "is 2 dp so rate x hours is re-addable by hand" % (rate,))
            else:
                self._extension_source("internal_cost_per_hour_hkd",
                                       ["internal_cost_per_hour_hkd"], i, tid, path)

        outsourcing = task.get("outsourcing")
        if isinstance(outsourcing, dict) and "price_override_hkd" in outsourcing:
            path = base + "/outsourcing/price_override_hkd"
            override = _num(outsourcing.get("price_override_hkd"))
            if override is None:
                self.add("M-BLK-17", S1, path,
                         "price_override_hkd is present but is not a finite JSON number")
            elif override <= 0:
                self.add("M-BLK-17", S1, path,
                         "price_override_hkd %r is not strictly positive; a free (or negative) outsourcing "
                         "price pays the schedule for outsourcing" % (override,))
            elif not _two_dp(override):
                self.add("M-BLK-17", S1, path,
                         "price_override_hkd %r is not stated to 2 decimal places; every money leaf is 2 dp "
                         "so the figure can be re-added by hand" % (override,))
            else:
                if outsourcing.get("permitted") is not True:
                    self.add("M-BLK-17", S1, path,
                             "price_override_hkd is stated while outsourcing.permitted is %r: a price for "
                             "an option that is not approved cannot be modelled, and the two facts "
                             "contradict each other" % (outsourcing.get("permitted"),),
                             also=("BLK-11",))
                self._extension_source("price_override_hkd",
                                       ["outsourcing", "price_override_hkd"], i, tid, path)

    def _extension_source(
        self, leaf: str, segments: List[Any], i: int, tid: Optional[str], path: str
    ) -> None:
        """`M-BLK-12` for one present optional cost leaf: no pointer at this exact leaf is a BLOCK."""
        ptrs = prov.array_leaf(["tasks"], i, segments, tid)
        if prov.lookup(self.ctx.sources, ptrs) is None:
            self.add("M-BLK-12", S3, path,
                     "%s has no _sources pointer at this exact leaf: it is a stated value that feeds the "
                     "incremental cost Z, so it cannot enter the objective unmarked (D-12)" % leaf)

    def _permissions(
        self,
        i: int,
        task: Dict[str, Any],
        base: str,
        ready: Optional[_dt.date],
        dl: Optional[TaskDeadline],
    ) -> None:
        self._admissible_routes(i, task, ready, dl, emit=True)

    def _eligibility(self) -> None:
        for i, task in enumerate(self.ctx.tasks):
            tid = task.get("task_id")
            if not _nonempty_str(tid):
                continue
            eligible = [e for e in self.ctx.employees
                        if _nonempty_str(e.get("employee_id"))
                        and isinstance(e.get("eligible_task_ids"), list)
                        and tid in e.get("eligible_task_ids")
                        and e.get("authorised") is True]
            if not eligible:
                self.add("M-BLK-07", S2, "/tasks/%d" % i,
                         "no employee is both eligible and authorised for task %r: "
                         "infeasibility under E. Eligibility is never widened to repair it"
                         % (tid,),
                         severity=INFEASIBLE,
                         also=("BLK-12",),
                         detail={"task_id": tid})

        # every eligible id must resolve to a task that exists
        for i, emp in enumerate(self.ctx.employees):
            listed = emp.get("eligible_task_ids")
            if not isinstance(listed, list):
                continue
            for j, tid in enumerate(listed):
                if _nonempty_str(tid) and tid not in self.ctx.task_index:
                    self.add("BLK-12", S2, "/employees/%d/eligible_task_ids/%d" % (i, j),
                             "eligible task id %r does not exist in tasks[]" % (tid,))


def _esc(token: Any) -> str:
    return str(token).replace("~", "~0").replace("/", "~1")


def run(
    doc: Any, previous_spec_version: Optional[str] = None
) -> Tuple[ValidationResult, Context, bool]:
    """Stages 1-3.  Returns the result, the derivation context, and whether anything blocks."""
    v = Validator(doc, previous_spec_version=previous_spec_version)
    v.stage1()
    v.result.stages_run.append(S1)
    v.stage2()
    v.result.stages_run.append(S2)
    v.result.stages_run.append(S3)
    return v.result, v.ctx, v.blocking

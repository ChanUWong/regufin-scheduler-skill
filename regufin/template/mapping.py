"""Template keys -> specification JSON Pointers.

This table is the authority for the template format: a key that is not in it is refused, so a typo in a
template is reported rather than silently dropped. Each entry is ``(relative_pointer, kind, required)``.

Kinds
    ``string``       non-empty, no whitespace inside (ids, versions, currency codes)
    ``text``         non-empty, free text (a citation's locator); surrounding whitespace is trimmed
    ``number``       finite decimal, non-negative
    ``int``          integer, non-negative
    ``bool``         exactly ``true`` or ``false``
    ``date``         ``YYYY-MM-DD``, an existing calendar date
    ``string_list``  comma separated, may be empty
    ``int_list``     comma separated integers, each 1..7 (ISO weekday numbering, Monday = 1)
    ``date_list``    comma separated dates, may be empty

A list key may be written with an empty right-hand side (``key =``) meaning the empty list; a scalar key
may not. There is no default for any key: what a template does not state, the document does not state.
"""
from __future__ import annotations

#: Single (non-repeatable) sections. Order here is the order the document is assembled in.
SECTIONS = ("batch", "planning_window", "calendar", "budget")

#: Repeatable sections, in the order their array appears in the document.
REPEATABLE = ("employee", "task", "route")

#: Sections that are not part of the specification body.
SOURCES = "source"
PROVENANCE = "provenance"

#: ``section -> {key: (pointer relative to the section object, kind, required)}``
FIELDS = {
    "batch": {
        "spec_version": ("/spec_version", "string", True),
        "schema_version": ("/schema_version", "string", True),
        "currency": ("/currency", "string", True),
        "hours_unit": ("/hours_unit", "string", True),
    },
    "planning_window": {
        "start_date": ("/start_date", "date", True),
        "end_date": ("/end_date", "date", True),
    },
    "calendar": {
        "working_weekdays": ("/working_weekdays", "int_list", True),
        "non_working_dates": ("/non_working_dates", "date_list", True),
    },
    "budget": {
        "approved_amount_hkd": ("/approved_amount_hkd", "number", True),
    },
    "employee": {
        "employee_id": ("/employee_id", "string", True),
        "regular_hours_per_day": ("/regular_hours_per_day", "number", True),
        "overtime_cap_hours": ("/overtime_cap_hours", "number", True),
        "overtime_rate_hkd_per_hour": ("/overtime_rate_hkd_per_hour", "number", True),
        "salary_hkd_per_period": ("/salary_hkd_per_period", "number", True),
        "authorised": ("/authorised", "bool", True),
        "eligible_task_ids": ("/eligible_task_ids", "string_list", True),
        "unavailable_dates": ("/unavailable_dates", "date_list", True),
    },
    "task": {
        "task_id": ("/task_id", "string", True),
        "client_id": ("/client_id", "string", True),
        "duration_hours": ("/duration_hours", "number", True),
        "ready_date": ("/ready_date", "date", True),
        "deadline_date": ("/deadline_date", "date", False),
        "statutory_deadline_date": ("/statutory_deadline_date", "date", False),
        "deadline_buffer_days": ("/deadline_buffer_days", "int", False),
        "statutory_filing_fee_hkd": ("/statutory_filing_fee_hkd", "number", False),
        "internal_cost_per_hour_hkd": ("/internal_cost_per_hour_hkd", "number", False),
        "outsourcing.permitted": ("/outsourcing/permitted", "bool", True),
        "outsourcing.price_override_hkd": ("/outsourcing/price_override_hkd", "number", False),
    },
    "route": {
        "route_id": ("/route_id", "string", True),
        "provider_id": ("/provider_id", "string", True),
        "package_price_hkd": ("/package_price_hkd", "number", True),
        "intake_date": ("/intake_date", "date", True),
        "promised_completion_date": ("/promised_completion_date", "date", True),
        "permitted": ("/permitted", "bool", True),
        "surcharge_hkd": ("/surcharge_hkd", "number", False),
    },
    SOURCES: {
        "kind": ("/kind", "string", True),
        "ref_id": ("/ref_id", "string", True),
        "locator": ("/locator", "text", True),
        "retrieved_at": ("/retrieved_at", "string", True),
        "verification": ("/verification", "string", True),
    },
}

#: Template-only keys: they address a section and never appear in the document.
TEMPLATE_ONLY = {
    "route": {"task": "the ``task_id`` this route belongs to"},
}

#: The status a template generates. A template never carries ``confirmed_by`` / ``content_hash``: the value
#: is the only legal pre-confirmation state (``docs/INPUT_SCHEMA.md`` §2), not a default filled in for
#: silence, and it keeps the document from claiming a confirmation it does not have.
GENERATED_STATUS = "draft"


def section_fields(section: str):
    return FIELDS.get(section, {})


def known_sections():
    return tuple(FIELDS) + (PROVENANCE,)

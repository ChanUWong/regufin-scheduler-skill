"""B-4: deterministic validation of a candidate scheduling specification."""

from .validator import (  # noqa: F401
    CODES,
    NON_FINITE,
    NON_NUMERIC,
    RELAXES_CONSTRAINT,
    VALUE_OUT_OF_RANGE,
    Result,
    Violation,
    canonical_json,
    digest_of,
    validate,
)

__all__ = [
    "CODES", "NON_FINITE", "NON_NUMERIC", "RELAXES_CONSTRAINT", "VALUE_OUT_OF_RANGE", "Result",
    "Violation", "canonical_json", "digest_of", "validate",
]

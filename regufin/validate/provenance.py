"""`_sources` provenance: RFC-6901 JSON Pointers to source objects.

The schema allows exactly one provenance mechanism -- pointers in the top-level `_sources`
object -- and withdrew the earlier inline `source_ref` (D-10).  A pointer is an exact leaf
address, so this module does not do prefix or fuzzy matching.

**Index forms.** A leaf inside an array can be addressed two ways and both are accepted:

    /tasks/0/outsourcing/routes/1/permitted     positional
    /tasks/TA/outsourcing/routes/R-A1/permitted identity-based

Positional pointers are fragile (one reordering silently re-points a citation) while identity
pointers survive reordering but require the id to be unique.  The schema does not choose, so
the validator accepts either rather than rejecting a document over a notation the schema never
fixed.  This is recorded as an interface item, not as a rule.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

INSTRUCTION = "instruction"
RULE = "rule"


def _escape(token: str) -> str:
    # RFC 6901 escaping: ~ -> ~0, / -> ~1
    return str(token).replace("~", "~0").replace("/", "~1")


def leaf_pointers(segments: Iterable[Any]) -> List[str]:
    """Build every acceptable pointer for one leaf from its path segments.

    Segments are alternating keys and array positions, e.g.
    `["tasks", 0, "outsourcing", "permitted"]`.  Positions are expanded by the caller into
    an identity alternative; here we only join.
    """
    return ["/" + "/".join(_escape(s) for s in segments)]


def candidates(*variants: Iterable[Any]) -> List[str]:
    """Join several segment variants into pointer strings."""
    out: List[str] = []
    for variant in variants:
        ptr = "/" + "/".join(_escape(s) for s in variant)
        if ptr not in out:
            out.append(ptr)
    return out


def array_leaf(
    prefix: Iterable[Any], index: int, leaf: Iterable[Any], identity: Optional[str] = None
) -> List[str]:
    """Pointers for a leaf under an array element, positional and (if given) identity form."""
    prefix = list(prefix)
    leaf = list(leaf)
    forms = [prefix + [index] + leaf]
    if identity is not None:
        forms.append(prefix + [identity] + leaf)
    return candidates(*forms)


def lookup(sources: Any, pointers: Iterable[str]) -> Optional[Dict[str, Any]]:
    """First source object found at any of `pointers`, else None."""
    if not isinstance(sources, dict):
        return None
    for ptr in pointers:
        value = sources.get(ptr)
        if isinstance(value, dict):
            return value
    return None


def is_instruction(source: Optional[Dict[str, Any]]) -> bool:
    """True when the pointer records a management instruction, not a rule or a guess.

    `verification` must be **stated**.  A pointer that omits the key states no basis, so it is refused
    exactly as `verification = unverified` is refused.  Until RF-5A-001 the default was the empty
    string, which is `!= "unverified"` and therefore passed, so an unstated status was silently
    accepted here while `is_verified_rule` below already refused it.  The two halves of this module
    now agree about what an unstated verification means.
    """
    if not source:
        return False
    if source.get("kind") != INSTRUCTION:
        return False
    verification = source.get("verification")
    if not isinstance(verification, str) or not verification.strip():
        return False                                  # an unstated status is not a verified one
    return verification.strip().lower() != "unverified"


def is_verified_rule(source: Optional[Dict[str, Any]]) -> bool:
    """True when the pointer records a *verified* rule citation (BLK-09).

    An `unverified` rule source does not satisfy the deadline's citation requirement: the
    value would enter a mandatory date test without a checked basis.
    """
    if not source:
        return False
    if source.get("kind") != RULE:
        return False
    return str(source.get("verification", "")).lower() == "verified"


def describe(source: Optional[Dict[str, Any]]) -> str:
    if not source:
        return "no pointer"
    kind = source.get("kind", "?")
    verification = source.get("verification", "?")
    return "kind=%s, verification=%s" % (kind, verification)

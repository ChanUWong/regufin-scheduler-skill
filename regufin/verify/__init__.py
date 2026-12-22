"""Independent schedule checker — the entry point.

`check(spec, candidate)` judges a candidate schedule against the confirmed specification and nothing else.
It imports no part of the optimiser, never calls `coptpy`, shells out to nothing, and uses the standard
library only; the specification's hash and the schedule are the sole coupling to the producer
(`docs/VERIFICATION_SPEC.md` §2.6).

Two separations carry the weight of RF-4-002, and both are properties of the output rather than of the prose:

1. **Executed versus declared.** `checks_run` and `checks_unchecked` are a partition of the twelve check ids,
   each entry derived from what the check actually did; `Result.seal()` refuses a result where an id is
   missing, duplicated, or in both lists. An id in `checks_unchecked` always carries the field that was
   absent. The checker never reports a check it did not perform.
2. **Refuted claim versus malformed evidence.** `FAIL` means recomputation found the schedule breaking a
   rule. `RECORD_MALFORMED` means the producer's own document contradicts itself (a bound beside an
   infeasibility claim, a relative gap dividing by zero, a tolerance stated twice with different values).
   The remedies are opposite, so `reason_class` names which one a consumer is looking at.

The verdict vocabulary is the checker's own and is deliberately **disjoint from the solver's five outcome
codes** (HF-3): a producer's `INFEASIBLE_PROVEN` never reaches a verdict field, and the corroborated case is
`INFEASIBILITY_CORROBORATED`, a word no solver emits. Where a claim has no schedule behind it, the result is a
separate, differently labelled object — `verify.infeasible.corroborate` — which does not pretend to have
verified a schedule that does not exist.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from .checks import (
    OBJECTIVE_TOLERANCE,
    PROVENANCE,
    Checker,
    Finding,
    infeasibility_certificates,
    objective_matches,
)
from .derive import InputError, money, ParameterSet
from .infeasible import corroborate, enumerate_atomic_schedules
from .inputs import Candidate, GateFailure, content_hash, gate_spec, load_json, stale_reason
from .vocabulary import CLAIM_REFUTED, LAYER_FIELD, LAYER_VERDICT, REASON_CLASSES, VERDICT_CODES

__all__ = [
    "check",
    "check_files",
    "Checker",
    "PROVENANCE",
    "VERDICT_CODES",
    "REASON_CLASSES",
    "ALL_CHECKS",
    "OBJECTIVE_TOLERANCE",
    "content_hash",
    "load_json",
]

# The checker's own words live in `vocabulary.py`, imported above and re-exported here: `inputs.py` needs the
# same constants to refuse a verdict where a producer status belongs, and it cannot import this module.
#
# Layer 1 (the producer's `status`) keeps `INFEASIBLE_PROVEN`; that is a committed contract from RF-4-001 and
# does not move. Layer 2 (this verdict) says `INFEASIBILITY_CORROBORATED`. The two spellings diverge on
# purpose (D-035), so the objects are told apart by the marker field below and never by whether a code happens
# to be legal in both vocabularies.

# The partition sealed on every schedule judgement. `INPUT` is deliberately absent: it is the pre-check id
# reported when no judgement happens at all, so it can never be one of the twelve.
ALL_CHECKS = ("A", "B", "C", "D", "E", "F", "G", "H", "ATOMICITY", "TIGHTNESS", "COST", "STATUS")

_SEVERITY_CLASS = {
    "block": "schedule_violation",
    "record": "evidence_inconsistent",
    "advisory": "advisory",
}


def _blank_verdict(verdict: str, spec: Optional[Dict], candidate: Optional[Dict]) -> Dict:
    # A verdict word outside the eight is refused outright. Defaulting it would be the worst outcome
    # available: a legacy `INFEASIBLE_PROVEN` in a verdict position would arrive looking like a judgement
    # while carrying no reason class, and a consumer reading "unknown" tends to read "no violation".
    if verdict not in VERDICT_CODES:
        raise ValueError(
            "refusing to emit %r as a verdict: it is not one of this checker's eight codes %r (D-035). A "
            "producer status word is not a verdict, and an unrecognised verdict must not be defaulted, "
            "because a default reads as 'no violation'" % (verdict, list(VERDICT_CODES))
        )
    return {
        LAYER_FIELD: LAYER_VERDICT,
        "verdict": verdict,
        "reason_class": REASON_CLASSES[verdict],
        "checks_run": [],
        "checks_unchecked": [],
        "failures": [],
        "malformed": [],
        "advisories": [],
        # Whether the statutory leg of H could be checked is a property of the record's coverage, not of the
        # verdict word, so it is reported on every path -- including the paths where no check ran at all.
        "statutory_deadlines": {
            "state": "UNKNOWN",
            "tasks_total": None,
            "checked": [],
            "unchecked": [],
            "breached": [],
            "detail": "no judgement ran, so no statutory deadline was examined",
        },
        "cost": {},
        "input": {
            "spec_version": (spec or {}).get("spec_version"),
            "spec_sha256": (spec or {}).get("content_hash"),
            "candidate_status": (candidate or {}).get("status"),
        },
        "certificates": [],
        "binding_constraints": [],
        "corroboration": None,
        "notes": [],
    }


def _finding_dicts(findings: List[Finding]) -> List[Dict]:
    rendered = []
    for finding in findings:
        record = finding.to_dict()
        record["reason_class"] = _SEVERITY_CLASS.get(finding.severity, "advisory")
        rendered.append(record)
    return rendered


def check(spec: Dict, candidate_document: Dict, require_contract: bool = True) -> Dict:
    """Return the verdict record for one candidate schedule against one confirmed specification."""
    try:
        parameters = gate_spec(spec)
    except GateFailure as failure:
        verdict = _blank_verdict("INVALID_INPUT", spec, candidate_document)
        verdict["failures"].append(
            dict(
                Finding("INPUT", "%s: %s" % (failure.reason, failure.detail)).to_dict(),
                reason_class="input_unusable",
            )
        )
        verdict["notes"].append("No check ran: the specification is not usable (VERIFICATION_SPEC §2.1).")
        return verdict

    try:
        candidate = Candidate(candidate_document, require_contract)
    except (GateFailure, InputError) as failure:
        # An unparseable entry is refused here rather than inside a check: no rule can be judged against a
        # document that cannot be read, and letting the exception escape would turn a verdict into a traceback.
        verdict = _blank_verdict("INVALID_INPUT", spec, candidate_document)
        detail = getattr(failure, "detail", None) or str(failure)
        reason = getattr(failure, "reason", "SCHEMA_INVALID")
        verdict["failures"].append(
            dict(
                Finding("INPUT", "%s: %s" % (reason, detail)).to_dict(),
                reason_class="input_unusable",
            )
        )
        verdict["notes"].append("No check ran: the candidate is not a readable result document.")
        return verdict

    stale = stale_reason(spec, candidate)
    if stale is not None:
        verdict = _blank_verdict("INVALID_INPUT", spec, candidate_document)
        verdict["failures"].append(
            dict(Finding("INPUT", "STALE_INPUT: " + stale).to_dict(), reason_class="input_unusable")
        )
        verdict["notes"].append(
            "The schedule was produced against a different specification version; nothing about it can be "
            "verified against this one."
        )
        return verdict

    if not candidate.has_schedule:
        return _judge_without_schedule(parameters, candidate, spec, candidate_document)

    checker = Checker(parameters, candidate)
    result = checker.result
    certificates = infeasibility_certificates(parameters)

    try:
        checker.check_atomicity()
        checker.check_a()
        checker.check_dates()
        checker.check_people()
        checker.check_outsourcing()
        checker.check_cost()
        checker.check_status()
        result.seal(ALL_CHECKS)
    except InputError as error:
        # A checker that dies on a malformed schedule has verified nothing, and a traceback is not a verdict:
        # report it as unusable input rather than letting the exception escape. The two lists are still
        # sealed, with the checks that never ran named as unchecked for exactly that reason.
        result.seal(ALL_CHECKS, missing_reason="the examination stopped before this check ran: %s" % error)
        verdict = _blank_verdict("INVALID_INPUT", spec, candidate_document)
        verdict["checks_run"] = list(result.checks_run)
        verdict["checks_unchecked"] = list(result.checks_unchecked)
        verdict["failures"] = _finding_dicts(result.blocking())
        verdict["failures"].append(
            dict(
                Finding("INPUT", "schedule could not be examined: %s" % error).to_dict(),
                reason_class="input_unusable",
            )
        )
        verdict["malformed"] = _finding_dicts(result.malformed())
        verdict["advisories"] = _finding_dicts(
            [finding for finding in result.findings if finding.severity == "advisory"]
        )
        verdict["notes"].append(
            "The examination stopped early; this verdict says nothing about the schedule's cost or "
            "feasibility."
        )
        return verdict

    blocking = result.blocking()
    malformed = result.malformed()
    notes: List[str] = []
    if blocking:
        verdict_code = "FAIL"
    elif candidate.status == "INFEASIBLE_PROVEN":
        # The claim is that no schedule exists, and here is one. That is a refutation, not a shape defect.
        verdict_code = "FAIL"
        notes.append(
            "status INFEASIBLE_PROVEN beside a schedule that passes every check: the schedule is a "
            "counterexample, so the infeasibility claim is refuted (claim_refuted)."
        )
    elif malformed:
        verdict_code = "RECORD_MALFORMED"
        notes.append(
            "The schedule itself was not refuted by any check; the producer's evidence is internally "
            "inconsistent, so the result cannot be accepted (details in `malformed`). Fixing this is a "
            "producer change, not a reschedule."
        )
    elif candidate.status == "OPTIMAL_PROVEN":
        verdict_code = "PASS"
    else:
        verdict_code = "INCUMBENT_VERIFIED"

    verdict = _blank_verdict(verdict_code, spec, candidate_document)
    if candidate.status == "INFEASIBLE_PROVEN" and not blocking:
        verdict["reason_class"] = CLAIM_REFUTED
    verdict["failures"] = _finding_dicts(blocking)
    verdict["malformed"] = _finding_dicts(malformed)
    verdict["advisories"] = _finding_dicts(
        [finding for finding in result.findings if finding.severity == "advisory"]
    )
    verdict["checks_run"] = list(result.checks_run)
    verdict["checks_unchecked"] = list(result.checks_unchecked)
    verdict["certificates"] = certificates
    verdict["binding_constraints"] = sorted(
        set(
            letter
            for certificate in certificates
            for letter in str(certificate.get("constraint") or "").split("+")
            if letter
        )
    )
    verdict["notes"] = notes + list(result.notes)
    verdict["statutory_deadlines"] = checker.statutory_summary()

    cost = result.cost
    if cost:
        verdict["cost"] = {
            "overtime_total_hkd": money(cost.get("overtime_total_hkd", 0)),
            "outsourcing_total_hkd": money(cost.get("outsourcing_total_hkd", 0)),
            "incremental_total_hkd": money(cost.get("incremental_total_hkd", 0)),
            "budget_hkd": money(cost.get("budget_hkd", 0)),
            "residual_hkd": money(cost.get("residual_hkd", 0)),
            "arithmetic": list(cost.get("arithmetic") or []),
        }
    return verdict


def _judge_without_schedule(parameters: ParameterSet, candidate: Candidate, spec: Dict, document: Dict) -> Dict:
    """No incumbent: there is no schedule to verify, so the answer is about the claim, not about a plan.

    The status decides what can honestly be said. Only `INFEASIBLE_PROVEN` is a claim about the *feasible
    set*, and only that claim can be corroborated (by certificate or by exhaustion) or refuted (by a witness).
    A timeout with no incumbent asserts nothing about the feasible set — the existence of a schedule does not
    refute a search that ran out of time — so it is never upgraded and never downgraded by enumeration.
    """
    checker = Checker(parameters, candidate)
    result = checker.result
    certificates = infeasibility_certificates(parameters)
    checker.check_status()
    result.seal(
        ALL_CHECKS,
        missing_reason="the record carries no candidate schedule, so no schedule check applies to it",
    )

    malformed = result.malformed()
    corroboration = None
    notes: List[str] = []

    if candidate.status in ("OPTIMAL_PROVEN", "FEASIBLE_NOT_PROVEN"):
        # An incumbent status with no incumbent behind it: a record defect, not a claim about emptiness.
        verdict_code = "RECORD_MALFORMED"
        reason_class = REASON_CLASSES[verdict_code]
        notes.append(
            "status %s claims an incumbent and the record carries no schedule: there is nothing to verify "
            "and nothing to corroborate, so the record is inconsistent rather than the claim refuted."
            % candidate.status
        )
    elif candidate.status == "INFEASIBLE_PROVEN":
        corroboration = corroborate(parameters, certificates, candidate.status)
        verdict_code = corroboration["verdict"]
        reason_class = corroboration["reason_class"]
        notes.append(corroboration["note"])
        if verdict_code == "FAIL":
            # The enumeration produced a witness: hand it to the ordinary checker rather than trusting the
            # search that found it.
            witness = dict(document)
            witness["status"] = "FEASIBLE_NOT_PROVEN"
            witness["schedule"] = corroboration["corroboration"]["enumeration"]["feasible_example"]
            for incumbent_only in (
                "best_bound",
                "gap_absolute",
                "gap_relative",
                "gap_kind_used",
                "copt_reported_gap",
                "objective_value",
                "has_incumbent",
            ):
                witness.pop(incumbent_only, None)
                        # D-038 ruling 1: the witness is synthetic, so it is judged as an argument, not as an external
            # record. The submission contract is enforced where records enter from outside; here the checker is
            # reasoning with its own construction, and `has_incumbent` is not part of that argument.
            witness_verdict = check(spec, witness, require_contract=False)
            corroboration["corroboration"]["witness_verdict"] = witness_verdict["verdict"]
            witness_accepted = not witness_verdict["failures"]
            corroboration["corroboration"]["witness_accepted"] = witness_accepted
            notes.append(
                "The infeasibility claim was challenged by a witness; the witness was judged by the ordinary "
                "checker and returned %s." % witness_verdict["verdict"]
            )
            if not witness_accepted:
                # A refutation stands only on an admissible witness. The search's option model is deliberately
                # wider than the rules it mirrors (it does not re-derive B/C/E itself), so a witness it produces
                # can break a rule the search never encoded. One that fails the ordinary checker refutes
                # nothing: the honest outcome is that the assertion was not corroborated *and* the refutation
                # was not established either.
                verdict_code = "INFEASIBILITY_ASSERTED_UNPROVEN"
                reason_class = REASON_CLASSES[verdict_code]
                corroboration["verdict"] = verdict_code
                corroboration["reason_class"] = reason_class
                notes.append(
                    "The witness was REJECTED by the ordinary checker (%s), so it is not a counterexample and "
                    "the refutation is not established. The search admits options the rules reject; the claim "
                    "stays an assertion, neither corroborated nor refuted (A-6)."
                    % witness_verdict["verdict"]
                )
    elif candidate.status == "TIME_LIMIT_NO_SOLUTION":
        verdict_code = "TIMEOUT_NO_INCUMBENT"
        reason_class = REASON_CLASSES[verdict_code]
        notes.append("A time limit bounds the search, not the feasible set: this is not infeasibility.")
    else:
        verdict_code = "TIMEOUT_NO_INCUMBENT"
        reason_class = REASON_CLASSES[verdict_code]
        notes.append(
            "No incumbent and no proven infeasibility: the result carries no technical cause worth "
            "verifying (%r)." % (candidate.raw.get("cause") or candidate.status,)
        )

    if verdict_code != "FAIL" and malformed:
        # An inconsistent record cannot be accepted, whatever the claim's arithmetic says.
        verdict_code = "RECORD_MALFORMED"
        reason_class = REASON_CLASSES[verdict_code]
        notes.append("The record is internally inconsistent; the claim itself is neither proven nor refuted.")

    verdict = _blank_verdict(verdict_code, spec, document)
    verdict["reason_class"] = reason_class
    verdict["checks_run"] = list(result.checks_run)
    verdict["checks_unchecked"] = list(result.checks_unchecked)
    verdict["malformed"] = _finding_dicts(malformed)
    verdict["failures"] = _finding_dicts(result.blocking())
    verdict["advisories"] = _finding_dicts(
        [finding for finding in result.findings if finding.severity == "advisory"]
    )
    verdict["certificates"] = certificates
    if corroboration is not None:
        verdict["binding_constraints"] = corroboration["corroboration"]["binding_constraints"]
        verdict["corroboration"] = corroboration["corroboration"]
    verdict["notes"] = notes + list(result.notes)
    verdict["statutory_deadlines"] = checker.statutory_summary()
    return verdict


def check_files(spec_path: str, candidate_path: str) -> Dict:
    """Convenience wrapper for the two-document interface; both paths are read, nothing else is consulted."""
    spec = load_json(spec_path)
    candidate = load_json(candidate_path)
    verdict = check(spec, candidate)
    verdict["input"]["spec_path"] = spec_path
    verdict["input"]["candidate_path"] = candidate_path
    return verdict
"""Application-specific quality evaluation with verified-result safeguards."""
from dataclasses import dataclass
from datetime import datetime
import math

from database.models import (
    ApplicationSpecification,
    AshBatch,
    LaboratoryResult,
    QualityEvaluation,
    SpecificationRequirement,
)
from database.operations import get_results_for_batch, save_evaluation
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class ParameterOutcome:
    requirement_id: int | None
    result_id: int | None
    parameter_name: str
    measured_value: float | None
    measurement_unit: str
    status: str
    explanation: str
    required_limit: str = ""
    weight: float = 1.0
    is_required: bool = True


@dataclass(frozen=True)
class EvaluationReport:
    status: str
    explanation: str
    parameters: tuple[ParameterOutcome, ...]
    evaluated_at: datetime
    matching_score: float | None = None
    score_coverage: float = 0.0
    score_explanation: str = ""


def _result_order(result: LaboratoryResult) -> tuple[datetime, int]:
    return (datetime.combine(result.test_date, datetime.min.time()), result.id)


def _matches_parameter(left: str, right: str) -> bool:
    return " ".join(left.split()).casefold() == " ".join(right.split()).casefold()


def _meets_requirement(value: float, requirement: SpecificationRequirement) -> bool:
    operator = requirement.comparison_operator
    if operator == "between":
        return requirement.minimum_value <= value <= requirement.maximum_value
    if operator == "max":
        return value <= requirement.maximum_value
    if operator == "min":
        return value >= requirement.minimum_value
    if operator == "equals":
        return math.isclose(value, requirement.minimum_value, rel_tol=1e-9, abs_tol=1e-12)
    raise ValueError(f"Unsupported specification comparison operator: {operator}")


def _limit_description(requirement: SpecificationRequirement) -> str:
    operator = requirement.comparison_operator
    if operator == "between":
        return f"{requirement.minimum_value:g} to {requirement.maximum_value:g} {requirement.measurement_unit}"
    if operator == "max":
        return f"<= {requirement.maximum_value:g} {requirement.measurement_unit}"
    if operator == "min":
        return f">= {requirement.minimum_value:g} {requirement.measurement_unit}"
    return f"= {requirement.minimum_value:g} {requirement.measurement_unit}"


def evaluate_quality(
    *,
    requirements: list[SpecificationRequirement],
    results: list[LaboratoryResult],
    on_hold: bool = False,
    processing_recommended_on_failure: bool = False,
) -> EvaluationReport:
    evaluated_at = datetime.now()
    required = [requirement for requirement in requirements if requirement.is_required]
    if not required:
        return EvaluationReport(
            status="Further testing required",
            explanation=(
                "No required quality parameters are configured for this application "
                "specification; suitability cannot be determined."
            ),
            parameters=(),
            evaluated_at=evaluated_at,
            matching_score=None,
            score_coverage=0.0,
            score_explanation="No required parameters are configured; a score cannot be calculated.",
        )

    outcomes: list[ParameterOutcome] = []
    for requirement in required:
        parameter_results = [
            result for result in results if _matches_parameter(result.parameter_name, requirement.parameter_name)
        ]
        matching_unit = [
            result
            for result in parameter_results
            if result.measurement_unit.strip().casefold()
            == requirement.measurement_unit.strip().casefold()
        ]
        verified = [
            result for result in matching_unit if result.verification_status == "Verified"
        ]
        if verified:
            result = max(verified, key=_result_order)
            passes = _meets_requirement(result.measured_value, requirement)
            status = "Passed" if passes else "Failed"
            measured = f"{result.measured_value:g} {result.measurement_unit}"
            limit = _limit_description(requirement)
            explanation = (
                f"Verified result {measured} meets the configured limit {limit}."
                if passes
                else f"Verified result {measured} does not meet the configured limit {limit}."
            )
            outcomes.append(
                ParameterOutcome(
                    requirement.id,
                    result.id,
                    requirement.parameter_name,
                    result.measured_value,
                    result.measurement_unit,
                    status,
                    explanation,
                    _limit_description(requirement),
                    float(requirement.weight),
                )
            )
        elif any(result.verification_status == "Pending" for result in matching_unit):
            outcomes.append(
                ParameterOutcome(
                    requirement.id,
                    None,
                    requirement.parameter_name,
                    None,
                    requirement.measurement_unit,
                    "Unverified",
                    "A result exists in the required unit, but it has not been verified.",
                    _limit_description(requirement),
                    float(requirement.weight),
                )
            )
        elif any(result.verification_status == "Rejected" for result in matching_unit):
            outcomes.append(
                ParameterOutcome(
                    requirement.id,
                    None,
                    requirement.parameter_name,
                    None,
                    requirement.measurement_unit,
                    "Rejected",
                    "Available result(s) in the required unit were rejected; a valid retest is needed.",
                    _limit_description(requirement),
                    float(requirement.weight),
                )
            )
        elif parameter_results:
            outcomes.append(
                ParameterOutcome(
                    requirement.id,
                    None,
                    requirement.parameter_name,
                    None,
                    requirement.measurement_unit,
                    "Unit mismatch",
                    "Results exist, but none use the specification's required measurement unit.",
                    _limit_description(requirement),
                    float(requirement.weight),
                )
            )
        else:
            outcomes.append(
                ParameterOutcome(
                    requirement.id,
                    None,
                    requirement.parameter_name,
                    None,
                    requirement.measurement_unit,
                    "Missing",
                    "No result is available for this required parameter.",
                    _limit_description(requirement),
                    float(requirement.weight),
                )
            )

    failed = [outcome for outcome in outcomes if outcome.status == "Failed"]
    missing = [outcome for outcome in outcomes if outcome.status == "Missing"]
    needs_follow_up = [
        outcome
        for outcome in outcomes
        if outcome.status in {"Unverified", "Rejected", "Unit mismatch"}
    ]

    if on_hold:
        status = "On hold"
        explanation = "This batch is on a quality hold; no application suitability decision is issued."
    elif failed and processing_recommended_on_failure:
        status = "Requires processing"
        explanation = (
            f"{len(failed)} verified required parameter(s) fail the configured limits; "
            "the selected specification is explicitly configured to recommend processing."
        )
    elif failed:
        status = "Does not meet specified requirements"
        explanation = (
            f"{len(failed)} verified required parameter(s) fail the configured limits."
        )
    elif needs_follow_up:
        status = "Further testing required"
        explanation = (
            f"{len(needs_follow_up)} required parameter(s) need verification, a valid unit, "
            "or a retest. Unverified results are not used to approve suitability."
        )
    elif missing and not results:
        status = "Pending testing"
        explanation = f"No laboratory results have been recorded; {len(missing)} required parameter(s) are missing."
    elif missing:
        status = "Testing incomplete"
        explanation = f"{len(missing)} required parameter(s) have no result and must be tested."
    else:
        status = "Suitable for specified application"
        explanation = (
            "Every configured required parameter has a verified result in the required unit "
            "and meets its application-specific limit. This is not a universal standards certification."
        )

    if status in {"Does not meet specified requirements", "Requires processing"} and missing:
        explanation += f" {len(missing)} additional required parameter(s) are also missing."
    known = [outcome for outcome in outcomes if outcome.status in {"Passed", "Failed"}]
    valid_weight = sum(outcome.weight for outcome in known)
    total_weight = sum(float(requirement.weight) for requirement in required)
    passed_weight = sum(outcome.weight for outcome in known if outcome.status == "Passed")
    matching_score = (passed_weight / valid_weight * 100) if valid_weight else None
    score_coverage = (valid_weight / total_weight * 100) if total_weight else 0.0
    if matching_score is None:
        score_explanation = (
            "No required parameter has a valid verified result, so no numerical score is shown."
        )
    else:
        score_explanation = (
            f"Weighted score = passed verified weight {passed_weight:g} / valid verified weight "
            f"{valid_weight:g} × 100 = {matching_score:.1f}%. Verified weight covers "
            f"{score_coverage:.1f}% of all required weight ({total_weight:g}). Missing, unverified, "
            "rejected, and unit-mismatched parameters do not enter the score. The score never "
            "overrides the suitability decision."
        )
    return EvaluationReport(
        status, explanation, tuple(outcomes), evaluated_at,
        matching_score, score_coverage, score_explanation,
    )


def evaluate_batch(
    session: Session,
    *,
    batch: AshBatch,
    specification: ApplicationSpecification,
) -> QualityEvaluation:
    requirements = [requirement for requirement in specification.requirements if requirement.is_required]
    results = get_results_for_batch(session, batch.batch_id)
    report = evaluate_quality(
        requirements=requirements,
        results=results,
        on_hold=batch.on_hold,
        processing_recommended_on_failure=specification.processing_recommended_on_failure,
    )
    return save_evaluation(
        session,
        batch=batch,
        specification=specification,
        report=report,
    )

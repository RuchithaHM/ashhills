"""Validated database operations used by the Streamlit pages and tests."""
import math
import uuid
from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from database.models import (
    ApplicationSpecification,
    AshBatch,
    AshSample,
    BatchHistory,
    EvaluationParameter,
    LaboratoryResult,
    QualityEvaluation,
    SpecificationRequirement,
)
from database.marketplace_models import MarketplaceListing, MarketplaceNotification, MarketplaceUser


def _required_text(value: str, label: str, maximum: int = 200) -> str:
    normalized = (value or "").strip()
    if not normalized:
        raise ValueError(f"{label} is required.")
    if len(normalized) > maximum:
        raise ValueError(f"{label} must be {maximum} characters or fewer.")
    return normalized


def _optional_text(value: str | None, label: str, maximum: int = 2000) -> str:
    normalized = (value or "").strip()
    if len(normalized) > maximum:
        raise ValueError(f"{label} must be {maximum} characters or fewer.")
    return normalized


def _generate_id(prefix: str, when: date) -> str:
    return f"{prefix}-{when:%Y%m%d}-{uuid.uuid4().hex[:12].upper()}"


def _record_history(session: Session, batch: AshBatch, event_type: str, summary: str) -> None:
    session.add(BatchHistory(batch_pk=batch.id, event_type=event_type, summary=summary))


def register_batch(
    session: Session,
    *,
    power_plant: str,
    ash_type: str,
    quantity_tonnes: float | None,
    production_date: date,
    description: str = "",
    supplier_id: int | None = None,
) -> AshBatch:
    plant = _required_text(power_plant, "Power plant")
    kind = _required_text(ash_type, "Ash type")
    if quantity_tonnes is None:
        raise ValueError("Quantity is required.")
    try:
        quantity = float(quantity_tonnes)
    except (TypeError, ValueError) as exc:
        raise ValueError("Quantity must be a valid number of tonnes.") from exc
    if not math.isfinite(quantity) or quantity <= 0:
        raise ValueError("Quantity must be a finite value greater than zero tonnes.")
    if production_date > date.today():
        raise ValueError("Production date cannot be in the future.")
    owner = None
    if supplier_id is not None:
        owner = session.get(MarketplaceUser, supplier_id)
        if not owner or owner.role != "Supplier":
            raise ValueError("Batch owner must be a valid supplier account.")

    batch = AshBatch(
        batch_id=_generate_id("ASH", date.today()),
        power_plant=plant,
        ash_type=kind,
        quantity_tonnes=quantity,
        production_date=production_date,
        supplier_id=owner.id if owner else None,
        description=_optional_text(description, "Batch description"),
    )
    try:
        session.add(batch)
        session.flush()
        _record_history(
            session,
            batch,
            "batch_registered",
            f"Batch registered at {batch.registered_at:%Y-%m-%d %H:%M}.",
        )
        if owner:
            session.add(MarketplaceNotification(user_id=owner.id,
                event_type="Ash batch registered", message=f"Batch {batch.batch_id} was registered under your supplier account."))
        session.commit()
        session.refresh(batch)
        return batch
    except IntegrityError as exc:
        session.rollback()
        if "ash_batches.batch_id" in str(exc.orig):
            raise ValueError("A batch with this ID already exists. Please submit again.") from exc
        raise
    except Exception:
        session.rollback()
        raise


def register_sample(
    session: Session,
    *,
    batch_id: str,
    collection_date: date,
    sampling_method: str,
    collector: str,
    laboratory: str,
    remarks: str = "",
) -> AshSample:
    normalized_batch_id = (batch_id or "").strip().upper()
    batch = session.scalar(select(AshBatch).where(AshBatch.batch_id == normalized_batch_id))
    if batch is None:
        raise ValueError(f"No ash batch was found for ID {normalized_batch_id or '(blank)'}.")
    if collection_date < batch.production_date:
        raise ValueError("Sample collection date cannot be before the batch production date.")
    if collection_date > date.today():
        raise ValueError("Sample collection date cannot be in the future.")

    sample = AshSample(
        sample_id=_generate_id("SMP", date.today()),
        batch_pk=batch.id,
        collection_date=collection_date,
        sampling_method=_required_text(sampling_method, "Sampling method"),
        collector=_required_text(collector, "Sample collector"),
        laboratory=_required_text(laboratory, "Assigned laboratory"),
        remarks=_optional_text(remarks, "Sample remarks"),
    )
    try:
        session.add(sample)
        session.flush()
        _record_history(
            session,
            batch,
            "sample_collected",
            f"Sample {sample.sample_id} collected on {collection_date:%Y-%m-%d}.",
        )
        session.commit()
        session.refresh(sample)
        return sample
    except IntegrityError as exc:
        session.rollback()
        if "ash_samples.sample_id" in str(exc.orig):
            raise ValueError("A sample with this ID already exists. Please submit again.") from exc
        raise
    except Exception:
        session.rollback()
        raise


def record_laboratory_result(
    session: Session,
    *,
    sample_id: str,
    parameter_name: str,
    measured_value: float | None,
    measurement_unit: str,
    test_date: date,
    laboratory: str,
    test_method: str = "",
    report_reference: str = "",
) -> LaboratoryResult:
    normalized_sample_id = (sample_id or "").strip().upper()
    sample = session.scalar(
        select(AshSample)
        .options(joinedload(AshSample.batch))
        .where(AshSample.sample_id == normalized_sample_id)
    )
    if sample is None:
        raise ValueError(f"No sample was found for ID {normalized_sample_id or '(blank)'}.")
    if test_date < sample.collection_date:
        raise ValueError("Test date cannot be before the sample collection date.")
    if test_date > date.today():
        raise ValueError("Test date cannot be in the future.")

    if measured_value is None:
        raise ValueError("Measured value is required.")
    try:
        measured = float(measured_value)
    except (TypeError, ValueError) as exc:
        raise ValueError("Measured value must be a valid number.") from exc
    if not math.isfinite(measured):
        raise ValueError("Measured value must be a finite number.")
    result = LaboratoryResult(
        sample_pk=sample.id,
        parameter_name=_required_text(parameter_name, "Parameter name"),
        measured_value=measured,
        measurement_unit=_required_text(measurement_unit, "Measurement unit", maximum=80),
        test_date=test_date,
        laboratory=_required_text(laboratory, "Testing laboratory"),
        test_method=_optional_text(test_method, "Test method", maximum=250),
        report_reference=_optional_text(report_reference, "Report reference", maximum=250),
        verification_status="Pending",
    )
    try:
        session.add(result)
        session.flush()
        _record_history(
            session,
            sample.batch,
            "test_result_entered",
            f"{result.parameter_name} result recorded for sample {sample.sample_id}; verification pending.",
        )
        suppliers = session.scalars(select(MarketplaceListing.supplier_id).where(
            MarketplaceListing.batch_pk == sample.batch_pk).distinct()).all()
        if sample.batch.supplier_id:
            suppliers = set(suppliers) | {sample.batch.supplier_id}
        for supplier_id in suppliers:
            session.add(MarketplaceNotification(user_id=supplier_id,
                event_type="Quality testing pending",
                message=f"A laboratory result for batch {sample.batch.batch_id} is awaiting verification."))
        session.commit()
        session.refresh(result)
        return result
    except Exception:
        session.rollback()
        raise


def update_result_verification(
    session: Session,
    *,
    result_id: int,
    verification_status: str,
    reviewer: str,
) -> LaboratoryResult:
    if verification_status not in {"Pending", "Verified", "Rejected"}:
        raise ValueError("Verification status must be Pending, Verified, or Rejected.")
    reviewer_name = _required_text(reviewer, "Reviewer name")
    result = session.scalar(
        select(LaboratoryResult)
        .options(joinedload(LaboratoryResult.sample).joinedload(AshSample.batch))
        .where(LaboratoryResult.id == result_id)
    )
    if result is None:
        raise ValueError("The selected laboratory result no longer exists.")
    try:
        result.verification_status = verification_status
        result.verified_by = reviewer_name
        result.verified_at = datetime.now()
        _record_history(
            session,
            result.sample.batch,
            "result_verification_updated",
            f"{result.parameter_name} on sample {result.sample.sample_id} received a "
            f"{verification_status.lower()} verification decision.",
        )
        suppliers = session.scalars(select(MarketplaceListing.supplier_id).where(
            MarketplaceListing.batch_pk == result.sample.batch_pk).distinct()).all()
        if result.sample.batch.supplier_id:
            suppliers = set(suppliers) | {result.sample.batch.supplier_id}
        for supplier_id in suppliers:
            session.add(MarketplaceNotification(user_id=supplier_id,
                event_type="Quality verification completed",
                message=f"{result.parameter_name} for batch {result.sample.batch.batch_id} was marked {verification_status.lower()}."))
        session.commit()
        session.refresh(result)
        return result
    except Exception:
        session.rollback()
        raise


def create_specification(
    session: Session,
    *,
    application_name: str,
    specification_name: str,
    buyer_name: str = "",
    industry_type: str = "",
    description: str = "",
    reference: str = "",
    additional_conditions: str = "",
    processing_recommended_on_failure: bool = False,
) -> ApplicationSpecification:
    specification = ApplicationSpecification(
        application_name=_required_text(application_name, "Application name"),
        buyer_name=_optional_text(buyer_name, "Buyer name"),
        industry_type=_optional_text(industry_type, "Industry type", maximum=150),
        specification_name=_required_text(specification_name, "Specification name"),
        reference=_optional_text(reference, "Specification reference", maximum=500),
        description=_optional_text(description, "Specification description"),
        additional_conditions=_optional_text(additional_conditions, "Additional conditions"),
        processing_recommended_on_failure=processing_recommended_on_failure,
    )
    session.add(specification)
    try:
        session.commit()
        session.refresh(specification)
        return specification
    except Exception:
        session.rollback()
        raise


def add_specification_requirement(
    session: Session,
    *,
    specification_id: int,
    parameter_name: str,
    measurement_unit: str,
    comparison_operator: str,
    minimum_value: float | None = None,
    maximum_value: float | None = None,
    is_required: bool = True,
    weight: float = 1.0,
    required_verification_status: str = "Verified",
) -> SpecificationRequirement:
    parameter = _required_text(parameter_name, "Parameter name")
    unit = _required_text(measurement_unit, "Measurement unit", maximum=80)
    if comparison_operator not in {"between", "max", "min", "equals"}:
        raise ValueError("Choose a supported comparison operator.")
    if comparison_operator == "between":
        if minimum_value is None or maximum_value is None:
            raise ValueError("A minimum and maximum are required for a range.")
        if minimum_value > maximum_value:
            raise ValueError("The minimum value cannot exceed the maximum value.")
    elif comparison_operator == "max":
        if maximum_value is None:
            raise ValueError("A maximum value is required.")
        minimum_value = None
    elif comparison_operator in {"min", "equals"}:
        if minimum_value is None:
            raise ValueError("A required comparison value is missing.")
        maximum_value = None

    values = [value for value in (minimum_value, maximum_value) if value is not None]
    if any(not math.isfinite(float(value)) for value in values):
        raise ValueError("Specification limits must be finite numbers.")
    try:
        normalized_weight = float(weight)
    except (TypeError, ValueError) as exc:
        raise ValueError("Requirement weight must be a finite number greater than zero.") from exc
    if not math.isfinite(normalized_weight) or normalized_weight <= 0:
        raise ValueError("Requirement weight must be a finite number greater than zero.")
    if required_verification_status != "Verified":
        raise ValueError("Application suitability requires verified laboratory results.")
    specification = session.get(ApplicationSpecification, specification_id)
    if specification is None:
        raise ValueError("The selected application specification no longer exists.")
    existing_names = {
        row[0].strip().casefold()
        for row in session.execute(
            select(SpecificationRequirement.parameter_name).where(
                SpecificationRequirement.specification_id == specification_id
            )
        )
    }
    if parameter.casefold() in existing_names:
        raise ValueError("This parameter already has a requirement in the selected specification.")

    requirement = SpecificationRequirement(
        specification_id=specification_id,
        parameter_name=parameter,
        measurement_unit=unit,
        comparison_operator=comparison_operator,
        minimum_value=float(minimum_value) if minimum_value is not None else None,
        maximum_value=float(maximum_value) if maximum_value is not None else None,
        is_required=is_required,
        weight=normalized_weight,
        required_verification_status=required_verification_status,
    )
    session.add(requirement)
    try:
        session.commit()
        session.refresh(requirement)
        return requirement
    except IntegrityError as exc:
        session.rollback()
        if "uq_spec_parameter" in str(exc.orig):
            raise ValueError("This parameter already has a requirement in the selected specification.") from exc
        raise
    except Exception:
        session.rollback()
        raise


def set_specification_active(session: Session, specification_id: int, is_active: bool) -> None:
    specification = session.get(ApplicationSpecification, specification_id)
    if specification is None:
        raise ValueError("The selected application specification no longer exists.")
    specification.is_active = bool(is_active)
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise


def set_batch_hold(session: Session, batch_id: str, on_hold: bool) -> AshBatch:
    batch = get_batch_by_id(session, batch_id)
    if batch is None:
        raise ValueError(f"No ash batch was found for ID {(batch_id or '').strip().upper() or '(blank)'}.")
    if batch.on_hold == bool(on_hold):
        return batch
    try:
        batch.on_hold = bool(on_hold)
        state = "placed on quality hold" if on_hold else "released from quality hold"
        _record_history(session, batch, "hold_status_changed", f"Batch {state}.")
        session.commit()
        session.refresh(batch)
        return batch
    except Exception:
        session.rollback()
        raise


def record_processing_event(
    session: Session,
    *,
    batch_id: str,
    processed_at: date,
    description: str,
) -> BatchHistory:
    batch = get_batch_by_id(session, batch_id)
    if batch is None:
        raise ValueError(f"No ash batch was found for ID {(batch_id or '').strip().upper() or '(blank)'}.")
    if processed_at < batch.production_date or processed_at > date.today():
        raise ValueError("Processing date must be on or after production and cannot be in the future.")
    event = BatchHistory(
        batch_pk=batch.id,
        event_type="processing",
        summary=_required_text(description, "Processing description", maximum=2000),
        occurred_at=datetime.combine(processed_at, datetime.min.time()),
    )
    try:
        session.add(event)
        session.commit()
        session.refresh(event)
        return event
    except Exception:
        session.rollback()
        raise


def get_batch_by_id(session: Session, batch_id: str) -> AshBatch | None:
    normalized = (batch_id or "").strip().upper()
    if not normalized:
        return None
    return session.scalar(select(AshBatch).where(AshBatch.batch_id == normalized))


def get_all_batches(session: Session) -> list[AshBatch]:
    return list(
        session.scalars(select(AshBatch).order_by(AshBatch.registered_at.desc())).all()
    )


def get_all_samples(session: Session) -> list[AshSample]:
    return list(
        session.scalars(
            select(AshSample)
            .options(joinedload(AshSample.batch))
            .order_by(AshSample.created_at.desc())
        ).all()
    )


def get_samples_for_batch(session: Session, batch_pk: int) -> list[AshSample]:
    return list(
        session.scalars(
            select(AshSample)
            .where(AshSample.batch_pk == batch_pk)
            .order_by(AshSample.collection_date, AshSample.id)
        ).all()
    )


def get_results_for_batch(session: Session, batch_id: str) -> list[LaboratoryResult]:
    normalized = (batch_id or "").strip().upper()
    return list(
        session.scalars(
            select(LaboratoryResult)
            .join(AshSample)
            .join(AshBatch, AshSample.batch_pk == AshBatch.id)
            .options(joinedload(LaboratoryResult.sample))
            .where(AshBatch.batch_id == normalized)
            .order_by(LaboratoryResult.test_date, LaboratoryResult.id)
        ).all()
    )


def get_all_results(session: Session) -> list[LaboratoryResult]:
    return list(
        session.scalars(
            select(LaboratoryResult)
            .options(joinedload(LaboratoryResult.sample).joinedload(AshSample.batch))
            .order_by(LaboratoryResult.created_at.desc())
        ).all()
    )


def get_specifications(session: Session, *, active_only: bool = False) -> list[ApplicationSpecification]:
    query = select(ApplicationSpecification).options(
        joinedload(ApplicationSpecification.requirements)
    )
    if active_only:
        query = query.where(ApplicationSpecification.is_active.is_(True))
    return list(
        session.scalars(query.order_by(ApplicationSpecification.application_name)).unique().all()
    )


def get_requirements(session: Session, specification_id: int) -> list[SpecificationRequirement]:
    return list(
        session.scalars(
            select(SpecificationRequirement)
            .where(SpecificationRequirement.specification_id == specification_id)
            .order_by(SpecificationRequirement.parameter_name)
        ).all()
    )


def get_batch_history(session: Session, batch_pk: int) -> list[BatchHistory]:
    return list(
        session.scalars(
            select(BatchHistory)
            .where(BatchHistory.batch_pk == batch_pk)
            .order_by(BatchHistory.occurred_at, BatchHistory.id)
        ).all()
    )


def get_batch_evaluations(session: Session, batch_pk: int) -> list[QualityEvaluation]:
    return list(
        session.scalars(
            select(QualityEvaluation)
            .options(
                joinedload(QualityEvaluation.specification),
                joinedload(QualityEvaluation.parameters),
            )
            .where(QualityEvaluation.batch_pk == batch_pk)
            .order_by(QualityEvaluation.evaluated_at.desc(), QualityEvaluation.id.desc())
        ).unique().all()
    )


def get_dashboard_counts(session: Session) -> dict[str, int]:
    batches = session.scalar(select(func.count(AshBatch.id))) or 0
    samples = session.scalar(select(func.count(AshSample.id))) or 0
    tests = session.scalar(select(func.count(LaboratoryResult.id))) or 0
    pending_tests = session.scalar(
        select(func.count(LaboratoryResult.id)).where(
            LaboratoryResult.verification_status == "Pending"
        )
    ) or 0
    awaiting_verification = session.scalar(
        select(func.count(func.distinct(AshSample.batch_pk)))
        .select_from(LaboratoryResult)
        .join(AshSample)
        .where(LaboratoryResult.verification_status == "Pending")
    ) or 0
    return {
        "batches": int(batches),
        "samples": int(samples),
        "tests": int(tests),
        "pending_tests": int(pending_tests),
        "awaiting_verification": int(awaiting_verification),
    }


def save_evaluation(
    session: Session,
    *,
    batch: AshBatch,
    specification: ApplicationSpecification,
    report,
) -> QualityEvaluation:
    evaluation = QualityEvaluation(
        batch_pk=batch.id,
        specification_id=specification.id,
        application_name_snapshot=specification.application_name,
        specification_name_snapshot=specification.specification_name,
        buyer_name_snapshot=specification.buyer_name,
        status=report.status,
        explanation=report.explanation,
        matching_score=report.matching_score,
        score_coverage=report.score_coverage,
        score_explanation=report.score_explanation,
    )
    try:
        session.add(evaluation)
        session.flush()
        for item in report.parameters:
            session.add(
                EvaluationParameter(
                    evaluation_id=evaluation.id,
                    requirement_id=item.requirement_id,
                    result_id=item.result_id,
                    parameter_name=item.parameter_name,
                    measured_value=item.measured_value,
                    measurement_unit=item.measurement_unit,
                    required_limit=item.required_limit,
                    status=item.status,
                    weight=item.weight,
                    is_required=item.is_required,
                    explanation=item.explanation,
                )
            )
        _record_history(
            session,
            batch,
            "quality_evaluated",
            f"Evaluated for {specification.application_name} / {specification.specification_name}: {report.status}.",
        )
        session.commit()
        return session.scalar(
            select(QualityEvaluation)
            .options(joinedload(QualityEvaluation.parameters))
            .where(QualityEvaluation.id == evaluation.id)
        )
    except Exception:
        session.rollback()
        raise


def count_batches_meeting_specification(
    session: Session, specification_id: int
) -> int:
    evaluations = session.scalars(
        select(QualityEvaluation)
        .where(QualityEvaluation.specification_id == specification_id)
        .order_by(QualityEvaluation.evaluated_at.desc(), QualityEvaluation.id.desc())
    ).all()
    latest_by_batch: dict[int, str] = {}
    for evaluation in evaluations:
        latest_by_batch.setdefault(evaluation.batch_pk, evaluation.status)
    return sum(status == "Suitable for specified application" for status in latest_by_batch.values())


def count_batches_requiring_testing(session: Session, specification_id: int) -> int:
    evaluations = session.scalars(
        select(QualityEvaluation)
        .where(QualityEvaluation.specification_id == specification_id)
        .order_by(QualityEvaluation.evaluated_at.desc(), QualityEvaluation.id.desc())
    ).all()
    latest_by_batch: dict[int, str] = {}
    for evaluation in evaluations:
        latest_by_batch.setdefault(evaluation.batch_pk, evaluation.status)
    statuses = {"Pending testing", "Testing incomplete", "Further testing required"}
    registered_batches = session.scalars(select(AshBatch.id)).all()
    return sum(
        latest_by_batch.get(batch_pk, "Pending testing") in statuses
        for batch_pk in registered_batches
    )

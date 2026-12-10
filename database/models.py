"""SQLAlchemy models for ash batches, testing, specifications, and traceability."""
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.connection import Base


class AshBatch(Base):
    __tablename__ = "ash_batches"
    __table_args__ = (CheckConstraint("quantity_tonnes > 0", name="ck_batch_positive_quantity"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    batch_id: Mapped[str] = mapped_column(String(40), unique=True, index=True, nullable=False)
    power_plant: Mapped[str] = mapped_column(String(200), nullable=False)
    ash_type: Mapped[str] = mapped_column(String(100), nullable=False)
    quantity_tonnes: Mapped[float] = mapped_column(Float, nullable=False)
    production_date: Mapped[date] = mapped_column(Date, nullable=False)
    supplier_id: Mapped[int | None] = mapped_column(
        ForeignKey("marketplace_users.id", ondelete="RESTRICT"), index=True
    )
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    registered_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    on_hold: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    samples: Mapped[list["AshSample"]] = relationship(
        back_populates="batch", cascade="all, delete-orphan"
    )
    history: Mapped[list["BatchHistory"]] = relationship(
        back_populates="batch",
        cascade="all, delete-orphan",
        order_by="BatchHistory.occurred_at",
    )
    evaluations: Mapped[list["QualityEvaluation"]] = relationship(back_populates="batch")


class AshSample(Base):
    __tablename__ = "ash_samples"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sample_id: Mapped[str] = mapped_column(String(40), unique=True, index=True, nullable=False)
    batch_pk: Mapped[int] = mapped_column(
        ForeignKey("ash_batches.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    collection_date: Mapped[date] = mapped_column(Date, nullable=False)
    sampling_method: Mapped[str] = mapped_column(String(200), nullable=False)
    collector: Mapped[str] = mapped_column(String(200), nullable=False)
    laboratory: Mapped[str] = mapped_column(String(200), nullable=False)
    remarks: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)

    batch: Mapped[AshBatch] = relationship(back_populates="samples")
    results: Mapped[list["LaboratoryResult"]] = relationship(
        back_populates="sample", cascade="all, delete-orphan"
    )


class LaboratoryResult(Base):
    __tablename__ = "laboratory_results"
    __table_args__ = (
        CheckConstraint(
            "verification_status IN ('Pending', 'Verified', 'Rejected')",
            name="ck_result_verification_status",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sample_pk: Mapped[int] = mapped_column(
        ForeignKey("ash_samples.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    parameter_name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    measured_value: Mapped[float] = mapped_column(Float, nullable=False)
    measurement_unit: Mapped[str] = mapped_column(String(80), nullable=False)
    test_date: Mapped[date] = mapped_column(Date, nullable=False)
    laboratory: Mapped[str] = mapped_column(String(200), nullable=False)
    test_method: Mapped[str] = mapped_column(String(250), default="", nullable=False)
    report_reference: Mapped[str] = mapped_column(String(250), default="", nullable=False)
    verification_status: Mapped[str] = mapped_column(
        String(20), default="Pending", nullable=False
    )
    verified_by: Mapped[str | None] = mapped_column(String(200))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)

    sample: Mapped[AshSample] = relationship(back_populates="results")
    evaluations: Mapped[list["EvaluationParameter"]] = relationship(back_populates="result")


class ApplicationSpecification(Base):
    __tablename__ = "application_specifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    application_name: Mapped[str] = mapped_column(String(200), nullable=False)
    buyer_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    industry_type: Mapped[str] = mapped_column(String(150), default="", nullable=False)
    specification_name: Mapped[str] = mapped_column(String(200), nullable=False)
    reference: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    additional_conditions: Mapped[str] = mapped_column(Text, default="", nullable=False)
    processing_recommended_on_failure: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)

    requirements: Mapped[list["SpecificationRequirement"]] = relationship(
        back_populates="specification", cascade="all, delete-orphan"
    )
    evaluations: Mapped[list["QualityEvaluation"]] = relationship(back_populates="specification")


class SpecificationRequirement(Base):
    __tablename__ = "specification_requirements"
    __table_args__ = (
        UniqueConstraint("specification_id", "parameter_name", name="uq_spec_parameter"),
        CheckConstraint(
            "comparison_operator IN ('between', 'max', 'min', 'equals')",
            name="ck_requirement_operator",
        ),
        CheckConstraint("weight > 0", name="ck_requirement_positive_weight"),
        CheckConstraint("required_verification_status = 'Verified'", name="ck_requirement_verification_status"),
        CheckConstraint(
            "(comparison_operator = 'between' AND minimum_value IS NOT NULL "
            "AND maximum_value IS NOT NULL AND minimum_value <= maximum_value) OR "
            "(comparison_operator = 'max' AND minimum_value IS NULL "
            "AND maximum_value IS NOT NULL) OR "
            "(comparison_operator IN ('min', 'equals') AND minimum_value IS NOT NULL "
            "AND maximum_value IS NULL)",
            name="ck_requirement_limit_values",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    specification_id: Mapped[int] = mapped_column(
        ForeignKey("application_specifications.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    parameter_name: Mapped[str] = mapped_column(String(200), nullable=False)
    measurement_unit: Mapped[str] = mapped_column(String(80), nullable=False)
    comparison_operator: Mapped[str] = mapped_column(String(20), nullable=False)
    minimum_value: Mapped[float | None] = mapped_column(Float)
    maximum_value: Mapped[float | None] = mapped_column(Float)
    is_required: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    weight: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    required_verification_status: Mapped[str] = mapped_column(String(20), default="Verified", nullable=False)

    specification: Mapped[ApplicationSpecification] = relationship(back_populates="requirements")
    evaluations: Mapped[list["EvaluationParameter"]] = relationship(back_populates="requirement")


class QualityEvaluation(Base):
    __tablename__ = "quality_evaluations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    batch_pk: Mapped[int] = mapped_column(
        ForeignKey("ash_batches.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    specification_id: Mapped[int] = mapped_column(
        ForeignKey("application_specifications.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    application_name_snapshot: Mapped[str] = mapped_column(String(200), nullable=False)
    specification_name_snapshot: Mapped[str] = mapped_column(String(200), nullable=False)
    buyer_name_snapshot: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    matching_score: Mapped[float | None] = mapped_column(Float)
    score_coverage: Mapped[float | None] = mapped_column(Float)
    score_explanation: Mapped[str] = mapped_column(Text, default="", nullable=False)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)

    batch: Mapped[AshBatch] = relationship(back_populates="evaluations")
    specification: Mapped[ApplicationSpecification] = relationship(back_populates="evaluations")
    parameters: Mapped[list["EvaluationParameter"]] = relationship(
        back_populates="evaluation", cascade="all, delete-orphan"
    )


class EvaluationParameter(Base):
    __tablename__ = "evaluation_parameters"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    evaluation_id: Mapped[int] = mapped_column(
        ForeignKey("quality_evaluations.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    requirement_id: Mapped[int | None] = mapped_column(
        ForeignKey("specification_requirements.id", ondelete="RESTRICT")
    )
    result_id: Mapped[int | None] = mapped_column(
        ForeignKey("laboratory_results.id", ondelete="RESTRICT")
    )
    parameter_name: Mapped[str] = mapped_column(String(200), nullable=False)
    measured_value: Mapped[float | None] = mapped_column(Float)
    measurement_unit: Mapped[str] = mapped_column(String(80), nullable=False)
    required_limit: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    weight: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    is_required: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)

    evaluation: Mapped[QualityEvaluation] = relationship(back_populates="parameters")
    requirement: Mapped[SpecificationRequirement | None] = relationship(back_populates="evaluations")
    result: Mapped[LaboratoryResult | None] = relationship(back_populates="evaluations")


class BatchHistory(Base):
    __tablename__ = "batch_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    batch_pk: Mapped[int] = mapped_column(
        ForeignKey("ash_batches.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(50), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)

    batch: Mapped[AshBatch] = relationship(back_populates="history")


# Step 5 marketplace tables are kept in a separate module so Steps 1–4 models
# remain stable. Importing them here registers the tables with Base.metadata.
from database import marketplace_models as _marketplace_models  # noqa: E402,F401
from database import pond_models as _pond_models  # noqa: E402,F401

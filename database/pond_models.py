"""Additive Step 7 ash pond and environmental monitoring tables."""
from datetime import date, datetime

from sqlalchemy import (
    Boolean, CheckConstraint, Date, DateTime, Float, ForeignKey, Index,
    Integer, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.connection import Base


class AshPond(Base):
    __tablename__ = "ash_ponds"
    __table_args__ = (
        CheckConstraint("total_capacity_tonnes > 0", name="ck_pond_positive_capacity"),
        CheckConstraint("initial_inventory_tonnes >= 0 AND initial_inventory_tonnes <= total_capacity_tonnes", name="ck_pond_initial_inventory"),
        CheckConstraint("pond_area IS NULL OR pond_area > 0", name="ck_pond_positive_area"),
        CheckConstraint("warning_capacity_pct > 0 AND warning_capacity_pct < near_capacity_pct AND near_capacity_pct <= 100", name="ck_pond_capacity_thresholds"),
        CheckConstraint("inspection_interval_days > 0", name="ck_pond_inspection_interval"),
        CheckConstraint("status IN ('Active','Inactive','Under rehabilitation','Closed')", name="ck_pond_status"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pond_id: Mapped[str] = mapped_column(String(80), unique=True, nullable=False, index=True)
    power_plant: Mapped[str] = mapped_column(String(200), nullable=False)
    pond_name: Mapped[str] = mapped_column(String(200), nullable=False)
    location: Mapped[str] = mapped_column(String(300), nullable=False)
    total_capacity_tonnes: Mapped[float] = mapped_column(Float, nullable=False)
    initial_inventory_tonnes: Mapped[float] = mapped_column(Float, nullable=False)
    pond_area: Mapped[float | None] = mapped_column(Float)
    commissioning_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(30), default="Active", nullable=False)
    last_inspection_date: Mapped[date | None] = mapped_column(Date)
    warning_capacity_pct: Mapped[float] = mapped_column(Float, default=75.0, nullable=False)
    near_capacity_pct: Mapped[float] = mapped_column(Float, default=90.0, nullable=False)
    inspection_interval_days: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    remarks: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"), nullable=False, index=True)
    marketplace_plant_id: Mapped[int | None] = mapped_column(ForeignKey("marketplace_plants.id", ondelete="RESTRICT"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)

    inventory_records: Mapped[list["PondInventoryRecord"]] = relationship(back_populates="pond", order_by="PondInventoryRecord.record_date")


class PondInventoryRecord(Base):
    __tablename__ = "pond_inventory_records"
    __table_args__ = (
        UniqueConstraint("pond_pk", "record_date", name="uq_pond_inventory_daily"),
        CheckConstraint("inflow_tonnes >= 0 AND outflow_tonnes >= 0 AND recovered_tonnes >= 0", name="ck_pond_inventory_flows_nonnegative"),
        CheckConstraint("estimated_inventory_tonnes >= 0", name="ck_pond_inventory_nonnegative"),
        CheckConstraint("capacity_exception = 0 OR length(trim(exception_reason)) > 0", name="ck_pond_inventory_exception_reason"),
        CheckConstraint("capacity_exception = 0 OR reviewed_by_user_id IS NOT NULL", name="ck_pond_inventory_exception_reviewed"),
        Index("ix_pond_inventory_date", "record_date", "pond_pk"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pond_pk: Mapped[int] = mapped_column(ForeignKey("ash_ponds.id", ondelete="RESTRICT"), nullable=False, index=True)
    record_date: Mapped[date] = mapped_column(Date, nullable=False)
    inflow_tonnes: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    outflow_tonnes: Mapped[float] = mapped_column(Float, default=0.0, nullable=False, comment="Excludes recovered_tonnes to prevent double counting")
    recovered_tonnes: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    estimated_inventory_tonnes: Mapped[float] = mapped_column(Float, nullable=False)
    remaining_capacity_tonnes: Mapped[float] = mapped_column(Float, nullable=False)
    source_information: Mapped[str] = mapped_column(String(500), nullable=False)
    source_reference: Mapped[str] = mapped_column(String(250), default="", nullable=False)
    capacity_exception: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    exception_reason: Mapped[str] = mapped_column(Text, default="", nullable=False)
    reviewed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"))
    recorded_by_user_id: Mapped[int] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)

    pond: Mapped[AshPond] = relationship(back_populates="inventory_records")


class RecoveryAssessment(Base):
    __tablename__ = "recovery_assessments"
    __table_args__ = (
        CheckConstraint("estimated_recoverable_tonnes > 0 AND expected_usable_tonnes > 0 AND expected_usable_tonnes <= estimated_recoverable_tonnes", name="ck_recovery_quantities"),
        CheckConstraint("excavation_cost >= 0 AND processing_cost >= 0 AND testing_cost >= 0 AND transport_cost >= 0 AND other_cost >= 0", name="ck_recovery_costs_nonnegative"),
        CheckConstraint("expected_selling_price_per_tonne >= 0", name="ck_recovery_price_nonnegative"),
        CheckConstraint("sampling_status IN ('Not started','In progress','Complete')", name="ck_recovery_sampling_status"),
        CheckConstraint("laboratory_status IN ('Not tested','Testing in progress','Verified')", name="ck_recovery_lab_status"),
        CheckConstraint("environmental_assessment_status IN ('Pending','Under review','Approved','Rejected')", name="ck_recovery_environment_status"),
        CheckConstraint("applicable_approvals_status IN ('Pending','Under review','Approved','Rejected')", name="ck_recovery_approval_status"),
        CheckConstraint("buyer_availability_status IN ('Unconfirmed','Confirmed','Unavailable')", name="ck_recovery_buyer_availability"),
        CheckConstraint("buyer_availability_status != 'Confirmed' OR potential_buyer_id IS NOT NULL", name="ck_recovery_confirmed_buyer_selected"),
        CheckConstraint("approval_status IN ('Pending','Approved','Rejected')", name="ck_recovery_decision_status"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pond_pk: Mapped[int] = mapped_column(ForeignKey("ash_ponds.id", ondelete="RESTRICT"), nullable=False, index=True)
    estimated_recoverable_tonnes: Mapped[float] = mapped_column(Float, nullable=False)
    expected_usable_tonnes: Mapped[float] = mapped_column(Float, nullable=False)
    sampling_status: Mapped[str] = mapped_column(String(30), default="Not started", nullable=False)
    laboratory_status: Mapped[str] = mapped_column(String(30), default="Not tested", nullable=False)
    excavation_cost: Mapped[float] = mapped_column(Float, nullable=False)
    processing_cost: Mapped[float] = mapped_column(Float, nullable=False)
    testing_cost: Mapped[float] = mapped_column(Float, nullable=False)
    transport_cost: Mapped[float] = mapped_column(Float, nullable=False)
    other_cost: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    expected_selling_price_per_tonne: Mapped[float] = mapped_column(Float, nullable=False)
    potential_buyer_id: Mapped[int | None] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"), index=True)
    buyer_availability_status: Mapped[str] = mapped_column(String(20), default="Unconfirmed", nullable=False)
    environmental_assessment_status: Mapped[str] = mapped_column(String(20), default="Pending", nullable=False)
    applicable_approvals_status: Mapped[str] = mapped_column(String(20), default="Pending", nullable=False)
    marketplace_cost_estimate_id: Mapped[int | None] = mapped_column(ForeignKey("cost_estimates.id", ondelete="RESTRICT"), index=True)
    recovery_cost_total: Mapped[float] = mapped_column(Float, nullable=False)
    potential_revenue: Mapped[float] = mapped_column(Float, nullable=False)
    economic_difference: Mapped[float] = mapped_column(Float, nullable=False)
    assessment_date: Mapped[date] = mapped_column(Date, default=date.today, nullable=False)
    approval_status: Mapped[str] = mapped_column(String(20), default="Pending", nullable=False)
    decision_note: Mapped[str] = mapped_column(Text, default="", nullable=False)
    decided_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"), index=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)

    pond: Mapped[AshPond] = relationship()


class EnvironmentalInspection(Base):
    __tablename__ = "environmental_inspections"
    __table_args__ = (
        CheckConstraint("inspection_status IN ('Normal observation','Attention required','Further investigation required')", name="ck_inspection_status"),
        Index("ix_inspection_pond_date", "pond_pk", "inspection_date"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    inspection_id: Mapped[str] = mapped_column(String(80), unique=True, nullable=False, index=True)
    pond_pk: Mapped[int] = mapped_column(ForeignKey("ash_ponds.id", ondelete="RESTRICT"), nullable=False, index=True)
    inspection_date: Mapped[date] = mapped_column(Date, nullable=False)
    inspector: Mapped[str] = mapped_column(String(200), nullable=False)
    weather_conditions: Mapped[str] = mapped_column(String(250), default="", nullable=False)
    visible_dust_observations: Mapped[str] = mapped_column(Text, default="", nullable=False)
    water_level_observations: Mapped[str] = mapped_column(Text, default="", nullable=False)
    drainage_observations: Mapped[str] = mapped_column(Text, default="", nullable=False)
    embankment_visual_observations: Mapped[str] = mapped_column(Text, default="", nullable=False)
    nearby_water_observations: Mapped[str] = mapped_column(Text, default="", nullable=False)
    document_reference: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    remarks: Mapped[str] = mapped_column(Text, default="", nullable=False)
    follow_up_action: Mapped[str] = mapped_column(Text, default="", nullable=False)
    follow_up_due_date: Mapped[date | None] = mapped_column(Date)
    inspection_status: Mapped[str] = mapped_column(String(50), nullable=False)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)

    pond: Mapped[AshPond] = relationship()


class EnvironmentalMeasurement(Base):
    __tablename__ = "environmental_measurements"
    __table_args__ = (
        CheckConstraint("is_verified = 0 OR (verification_status = 'Verified' AND length(trim(verified_by)) > 0)", name="ck_measurement_verification"),
        Index("ix_measurement_pond_parameter_date", "pond_pk", "parameter_name", "measurement_date"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pond_pk: Mapped[int] = mapped_column(ForeignKey("ash_ponds.id", ondelete="RESTRICT"), nullable=False, index=True)
    parameter_name: Mapped[str] = mapped_column(String(200), nullable=False)
    measured_value: Mapped[float] = mapped_column(Float, nullable=False)
    measurement_unit: Mapped[str] = mapped_column(String(80), nullable=False)
    sampling_location: Mapped[str] = mapped_column(String(250), nullable=False)
    method: Mapped[str] = mapped_column(String(250), nullable=False)
    measurement_date: Mapped[date] = mapped_column(Date, nullable=False)
    laboratory: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    verification_status: Mapped[str] = mapped_column(String(20), default="Pending", nullable=False)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    verified_by: Mapped[str | None] = mapped_column(String(200))
    source_reference: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    recorded_by_user_id: Mapped[int] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"), nullable=False, index=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)

    pond: Mapped[AshPond] = relationship()


class EnvironmentalMonitoringLimit(Base):
    __tablename__ = "environmental_monitoring_limits"
    __table_args__ = (
        UniqueConstraint("pond_pk", "parameter_name", "measurement_unit", name="uq_site_parameter_limit"),
        CheckConstraint("comparison_operator IN ('above','below')", name="ck_environmental_limit_operator"),
        CheckConstraint("is_active IN (0,1)", name="ck_environmental_limit_active"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pond_pk: Mapped[int] = mapped_column(ForeignKey("ash_ponds.id", ondelete="RESTRICT"), nullable=False, index=True)
    parameter_name: Mapped[str] = mapped_column(String(200), nullable=False)
    measurement_unit: Mapped[str] = mapped_column(String(80), nullable=False)
    comparison_operator: Mapped[str] = mapped_column(String(10), nullable=False)
    limit_value: Mapped[float] = mapped_column(Float, nullable=False)
    approved_procedure_reference: Mapped[str] = mapped_column(String(500), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    configured_by_user_id: Mapped[int] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"), nullable=False)
    configured_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class EnvironmentalAlert(Base):
    __tablename__ = "environmental_alerts"
    __table_args__ = (
        CheckConstraint("alert_type IN ('Capacity warning','Near capacity','Capacity exceeded','Inspection overdue','Inspection follow-up','Measurement outside configured limit','Inventory inconsistency')", name="ck_pond_alert_type"),
        CheckConstraint("severity IN ('Info','Warning','High')", name="ck_pond_alert_severity"),
        CheckConstraint("status IN ('Open','Acknowledged','Resolved')", name="ck_pond_alert_status"),
        Index("ix_pond_alert_open", "pond_pk", "status", "created_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pond_pk: Mapped[int] = mapped_column(ForeignKey("ash_ponds.id", ondelete="RESTRICT"), nullable=False, index=True)
    alert_type: Mapped[str] = mapped_column(String(60), nullable=False)
    severity: Mapped[str] = mapped_column(String(20), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    source_record_type: Mapped[str] = mapped_column(String(50), default="", nullable=False)
    source_record_id: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="Open", nullable=False)
    follow_up_action: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime)
    resolved_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"))

    pond: Mapped[AshPond] = relationship()

"""Step 5 marketplace records; existing quality tables are reused as-is."""
from datetime import date, datetime

from sqlalchemy import (
    Boolean, CheckConstraint, Date, DateTime, Float, ForeignKey, Index, Integer, String,
    Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.connection import Base


class MarketplaceUser(Base):
    __tablename__ = "marketplace_users"
    __table_args__ = (
        CheckConstraint("role IN ('Administrator','Supplier','Buyer','Transporter')", name="ck_market_user_role"),
        UniqueConstraint("email", name="uq_market_user_email"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(254), nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(300), nullable=False)
    role: Mapped[str] = mapped_column(String(30), nullable=False)
    company_name: Mapped[str] = mapped_column(String(200), nullable=False)
    industry_type: Mapped[str] = mapped_column(String(150), default="", nullable=False)
    contact_person: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    location: Mapped[str] = mapped_column(String(250), default="", nullable=False)
    contact_details: Mapped[str] = mapped_column(String(250), default="", nullable=False)
    business_description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class MarketplacePlant(Base):
    __tablename__ = "marketplace_plants"
    __table_args__ = (UniqueConstraint("supplier_id", "name", name="uq_supplier_plant"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"), index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    location: Mapped[str] = mapped_column(String(250), default="", nullable=False)


class BuyerRequirement(Base):
    __tablename__ = "buyer_requirements"
    __table_args__ = (CheckConstraint("required_quantity > 0", name="ck_req_positive_quantity"), CheckConstraint("status IN ('Active','Paused','Withdrawn')", name="ck_req_status"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    buyer_id: Mapped[int] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"), index=True)
    ash_type: Mapped[str] = mapped_column(String(100), nullable=False)
    application: Mapped[str] = mapped_column(String(200), nullable=False)
    required_quantity: Mapped[float] = mapped_column(Float, nullable=False)
    quality_parameters_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    specification_id: Mapped[int | None] = mapped_column(ForeignKey("application_specifications.id", ondelete="RESTRICT"))
    delivery_location: Mapped[str] = mapped_column(String(250), nullable=False)
    max_delivered_cost: Mapped[float | None] = mapped_column(Float)
    delivery_date: Mapped[date | None] = mapped_column(Date)
    purchase_frequency: Mapped[str] = mapped_column(String(100), default="One-time", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="Active", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class MarketplaceListing(Base):
    __tablename__ = "marketplace_listings"
    __table_args__ = (
        CheckConstraint("quantity_tonnes > 0", name="ck_listing_positive_quantity"),
        CheckConstraint("price_per_tonne >= 0", name="ck_listing_nonnegative_price"),
        CheckConstraint("minimum_order_tonnes > 0", name="ck_listing_positive_moq"),
        CheckConstraint("status IN ('Active','Withdrawn')", name="ck_listing_status"),
        Index("ix_market_listing_status", "status"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"), index=True)
    plant_id: Mapped[int] = mapped_column(ForeignKey("marketplace_plants.id", ondelete="RESTRICT"), index=True)
    batch_pk: Mapped[int] = mapped_column(ForeignKey("ash_batches.id", ondelete="RESTRICT"), index=True)
    quantity_tonnes: Mapped[float] = mapped_column(Float, nullable=False)
    price_per_tonne: Mapped[float] = mapped_column(Float, nullable=False)
    minimum_order_tonnes: Mapped[float] = mapped_column(Float, nullable=False)
    availability_date: Mapped[date] = mapped_column(Date, nullable=False)
    delivery_conditions: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="Active", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class BuyerEnquiry(Base):
    __tablename__ = "buyer_enquiries"
    __table_args__ = (
        CheckConstraint("requested_quantity > 0", name="ck_enquiry_positive_quantity"),
        CheckConstraint("status IN ('New','Viewed','Responded','Negotiation','Accepted','Rejected','Withdrawn')", name="ck_enquiry_status"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    buyer_id: Mapped[int] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"), index=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"), index=True)
    listing_id: Mapped[int] = mapped_column(ForeignKey("marketplace_listings.id", ondelete="RESTRICT"), index=True)
    requested_quantity: Mapped[float] = mapped_column(Float, nullable=False)
    proposed_price: Mapped[float | None] = mapped_column(Float)
    message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="New", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class EnquiryResponse(Base):
    __tablename__ = "enquiry_responses"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    enquiry_id: Mapped[int] = mapped_column(ForeignKey("buyer_enquiries.id", ondelete="RESTRICT"), index=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"), index=True)
    available_quantity: Mapped[float] = mapped_column(Float, nullable=False)
    quoted_price: Mapped[float] = mapped_column(Float, nullable=False)
    delivery_conditions: Mapped[str] = mapped_column(Text, default="", nullable=False)
    expected_dispatch_date: Mapped[date | None] = mapped_column(Date)
    remarks: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    __table_args__ = (
        CheckConstraint("agreed_quantity > 0", name="ck_order_positive_quantity"),
        CheckConstraint("agreed_price >= 0", name="ck_order_nonnegative_price"),
        CheckConstraint("status IN ('Pending confirmation','Confirmed','Processing','Dispatched','Delivered','Cancelled')", name="ck_order_status"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    enquiry_id: Mapped[int] = mapped_column(ForeignKey("buyer_enquiries.id", ondelete="RESTRICT"), unique=True)
    buyer_id: Mapped[int] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"), index=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"), index=True)
    listing_id: Mapped[int] = mapped_column(ForeignKey("marketplace_listings.id", ondelete="RESTRICT"), index=True)
    batch_pk: Mapped[int] = mapped_column(ForeignKey("ash_batches.id", ondelete="RESTRICT"), index=True)
    agreed_quantity: Mapped[float] = mapped_column(Float, nullable=False)
    agreed_price: Mapped[float] = mapped_column(Float, nullable=False)
    total_material_cost: Mapped[float] = mapped_column(Float, nullable=False)
    delivery_location: Mapped[str] = mapped_column(String(250), nullable=False)
    expected_delivery_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(30), default="Pending confirmation", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class OrderFulfillmentEvent(Base):
    __tablename__ = "order_fulfillment_events"
    __table_args__ = (
        UniqueConstraint("purchase_order_id", "event_type", name="uq_order_fulfillment_event"),
        CheckConstraint("event_type IN ('Dispatch','Delivery confirmation')", name="ck_fulfillment_event_type"),
        CheckConstraint("quantity_tonnes > 0", name="ck_fulfillment_positive_quantity"),
        Index("ix_fulfillment_event_time", "event_type", "occurred_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    purchase_order_id: Mapped[int] = mapped_column(ForeignKey("purchase_orders.id", ondelete="RESTRICT"), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(30), nullable=False)
    quantity_tonnes: Mapped[float] = mapped_column(Float, nullable=False)
    recorded_by_user_id: Mapped[int] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"), nullable=False, index=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    reference: Mapped[str] = mapped_column(String(250), default="", nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)


class MarketplaceNotification(Base):
    __tablename__ = "marketplace_notifications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"), index=True)
    event_type: Mapped[str] = mapped_column(String(60), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class Transporter(Base):
    __tablename__ = "transporters"
    __table_args__ = (
        CheckConstraint("vehicle_capacity_tonnes > 0", name="ck_transporter_positive_capacity"),
        CheckConstraint("additional_charges_per_trip >= 0", name="ck_transporter_nonnegative_charges"),
        CheckConstraint("availability_status IN ('Available','Unavailable','Limited')", name="ck_transporter_availability"),
        CheckConstraint(
            "(cost_per_km IS NOT NULL AND quoted_trip_cost IS NULL) OR "
            "(cost_per_km IS NULL AND quoted_trip_cost IS NOT NULL)",
            name="ck_transporter_one_rate_type",
        ),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"), unique=True, index=True)
    company_name: Mapped[str] = mapped_column(String(200), nullable=False)
    contact_details: Mapped[str] = mapped_column(String(250), default="", nullable=False)
    starting_location: Mapped[str] = mapped_column(String(250), nullable=False)
    service_locations_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    vehicle_type: Mapped[str] = mapped_column(String(120), nullable=False)
    vehicle_capacity_tonnes: Mapped[float] = mapped_column(Float, nullable=False)
    cost_per_km: Mapped[float | None] = mapped_column(Float)
    quoted_trip_cost: Mapped[float | None] = mapped_column(Float)
    additional_charges_per_trip: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    availability_status: Mapped[str] = mapped_column(String(20), default="Available", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)

    user: Mapped[MarketplaceUser] = relationship()


class TransportQuotation(Base):
    __tablename__ = "transport_quotations"
    __table_args__ = (
        CheckConstraint("distance_km > 0", name="ck_transport_quote_positive_distance"),
        CheckConstraint("quantity_tonnes > 0", name="ck_transport_quote_positive_quantity"),
        CheckConstraint("vehicle_capacity_tonnes > 0", name="ck_transport_quote_positive_capacity"),
        CheckConstraint("number_of_trips > 0", name="ck_transport_quote_positive_trips"),
        CheckConstraint("cost_per_trip IS NULL OR cost_per_trip >= 0", name="ck_transport_quote_trip_cost"),
        CheckConstraint("cost_per_km IS NULL OR cost_per_km >= 0", name="ck_transport_quote_distance_cost"),
        CheckConstraint("loading_per_trip >= 0 AND unloading_per_trip >= 0 AND other_charges_per_trip >= 0", name="ck_transport_quote_charges"),
        CheckConstraint(
            "(cost_per_trip IS NOT NULL AND cost_per_km IS NULL) OR "
            "(cost_per_km IS NOT NULL AND cost_per_trip IS NULL)",
            name="ck_transport_quote_one_rate_type",
        ),
        Index("ix_transport_quote_requirement", "requirement_id", "quoted_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    quoted_by_user_id: Mapped[int] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"), index=True)
    transporter_id: Mapped[int | None] = mapped_column(ForeignKey("transporters.id", ondelete="RESTRICT"), index=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"), index=True)
    buyer_id: Mapped[int] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"), index=True)
    batch_pk: Mapped[int] = mapped_column(ForeignKey("ash_batches.id", ondelete="RESTRICT"), index=True)
    listing_id: Mapped[int] = mapped_column(ForeignKey("marketplace_listings.id", ondelete="RESTRICT"), index=True)
    requirement_id: Mapped[int] = mapped_column(ForeignKey("buyer_requirements.id", ondelete="RESTRICT"), index=True)
    origin: Mapped[str] = mapped_column(String(250), nullable=False)
    destination: Mapped[str] = mapped_column(String(250), nullable=False)
    distance_km: Mapped[float] = mapped_column(Float, nullable=False)
    quantity_tonnes: Mapped[float] = mapped_column(Float, nullable=False)
    vehicle_type: Mapped[str] = mapped_column(String(120), nullable=False)
    vehicle_capacity_tonnes: Mapped[float] = mapped_column(Float, nullable=False)
    number_of_trips: Mapped[int] = mapped_column(Integer, nullable=False)
    cost_per_trip: Mapped[float | None] = mapped_column(Float)
    cost_per_km: Mapped[float | None] = mapped_column(Float)
    loading_per_trip: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    unloading_per_trip: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    other_charges_per_trip: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    quoted_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="Available", nullable=False)

    transporter: Mapped[Transporter | None] = relationship()
    listing: Mapped[MarketplaceListing] = relationship()
    requirement: Mapped[BuyerRequirement] = relationship()
    batch: Mapped["AshBatch"] = relationship()
    quoted_by: Mapped[MarketplaceUser] = relationship(foreign_keys=[quoted_by_user_id])


class CostEstimate(Base):
    __tablename__ = "cost_estimates"
    __table_args__ = (
        CheckConstraint("quantity_tonnes > 0", name="ck_cost_estimate_positive_quantity"),
        CheckConstraint("material_price_per_tonne >= 0 AND vehicle_capacity_tonnes > 0", name="ck_cost_estimate_price_capacity"),
        CheckConstraint("total_delivered_cost >= 0 AND delivered_cost_per_tonne >= 0", name="ck_cost_estimate_totals"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"), index=True)
    buyer_id: Mapped[int] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"), index=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"), index=True)
    batch_pk: Mapped[int] = mapped_column(ForeignKey("ash_batches.id", ondelete="RESTRICT"), index=True)
    listing_id: Mapped[int] = mapped_column(ForeignKey("marketplace_listings.id", ondelete="RESTRICT"), index=True)
    requirement_id: Mapped[int] = mapped_column(ForeignKey("buyer_requirements.id", ondelete="RESTRICT"), index=True)
    transport_quotation_id: Mapped[int | None] = mapped_column(ForeignKey("transport_quotations.id", ondelete="RESTRICT"), index=True)
    quantity_tonnes: Mapped[float] = mapped_column(Float, nullable=False)
    material_price_per_tonne: Mapped[float] = mapped_column(Float, nullable=False)
    distance_km: Mapped[float] = mapped_column(Float, nullable=False)
    vehicle_capacity_tonnes: Mapped[float] = mapped_column(Float, nullable=False)
    number_of_trips: Mapped[int] = mapped_column(Integer, nullable=False)
    material_cost: Mapped[float] = mapped_column(Float, nullable=False)
    transport_cost: Mapped[float] = mapped_column(Float, nullable=False)
    loading_cost: Mapped[float] = mapped_column(Float, nullable=False)
    unloading_cost: Mapped[float] = mapped_column(Float, nullable=False)
    processing_cost: Mapped[float] = mapped_column(Float, nullable=False)
    testing_cost: Mapped[float] = mapped_column(Float, nullable=False)
    other_cost: Mapped[float] = mapped_column(Float, nullable=False)
    total_delivered_cost: Mapped[float] = mapped_column(Float, nullable=False)
    delivered_cost_per_tonne: Mapped[float] = mapped_column(Float, nullable=False)
    supplier_gross_revenue: Mapped[float] = mapped_column(Float, nullable=False)
    supplier_applicable_costs: Mapped[float] = mapped_column(Float, nullable=False)
    supplier_estimated_net_return: Mapped[float] = mapped_column(Float, nullable=False)
    baseline_delivered_cost: Mapped[float | None] = mapped_column(Float)
    potential_savings: Mapped[float | None] = mapped_column(Float)
    assumptions_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)

    transport_quotation: Mapped[TransportQuotation | None] = relationship()
    listing: Mapped[MarketplaceListing] = relationship()
    buyer_requirement: Mapped[BuyerRequirement] = relationship()
    batch: Mapped["AshBatch"] = relationship()


class ProcessingCostEstimate(Base):
    __tablename__ = "processing_cost_estimates"
    __table_args__ = (
        CheckConstraint("input_quantity_tonnes > 0", name="ck_processing_input_positive"),
        CheckConstraint("expected_usable_output_tonnes > 0 AND expected_usable_output_tonnes <= input_quantity_tonnes", name="ck_processing_output_valid"),
        CheckConstraint("retesting_status = 'Retesting required'", name="ck_processing_retesting_required"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("marketplace_users.id", ondelete="RESTRICT"), index=True)
    batch_pk: Mapped[int] = mapped_column(ForeignKey("ash_batches.id", ondelete="RESTRICT"), index=True)
    quality_evaluation_id: Mapped[int | None] = mapped_column(ForeignKey("quality_evaluations.id", ondelete="RESTRICT"), index=True)
    input_quantity_tonnes: Mapped[float] = mapped_column(Float, nullable=False)
    current_unprocessed_price_per_tonne: Mapped[float] = mapped_column(Float, nullable=False)
    processing_cost_per_tonne: Mapped[float] = mapped_column(Float, nullable=False)
    expected_usable_output_tonnes: Mapped[float] = mapped_column(Float, nullable=False)
    additional_testing_cost: Mapped[float] = mapped_column(Float, nullable=False)
    estimated_post_processing_price_per_tonne: Mapped[float] = mapped_column(Float, nullable=False)
    total_processing_cost: Mapped[float] = mapped_column(Float, nullable=False)
    current_gross_revenue: Mapped[float] = mapped_column(Float, nullable=False)
    projected_revenue: Mapped[float] = mapped_column(Float, nullable=False)
    projected_net_return: Mapped[float] = mapped_column(Float, nullable=False)
    net_uplift_vs_unprocessed: Mapped[float] = mapped_column(Float, nullable=False)
    cost_per_usable_tonne: Mapped[float] = mapped_column(Float, nullable=False)
    retesting_status: Mapped[str] = mapped_column(String(30), default="Retesting required", nullable=False)
    assumptions_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)

    batch: Mapped["AshBatch"] = relationship()

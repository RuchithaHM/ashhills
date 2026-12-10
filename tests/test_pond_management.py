"""Step 7 pond workflow checks with synthetic, clearly labelled data."""
import unittest
from datetime import date, timedelta

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from database.connection import Base
from database.marketplace_models import MarketplaceUser
from database.pond_models import EnvironmentalAlert, EnvironmentalInspection, EnvironmentalMeasurement, EnvironmentalMonitoringLimit, PondInventoryRecord, RecoveryAssessment
from database.models import AshBatch
from marketplace import add_plant, add_requirement, publish_listing, register_user
from cost_optimization import save_cost_estimate
from pond_management import (
    audit_inventory_consistency, calculate_inventory, configure_measurement_limit,
    create_recovery_assessment, decide_recovery_assessment, get_inventory_snapshot,
    inventory_history, record_inspection, record_inventory, record_measurement,
    refresh_pond_alerts, register_pond, update_recovery_readiness,
)


class PondManagementTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False)
        self.db = self.Session()
        self.supplier = register_user(self.db, email="pond-supplier@example.test", password="SIMULATED-password-123",
            role="Supplier", company_name="SIMULATED Pond Operator")
        self.buyer = register_user(self.db, email="pond-buyer@example.test", password="SIMULATED-password-123",
            role="Buyer", company_name="SIMULATED Ash Buyer")
        self.admin = MarketplaceUser(email="pond-admin@example.test", password_hash="SIMULATED HASH",
            role="Administrator", company_name="SIMULATED Site Administrator")
        self.db.add(self.admin); self.db.commit()
        self.pond = register_pond(self.db, created_by_user_id=self.supplier.id,
            pond_id="SIM-POND-001", power_plant="SIMULATED Power Station",
            pond_name="SIMULATED Ash Pond A", location="SIMULATED Site North",
            total_capacity_tonnes=1000, initial_inventory_tonnes=700,
            commissioning_date=date.today() - timedelta(days=365))

    def tearDown(self):
        self.db.close(); Base.metadata.drop_all(self.engine); self.engine.dispose()

    def test_register_pond_and_initial_inventory_snapshot(self):
        snap = get_inventory_snapshot(self.db, self.pond.id)
        self.assertEqual(snap.current_inventory_tonnes, 700)
        self.assertEqual(snap.remaining_capacity_tonnes, 300)
        self.assertEqual(snap.capacity_occupied_pct, 70)
        with self.assertRaisesRegex(ValueError, "already registered"):
            register_pond(self.db, created_by_user_id=self.supplier.id, pond_id="SIM-POND-001",
                power_plant="SIM", pond_name="duplicate", location="SIM",
                total_capacity_tonnes=1000, initial_inventory_tonnes=10)

    def test_daily_inventory_formula_and_remaining_capacity(self):
        row = record_inventory(self.db, pond_pk=self.pond.id, recorded_by_user_id=self.supplier.id,
            record_date=date.today() - timedelta(days=2), inflow_tonnes=100,
            outflow_tonnes=200, recovered_tonnes=50, source_information="SIMULATED shift log")
        self.assertEqual(row.estimated_inventory_tonnes, 550)
        self.assertEqual(row.remaining_capacity_tonnes, 450)
        calculated = calculate_inventory(700, inflow=100, outflow=200, recovered=50, capacity=1000)
        self.assertEqual(calculated[:2], (550, 450))
        self.assertAlmostEqual(calculated[2], 55)

    def test_capacity_warning_is_created_using_configured_threshold(self):
        row = record_inventory(self.db, pond_pk=self.pond.id, recorded_by_user_id=self.supplier.id,
            record_date=date.today() - timedelta(days=1), inflow_tonnes=100,
            source_information="SIMULATED weighbridge")
        alert = self.db.scalar(select(EnvironmentalAlert).where(EnvironmentalAlert.source_record_id == row.id))
        self.assertEqual(row.estimated_inventory_tonnes, 800)
        self.assertEqual(alert.alert_type, "Capacity warning")
        self.assertIn("Inventory-based", alert.message)

    def test_over_capacity_requires_explicit_admin_exception_and_reason(self):
        pond = register_pond(self.db, created_by_user_id=self.supplier.id,
            pond_id="SIM-POND-002", power_plant="SIM", pond_name="SIM B", location="SIM",
            total_capacity_tonnes=100, initial_inventory_tonnes=95)
        args = dict(pond_pk=pond.id, record_date=date.today(), inflow_tonnes=10,
            source_information="SIMULATED record")
        with self.assertRaisesRegex(ValueError, "exceeds capacity"):
            record_inventory(self.db, recorded_by_user_id=self.supplier.id, **args)
        with self.assertRaisesRegex(ValueError, "administrator"):
            record_inventory(self.db, recorded_by_user_id=self.admin.id,
                capacity_exception=True, exception_reason="", **args)
        row = record_inventory(self.db, recorded_by_user_id=self.admin.id,
            capacity_exception=True, exception_reason="SIMULATED review record", **args)
        self.assertEqual(row.estimated_inventory_tonnes, 105)
        self.assertEqual(row.reviewed_by_user_id, self.admin.id)

    def test_negative_inventory_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "negative"):
            calculate_inventory(20, inflow=0, outflow=15, recovered=10, capacity=100)

    def test_duplicate_daily_record_and_backdated_entry_are_rejected(self):
        day = date.today() - timedelta(days=2)
        record_inventory(self.db, pond_pk=self.pond.id, recorded_by_user_id=self.supplier.id,
            record_date=day, inflow_tonnes=1, source_information="SIM log 1")
        with self.assertRaisesRegex(ValueError, "later than"):
            record_inventory(self.db, pond_pk=self.pond.id, recorded_by_user_id=self.supplier.id,
                record_date=day, inflow_tonnes=1, source_information="SIM duplicate")
        with self.assertRaisesRegex(ValueError, "later than"):
            record_inventory(self.db, pond_pk=self.pond.id, recorded_by_user_id=self.supplier.id,
                record_date=day - timedelta(days=1), inflow_tonnes=1, source_information="SIM backfill")

    def test_historical_inventory_trend_and_inconsistency_audit(self):
        first_day = date.today() - timedelta(days=3)
        first = record_inventory(self.db, pond_pk=self.pond.id, recorded_by_user_id=self.supplier.id,
            record_date=first_day, inflow_tonnes=20, source_information="SIM daily record")
        second = record_inventory(self.db, pond_pk=self.pond.id, recorded_by_user_id=self.supplier.id,
            record_date=first_day + timedelta(days=1), recovered_tonnes=10,
            source_information="SIM recovery record")
        self.assertEqual(second.estimated_inventory_tonnes, 710)
        history = inventory_history(self.db, self.pond.id)
        self.assertEqual([x["inventory_tonnes"] for x in history], [700, 720, 710])
        self.assertEqual(audit_inventory_consistency(self.db, self.pond.id), [])
        second.estimated_inventory_tonnes = 709
        self.db.commit()
        issues = audit_inventory_consistency(self.db, self.pond.id)
        self.assertEqual(len(issues), 1)
        self.assertTrue(self.db.scalar(select(EnvironmentalAlert).where(EnvironmentalAlert.alert_type == "Inventory inconsistency")))

    def test_recovery_economics_and_required_approval_gates(self):
        assessment = create_recovery_assessment(self.db, created_by_user_id=self.supplier.id,
            pond_pk=self.pond.id, estimated_recoverable_tonnes=50, expected_usable_tonnes=40,
            excavation_cost=1000, processing_cost=500, testing_cost=100, transport_cost=200,
            other_cost=50, expected_selling_price_per_tonne=100, potential_buyer_id=self.buyer.id)
        self.assertEqual(assessment.recovery_cost_total, 1850)
        self.assertEqual(assessment.potential_revenue, 4000)
        self.assertEqual(assessment.economic_difference, 2150)
        self.assertEqual(assessment.approval_status, "Pending")
        with self.assertRaisesRegex(ValueError, "requires completed sampling"):
            decide_recovery_assessment(self.db, assessment_id=assessment.id,
                administrator_user_id=self.admin.id, decision="Approved")
        with self.assertRaisesRegex(ValueError, "Only an administrator"):
            update_recovery_readiness(self.db, assessment_id=assessment.id,
                user_id=self.supplier.id, sampling_status="Complete", laboratory_status="Verified",
                environmental_assessment_status="Approved", applicable_approvals_status="Approved",
                buyer_availability_status="Confirmed")
        update_recovery_readiness(self.db, assessment_id=assessment.id,
            user_id=self.admin.id, sampling_status="Complete", laboratory_status="Verified",
            environmental_assessment_status="Approved", applicable_approvals_status="Approved",
            buyer_availability_status="Confirmed")
        decided = decide_recovery_assessment(self.db, assessment_id=assessment.id,
            administrator_user_id=self.admin.id, decision="Approved", note="SIMULATED manual review")
        self.assertEqual(decided.approval_status, "Approved")

    def test_recovery_output_and_inventory_bounds(self):
        with self.assertRaisesRegex(ValueError, "cannot exceed"):
            create_recovery_assessment(self.db, created_by_user_id=self.supplier.id,
                pond_pk=self.pond.id, estimated_recoverable_tonnes=50, expected_usable_tonnes=51,
                excavation_cost=0, processing_cost=0, testing_cost=0, transport_cost=0,
                expected_selling_price_per_tonne=0)
        with self.assertRaisesRegex(ValueError, "current recorded inventory"):
            create_recovery_assessment(self.db, created_by_user_id=self.supplier.id,
                pond_pk=self.pond.id, estimated_recoverable_tonnes=701, expected_usable_tonnes=600,
                excavation_cost=0, processing_cost=0, testing_cost=0, transport_cost=0,
                expected_selling_price_per_tonne=0)

    def test_recovery_assessment_links_step6_cost_estimate(self):
        plant = add_plant(self.db, supplier_id=self.supplier.id, name="SIMULATED recovery plant", location="SIM area")
        batch = AshBatch(batch_id="SIM-RECOVERY-BATCH", power_plant=plant.name,
            ash_type="SIMULATED FLY ASH", quantity_tonnes=100,
            production_date=date.today(), description="SIMULATED Step 6 comparison fixture")
        self.db.add(batch); self.db.commit()
        listing = publish_listing(self.db, supplier_id=self.supplier.id, plant_id=plant.id,
            batch_pk=batch.id, quantity=100, price=50, minimum_order=1,
            availability_date=date.today(), delivery_conditions="SIMULATED buyer delivery")
        requirement = add_requirement(self.db, buyer_id=self.buyer.id,
            ash_type="SIMULATED FLY ASH", application="SIMULATED application",
            quantity=20, delivery_location="SIMULATED delivery")
        baseline = save_cost_estimate(self.db, created_by_user_id=self.buyer.id,
            requirement_id=requirement.id, listing_id=listing.id, distance_km=25,
            vehicle_capacity_tonnes=10, cost_per_trip=100)
        assessment = create_recovery_assessment(self.db, created_by_user_id=self.supplier.id,
            pond_pk=self.pond.id, estimated_recoverable_tonnes=20, expected_usable_tonnes=15,
            excavation_cost=100, processing_cost=50, testing_cost=20, transport_cost=30,
            expected_selling_price_per_tonne=25,
            marketplace_cost_estimate_id=baseline.id)
        self.assertEqual(assessment.marketplace_cost_estimate_id, baseline.id)

    def test_inspection_creates_follow_up_alert(self):
        row = record_inspection(self.db, created_by_user_id=self.supplier.id,
            pond_pk=self.pond.id, inspection_id="SIM-INSPECT-01", inspection_date=date.today(),
            inspector="SIMULATED inspector", inspection_status="Attention required",
            visible_dust_observations="SIMULATED observation only",
            follow_up_action="SIMULATED review action", follow_up_due_date=date.today() + timedelta(days=3))
        self.assertEqual(self.pond.last_inspection_date, date.today())
        alert = self.db.scalar(select(EnvironmentalAlert).where(EnvironmentalAlert.source_record_id == row.id))
        self.assertEqual(alert.alert_type, "Inspection follow-up")
        self.assertIn("do not prove contamination", alert.message)

    def test_duplicate_inspection_id_is_rejected(self):
        kwargs = dict(created_by_user_id=self.supplier.id, pond_pk=self.pond.id,
            inspection_id="SIM-DUP-INSPECT", inspection_date=date.today(),
            inspector="SIMULATED inspector", inspection_status="Normal observation")
        record_inspection(self.db, **kwargs)
        with self.assertRaisesRegex(ValueError, "unique"):
            record_inspection(self.db, **kwargs)

    def test_site_specific_limit_triggers_alert_without_claiming_verification(self):
        limit = configure_measurement_limit(self.db, administrator_user_id=self.admin.id,
            pond_pk=self.pond.id, parameter_name="SIMULATED conductivity", measurement_unit="uS/cm",
            comparison_operator="above", limit_value=500,
            approved_procedure_reference="SIMULATED approved procedure 7A")
        row = record_measurement(self.db, recorded_by_user_id=self.supplier.id,
            pond_pk=self.pond.id, parameter_name="SIMULATED conductivity", measured_value=700,
            measurement_unit="uS/cm", sampling_location="SIMULATED well A",
            method="SIMULATED field/lab method", measurement_date=date.today())
        self.assertFalse(row.is_verified)
        self.assertEqual(row.verification_status, "Pending")
        alert = self.db.scalar(select(EnvironmentalAlert).where(EnvironmentalAlert.alert_type == "Measurement outside configured limit"))
        self.assertIn("Verification: Pending", alert.message)
        self.assertEqual(limit.approved_procedure_reference, "SIMULATED approved procedure 7A")

    def test_limit_is_unit_specific_and_updated_not_duplicated(self):
        configure_measurement_limit(self.db, administrator_user_id=self.admin.id,
            pond_pk=self.pond.id, parameter_name="SIMULATED turbidity", measurement_unit="NTU",
            comparison_operator="above", limit_value=10, approved_procedure_reference="SIM procedure")
        updated = configure_measurement_limit(self.db, administrator_user_id=self.admin.id,
            pond_pk=self.pond.id, parameter_name="SIMULATED turbidity", measurement_unit="NTU",
            comparison_operator="above", limit_value=12, approved_procedure_reference="SIM revised procedure")
        self.assertEqual(self.db.scalar(select(EnvironmentalMonitoringLimit.id).where(EnvironmentalMonitoringLimit.pond_pk == self.pond.id)), updated.id)
        record_measurement(self.db, recorded_by_user_id=self.supplier.id, pond_pk=self.pond.id,
            parameter_name="SIMULATED turbidity", measured_value=50, measurement_unit="mg/L",
            sampling_location="SIM site", method="SIM method", measurement_date=date.today())
        self.assertEqual(self.db.scalar(select(EnvironmentalAlert.id).where(EnvironmentalAlert.alert_type == "Measurement outside configured limit")), None)

    def test_missing_periodic_inspection_alert_uses_configured_interval(self):
        alerts = refresh_pond_alerts(self.db, self.pond.id, today=date.today() + timedelta(days=31))
        self.assertTrue(any(x.alert_type == "Inspection overdue" for x in alerts))

    def test_supplier_cannot_write_to_another_suppliers_pond(self):
        other = register_user(self.db, email="other-pond-supplier@example.test", password="SIMULATED-password-123",
            role="Supplier", company_name="SIMULATED Other Operator")
        with self.assertRaisesRegex(ValueError, "outside your account scope"):
            record_inventory(self.db, pond_pk=self.pond.id, recorded_by_user_id=other.id,
                record_date=date.today(), inflow_tonnes=1, source_information="SIM record")


if __name__ == "__main__":
    unittest.main()

"""Step 6 calculations and persistence with explicitly simulated data."""
import unittest
from datetime import date

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from cost_optimization import (
    calculate_delivered_cost, calculate_processing_economics,
    compare_transport_quotations, create_transport_quotation,
    save_cost_estimate, save_transporter_profile,
)
from database.connection import Base
from database.marketplace_models import TransportQuotation
from database.models import AshBatch
from marketplace import add_plant, add_requirement, publish_listing, register_user


class CostOptimizationTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False)
        self.db = self.Session()
        self.supplier = register_user(self.db, email="supplier-cost@example.test", password="SIMULATED-password-123",
            role="Supplier", company_name="SIMULATED Ash Supplier", location="SIMULATED Origin")
        self.buyer = register_user(self.db, email="buyer-cost@example.test", password="SIMULATED-password-123",
            role="Buyer", company_name="SIMULATED Buyer", location="SIMULATED Destination")
        self.transporter1 = register_user(self.db, email="carrier1@example.test", password="SIMULATED-password-123",
            role="Transporter", company_name="SIMULATED Carrier One")
        self.transporter2 = register_user(self.db, email="carrier2@example.test", password="SIMULATED-password-123",
            role="Transporter", company_name="SIMULATED Carrier Two")
        plant = add_plant(self.db, supplier_id=self.supplier.id, name="SIMULATED Plant", location="SIMULATED Origin")
        self.batch = AshBatch(batch_id="SIM-COST-001", power_plant=plant.name, ash_type="SIMULATED FLY ASH",
            quantity_tonnes=600, production_date=date.today(), description="SIMULATED test fixture")
        self.db.add(self.batch); self.db.commit()
        self.listing = publish_listing(self.db, supplier_id=self.supplier.id, plant_id=plant.id,
            batch_pk=self.batch.id, quantity=600, price=40, minimum_order=1,
            availability_date=date.today(), delivery_conditions="SIMULATED delivery")
        self.requirement = add_requirement(self.db, buyer_id=self.buyer.id, ash_type="SIMULATED FLY ASH",
            application="SIMULATED application", quantity=300, delivery_location="SIMULATED Destination")

    def tearDown(self):
        self.db.close(); Base.metadata.drop_all(self.engine); self.engine.dispose()

    def test_300_tonnes_with_30_tonne_vehicle_is_10_trips(self):
        result = calculate_delivered_cost(quantity_tonnes=300, material_price_per_tonne=40,
            distance_km=100, vehicle_capacity_tonnes=30, cost_per_trip=500)
        self.assertEqual(result.number_of_trips, 10)
        self.assertEqual(result.material_cost, 12000)
        self.assertEqual(result.transport_cost, 5000)
        self.assertEqual(result.total_delivered_cost, 17000)
        self.assertAlmostEqual(result.delivered_cost_per_tonne, 56.6666667)

    def test_500_tonnes_capacity_changes_trip_count(self):
        small = calculate_delivered_cost(quantity_tonnes=500, material_price_per_tonne=0, distance_km=100,
            vehicle_capacity_tonnes=30, cost_per_trip=1)
        large = calculate_delivered_cost(quantity_tonnes=500, material_price_per_tonne=0, distance_km=100,
            vehicle_capacity_tonnes=50, cost_per_trip=1)
        self.assertEqual((small.number_of_trips, large.number_of_trips), (17, 10))

    def test_handling_processing_testing_and_other_costs_are_separate(self):
        result = calculate_delivered_cost(quantity_tonnes=300, material_price_per_tonne=40,
            distance_km=100, vehicle_capacity_tonnes=30, cost_per_trip=500,
            loading_per_trip=20, unloading_per_trip=30, processing_cost_per_tonne=10,
            testing_cost=600, other_per_trip=5, other_total=100)
        self.assertEqual((result.loading_cost, result.unloading_cost), (200, 300))
        self.assertEqual(result.processing_cost, 3000)
        self.assertEqual(result.testing_cost, 600)
        self.assertEqual(result.other_cost, 150)
        self.assertEqual(result.total_delivered_cost, 21250)

    def test_cost_per_kilometre_multiplies_manual_distance(self):
        result = calculate_delivered_cost(quantity_tonnes=60, material_price_per_tonne=40,
            distance_km=125, vehicle_capacity_tonnes=30, cost_per_km=4)
        self.assertEqual(result.transport_cost, 1000)

    def test_quotation_comparison_uses_delivered_cost_not_shortest_distance(self):
        q_near = TransportQuotation(id=1, status="Available", quantity_tonnes=300, distance_km=20,
            vehicle_capacity_tonnes=30, cost_per_trip=900, cost_per_km=None, loading_per_trip=0,
            unloading_per_trip=0, other_charges_per_trip=0)
        q_far = TransportQuotation(id=2, status="Available", quantity_tonnes=300, distance_km=100,
            vehicle_capacity_tonnes=50, cost_per_trip=400, cost_per_km=None, loading_per_trip=0,
            unloading_per_trip=0, other_charges_per_trip=0)
        ranked = compare_transport_quotations([q_near, q_far], material_price_per_tonne=40)
        self.assertEqual(ranked[0]["quotation"].id, 2)
        self.assertEqual(ranked[0]["breakdown"].number_of_trips, 6)

    def test_invalid_missing_or_double_transport_rate_is_rejected(self):
        args = dict(quantity_tonnes=1, material_price_per_tonne=1, distance_km=1, vehicle_capacity_tonnes=1)
        with self.assertRaisesRegex(ValueError, "exactly one"):
            calculate_delivered_cost(**args)
        with self.assertRaisesRegex(ValueError, "exactly one"):
            calculate_delivered_cost(**args, cost_per_trip=1, cost_per_km=1)
        with self.assertRaisesRegex(ValueError, "greater than zero"):
            calculate_delivered_cost(**{**args, "vehicle_capacity_tonnes": 0}, cost_per_trip=1)

    def test_processing_financials_keep_retesting_required(self):
        result = calculate_processing_economics(input_quantity_tonnes=100,
            current_unprocessed_price_per_tonne=40, processing_cost_per_tonne=8,
            expected_usable_output_tonnes=90, additional_testing_cost=200,
            estimated_post_processing_price_per_tonne=60)
        self.assertEqual(result.current_gross_revenue, 4000)
        self.assertEqual(result.projected_revenue, 5400)
        self.assertEqual(result.projected_net_return, 4400)
        self.assertEqual(result.net_uplift_vs_unprocessed, 400)
        self.assertEqual(result.retesting_status, "Retesting required")
        with self.assertRaisesRegex(ValueError, "cannot exceed"):
            calculate_processing_economics(input_quantity_tonnes=10,
                current_unprocessed_price_per_tonne=1, processing_cost_per_tonne=1,
                expected_usable_output_tonnes=11, additional_testing_cost=0,
                estimated_post_processing_price_per_tonne=1)

    def test_transporter_profile_and_requirement_quote_persistence(self):
        profile = save_transporter_profile(self.db, user_id=self.transporter1.id,
            company_name="SIMULATED Carrier One", contact_details="SIMULATED contact",
            starting_location="SIMULATED Origin", service_locations=["SIMULATED Destination"],
            vehicle_type="SIMULATED tipper", vehicle_capacity_tonnes=30, cost_per_km=3)
        quote = create_transport_quotation(self.db, actor_user_id=self.transporter1.id,
            requirement_id=self.requirement.id, listing_id=self.listing.id,
            origin="SIMULATED Origin", destination="SIMULATED Destination", distance_km=80,
            vehicle_type="ignored by profile", vehicle_capacity_tonnes=1, cost_per_trip=500,
            transporter_id=profile.id)
        self.assertEqual(quote.vehicle_capacity_tonnes, 30)
        self.assertEqual(quote.number_of_trips, 10)
        self.assertEqual(quote.destination, "SIMULATED Destination")

    def test_cost_estimate_persists_buyer_landed_cost_and_supplier_net(self):
        estimate = save_cost_estimate(self.db, created_by_user_id=self.buyer.id,
            requirement_id=self.requirement.id, listing_id=self.listing.id,
            distance_km=100, vehicle_capacity_tonnes=30, cost_per_trip=500,
            supplier_applicable_costs=2500, baseline_delivered_cost=20000)
        self.assertEqual(estimate.total_delivered_cost, 17000)
        self.assertAlmostEqual(estimate.delivered_cost_per_tonne, 56.6666667)
        self.assertEqual(estimate.supplier_gross_revenue, 12000)
        self.assertEqual(estimate.supplier_estimated_net_return, 9500)
        self.assertEqual(estimate.potential_savings, 3000)

    def test_transport_quote_rejects_missing_destination_and_inadequate_listing(self):
        with self.assertRaisesRegex(ValueError, "destination"):
            create_transport_quotation(self.db, actor_user_id=self.supplier.id,
                requirement_id=self.requirement.id, listing_id=self.listing.id,
                origin="SIMULATED Origin", destination="Elsewhere", distance_km=10,
                vehicle_type="SIMULATED truck", vehicle_capacity_tonnes=30, cost_per_trip=10)


if __name__ == "__main__":
    unittest.main()

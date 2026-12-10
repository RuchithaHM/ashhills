"""Shipment-view, map selection, and filtering tests over existing records."""
import unittest
from datetime import date, datetime, timedelta
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database.connection import Base
from database.marketplace_models import (
    BuyerEnquiry,
    BuyerRequirement,
    MarketplaceListing,
    MarketplacePlant,
    MarketplaceUser,
    OrderFulfillmentEvent,
    PurchaseOrder,
    TransportQuotation,
    Transporter,
)
from database.models import AshBatch
from logistics_tracking import (
    DEMO_TAG,
    build_deck,
    build_site_markers,
    build_shipments,
    filter_shipments,
    parse_osrm_route,
    regional_coordinates,
    selected_shipment_id,
    shipment_status,
)


class LogisticsTrackingTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False)
        self.db = self.Session()

    def tearDown(self):
        self.db.close()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def test_osrm_response_requires_valid_geojson_distance_and_duration(self):
        route = parse_osrm_route({
            "code": "Ok",
            "routes": [{
                "distance": 125000,
                "duration": 7200,
                "geometry": {"type": "LineString", "coordinates": [[79.09, 21.15], [80.0, 22.0]]},
            }],
        })
        self.assertEqual(route["status"], "calculated")
        self.assertEqual(route["geometry"], [[79.09, 21.15], [80.0, 22.0]])
        self.assertEqual(route["distance_km"], 125)
        self.assertEqual(route["duration_minutes"], 120)

    def test_osrm_failure_never_returns_route_geometry(self):
        for payload in (
            {"code": "NoRoute", "routes": []},
            {"code": "Ok", "routes": [{"distance": 50, "duration": 10, "geometry": {"type": "Point", "coordinates": [79, 21]}}]},
        ):
            with self.subTest(payload=payload):
                route = parse_osrm_route(payload)
                self.assertEqual(route["status"], "unavailable")
                self.assertNotIn("geometry", route)

    def test_status_mapping_covers_all_tracker_states(self):
        today = date.today()
        self.assertEqual(shipment_status("Pending confirmation", today + timedelta(days=4), None, None, today=today), "Awaiting dispatch")
        self.assertEqual(shipment_status("Dispatched", today + timedelta(days=4), today, None, today=today), "Dispatched")
        self.assertEqual(shipment_status("Dispatched", today + timedelta(days=4), today - timedelta(days=1), None, today=today), "In transit")
        self.assertEqual(shipment_status("Processing", today - timedelta(days=1), None, None, today=today), "Delayed")
        self.assertEqual(shipment_status("Delivered", today - timedelta(days=1), today - timedelta(days=3), today - timedelta(days=2), today=today), "Delivered")

    def test_unknown_location_is_not_assigned_a_guessed_coordinate(self):
        self.assertIsNone(regional_coordinates("SIMULATED PLACE WITHOUT A CITY"))
        self.assertEqual(
            regional_coordinates("Nagpur Industrial Zone", entity_key="demo", simulated=True)["coordinate_label"],
            "SIMULATED DEMO regional map anchor · not a facility coordinate",
        )

    def test_marker_selection_and_status_plant_buyer_date_filters(self):
        today = date.today()
        orders = [
            SimpleNamespace(id=1, created_at=datetime.combine(today - timedelta(days=4), datetime.min.time())),
            SimpleNamespace(id=2, created_at=datetime.combine(today - timedelta(days=1), datetime.min.time())),
        ]
        rows = [
            {"shipment_id": "SHP-1", "status": "Delivered", "plant": "Plant A", "buyer": "Buyer A", "dispatch_date": today - timedelta(days=3), "order": orders[0]},
            {"shipment_id": "SHP-2", "status": "Delayed", "plant": "Plant B", "buyer": "Buyer B", "dispatch_date": None, "order": orders[1]},
        ]
        filtered = filter_shipments(
            rows,
            statuses=["Delayed"],
            plant="Plant B",
            buyer="Buyer B",
            date_range=(today - timedelta(days=2), today),
        )
        self.assertEqual([row["shipment_id"] for row in filtered], ["SHP-2"])

        chart_state = SimpleNamespace(selection=SimpleNamespace(objects={
            "shipment-markers": [{"shipment_id": "SHP-2"}],
        }))
        self.assertEqual(selected_shipment_id(chart_state), "SHP-2")

    def test_database_order_is_joined_to_batch_buyer_quote_cost_and_delivery(self):
        supplier = MarketplaceUser(
            email="supplier-logistics@example.test", password_hash="fixture", role="Supplier",
            company_name="SIMULATED Supplier", location="Vidarbha, Maharashtra",
        )
        buyer = MarketplaceUser(
            email="buyer-logistics@example.test", password_hash="fixture", role="Buyer",
            company_name="SIMULATED Buyer", location="Nagpur Industrial Zone",
        )
        transporter_user = MarketplaceUser(
            email="carrier-logistics@example.test", password_hash="fixture", role="Transporter",
            company_name="SIMULATED Carrier",
        )
        self.db.add_all([supplier, buyer, transporter_user])
        self.db.flush()
        plant = MarketplacePlant(supplier_id=supplier.id, name="SIMULATED Plant", location="Vidarbha, Maharashtra")
        transporter = Transporter(
            user_id=transporter_user.id, company_name="SIMULATED Haulage", contact_details="SIMULATED",
            starting_location="Nagpur", service_locations_json="[]", vehicle_type="Bulk tipper",
            vehicle_capacity_tonnes=10, cost_per_km=2, quoted_trip_cost=None,
        )
        batch = AshBatch(
            batch_id="SIM-DEMO-ASH-001", power_plant="SIMULATED Plant", ash_type="SIMULATED F fly ash",
            quantity_tonnes=200, production_date=date.today() - timedelta(days=10),
            description=f"{DEMO_TAG}; test fixture",
        )
        self.db.add_all([plant, transporter, batch])
        self.db.flush()
        listing = MarketplaceListing(
            supplier_id=supplier.id, plant_id=plant.id, batch_pk=batch.id,
            quantity_tonnes=100, price_per_tonne=100, minimum_order_tonnes=1,
            availability_date=date.today(), delivery_conditions=f"{DEMO_TAG}; fixture",
        )
        requirement = BuyerRequirement(
            buyer_id=buyer.id, ash_type=batch.ash_type, application="SIMULATED application",
            required_quantity=20, specification_id=None, delivery_location="Angul Works District",
            max_delivered_cost=5000, delivery_date=None,
        )
        self.db.add_all([listing, requirement])
        self.db.flush()
        enquiry = BuyerEnquiry(
            buyer_id=buyer.id, supplier_id=supplier.id, listing_id=listing.id,
            requested_quantity=20, proposed_price=100, message=f"{DEMO_TAG}; enquiry",
            status="Accepted",
        )
        self.db.add(enquiry)
        self.db.flush()
        order = PurchaseOrder(
            enquiry_id=enquiry.id, buyer_id=buyer.id, supplier_id=supplier.id,
            listing_id=listing.id, batch_pk=batch.id, agreed_quantity=20,
            agreed_price=100, total_material_cost=2000, delivery_location="Angul Works District",
            expected_delivery_date=date.today(), status="Delivered",
        )
        self.db.add(order)
        self.db.flush()
        quote = TransportQuotation(
            quoted_by_user_id=transporter_user.id, transporter_id=transporter.id,
            supplier_id=supplier.id, buyer_id=buyer.id, batch_pk=batch.id,
            listing_id=listing.id, requirement_id=requirement.id,
            origin="SIMULATED Nagpur", destination="SIMULATED Angul Works District",
            distance_km=200, quantity_tonnes=20, vehicle_type="Bulk tipper",
            vehicle_capacity_tonnes=10, number_of_trips=2, cost_per_trip=None,
            cost_per_km=2, loading_per_trip=10, unloading_per_trip=15,
            other_charges_per_trip=2,
        )
        self.db.add(quote)
        self.db.flush()
        self.db.add_all([
            OrderFulfillmentEvent(
                purchase_order_id=order.id, event_type="Dispatch", quantity_tonnes=20,
                recorded_by_user_id=supplier.id, occurred_at=datetime.now() - timedelta(days=1),
                notes=f"{DEMO_TAG}; dispatch",
            ),
            OrderFulfillmentEvent(
                purchase_order_id=order.id, event_type="Delivery confirmation", quantity_tonnes=20,
                recorded_by_user_id=buyer.id, occurred_at=datetime.now(),
                notes=f"{DEMO_TAG}; delivery",
            ),
        ])
        self.db.commit()

        shipments = build_shipments(self.db, buyer)
        self.assertEqual(len(shipments), 1)
        row = shipments[0]
        self.assertEqual(row["shipment_id"], f"SHP-SIM-{order.id:04d}")
        self.assertEqual(row["batch_id"], batch.batch_id)
        self.assertEqual(row["transporter"], "SIMULATED Haulage")
        self.assertEqual(row["status"], "Delivered")
        self.assertEqual(row["route_distance_km"], 200)
        self.assertAlmostEqual(row["transport_cost"], 854)
        self.assertAlmostEqual(row["transport_cost_per_tonne"], 42.7)
        route = {"status": "calculated", "geometry": [[79.09, 21.15], [80.0, 22.0], [85.09556, 20.83806]], "distance_km": 410, "duration_minutes": 520}
        no_route_deck = build_deck(shipments)
        self.assertNotIn("shipment-routes", {layer.id for layer in no_route_deck.layers})
        deck = build_deck(shipments, routes_by_shipment={row["shipment_id"]: route for row in shipments})
        route_layer = next(layer for layer in deck.layers if layer.id == "shipment-routes")
        self.assertEqual(route_layer.data[0]["path"], route["geometry"])
        self.assertIsNotNone(deck)
        layer_ids = {layer.id for layer in deck.layers}
        self.assertIn("shipment-routes", layer_ids)
        self.assertIn("shipment-markers", layer_ids)
        facilities = [row for row in build_site_markers(shipments) if row["category"] == "Processing facility"]
        self.assertEqual(len(facilities), 3)
        self.assertTrue(all("SIMULATED" in row["label"] for row in facilities))


if __name__ == "__main__":
    unittest.main()

"""Isolated end-to-end marketplace checks using explicitly simulated records."""
import unittest
from datetime import date, timedelta

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from database.connection import Base
from database.marketplace_models import MarketplaceListing, OrderFulfillmentEvent, PurchaseOrder
from database.models import AshBatch
from database.operations import (
    add_specification_requirement, create_specification, record_laboratory_result,
    register_sample, update_result_verification,
)
from marketplace import (
    add_plant, add_requirement, authenticate, available_listing_quantity, create_purchase_order,
    find_matches, publish_listing, register_user, respond_to_enquiry,
    send_enquiry, set_enquiry_status, update_order_status,
)


class MarketplaceWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False, autocommit=False)
        self.session = self.Session()
        self.supplier = register_user(self.session, email="supplier@example.test", password="supplier-test-password",
            role="Supplier", company_name="SIMULATED Plant Co", location="SIMULATED West")
        self.buyer = register_user(self.session, email="buyer@example.test", password="buyer-test-password",
            role="Buyer", company_name="SIMULATED Cement Co", location="SIMULATED Central")
        self.assertIsNotNone(authenticate(self.session,"supplier@example.test","supplier-test-password"))
        self.assertIsNone(authenticate(self.session,"supplier@example.test","incorrect-password"))
        self.plant = add_plant(self.session,supplier_id=self.supplier.id,name="SIMULATED Plant",location="SIMULATED West")
        batch=AshBatch(batch_id="SIM-ASH-001",power_plant=self.plant.name,ash_type="SIMULATED FLY ASH",
            quantity_tonnes=100,production_date=date.today()-timedelta(days=2),description="SIMULATED TEST DATA")
        self.session.add(batch); self.session.commit(); self.batch=batch
        sample=register_sample(self.session,batch_id=batch.batch_id,collection_date=date.today()-timedelta(days=1),
            sampling_method="SIMULATED composite",collector="SIMULATED collector",laboratory="SIMULATED lab")
        self.sample=sample
        self.spec=create_specification(self.session,application_name="SIMULATED Cement",specification_name="SIMULATED Buyer Limits",buyer_name=self.buyer.company_name)
        add_specification_requirement(self.session,specification_id=self.spec.id,parameter_name="Fineness",measurement_unit="%",comparison_operator="min",minimum_value=70)
        self.listing=publish_listing(self.session,supplier_id=self.supplier.id,plant_id=self.plant.id,batch_pk=batch.id,
            quantity=80,price=50,minimum_order=10,availability_date=date.today(),
            delivery_conditions="SIMULATED Central delivery included")
        self.requirement=add_requirement(self.session,buyer_id=self.buyer.id,ash_type="SIMULATED FLY ASH",
            application="SIMULATED Cement",quantity=20,delivery_location="SIMULATED Central",
            specification_id=self.spec.id,max_delivered_cost=60)

    def tearDown(self):
        self.session.close(); Base.metadata.drop_all(self.engine); self.engine.dispose()

    def test_full_enquiry_order_and_delivery_flow(self):
        # Unverified quality is never presented as a suitable recommendation.
        result=record_laboratory_result(self.session,sample_id=self.sample.sample_id,parameter_name="Fineness",
            measured_value=75,measurement_unit="%",test_date=date.today(),laboratory="SIMULATED lab")
        matches=find_matches(self.session,self.requirement.id)
        self.assertFalse(matches[0]["eligible"])
        self.assertIn("Unverified", " ".join(matches[0]["quality_failures"]))
        update_result_verification(self.session,result_id=result.id,verification_status="Verified",reviewer="SIMULATED reviewer")
        matches=find_matches(self.session,self.requirement.id)
        self.assertTrue(matches[0]["eligible"])
        insufficient=add_requirement(self.session,buyer_id=self.buyer.id,ash_type="SIMULATED FLY ASH",
            application="SIMULATED Cement",quantity=120,delivery_location="SIMULATED Central",
            specification_id=self.spec.id)
        shortfall=find_matches(self.session,insufficient.id)[0]
        self.assertFalse(shortfall["eligible"])
        self.assertEqual(shortfall["shortfall"],40)
        result.measured_value=65
        self.session.commit()
        failed=find_matches(self.session,self.requirement.id)[0]
        self.assertFalse(failed["eligible"])
        self.assertIn("Failed", " ".join(failed["quality_failures"]))
        result.measured_value=75
        self.session.commit()

        # Listing more batch tonnes than the registered inventory is blocked.
        with self.assertRaisesRegex(ValueError,"unlisted"):
            publish_listing(self.session,supplier_id=self.supplier.id,plant_id=self.plant.id,batch_pk=self.batch.id,
                quantity=21,price=50,minimum_order=1,availability_date=date.today())
        enquiry=send_enquiry(self.session,buyer_id=self.buyer.id,listing_id=self.listing.id,quantity=20,
            proposed_price=48,message="SIMULATED purchase enquiry")
        response=respond_to_enquiry(self.session,enquiry_id=enquiry.id,supplier_id=self.supplier.id,
            available_quantity=20,quoted_price=49,delivery_conditions="SIMULATED delivered pricing")
        self.assertEqual(response.quoted_price,49)
        set_enquiry_status(self.session,enquiry_id=enquiry.id,user_id=self.buyer.id,status="Accepted")
        order=create_purchase_order(self.session,enquiry_id=enquiry.id,buyer_id=self.buyer.id,
            delivery_location="SIMULATED Central",expected_delivery_date=date.today()+timedelta(days=3))
        self.assertEqual(order.status,"Pending confirmation")
        self.assertEqual(order.total_material_cost,980)
        self.assertEqual(available_listing_quantity(self.session,self.listing.id),60)
        with self.assertRaisesRegex(ValueError,"Only the supplier"):
            update_order_status(self.session,order_id=order.id,user_id=self.buyer.id,status="Confirmed")
        update_order_status(self.session,order_id=order.id,user_id=self.supplier.id,status="Confirmed")
        update_order_status(self.session,order_id=order.id,user_id=self.supplier.id,status="Processing")
        update_order_status(self.session,order_id=order.id,user_id=self.supplier.id,status="Dispatched")
        with self.assertRaisesRegex(ValueError,"Only the buyer"):
            update_order_status(self.session,order_id=order.id,user_id=self.supplier.id,status="Delivered")
        update_order_status(self.session,order_id=order.id,user_id=self.buyer.id,status="Delivered")
        self.assertEqual(self.session.scalar(select(PurchaseOrder).where(PurchaseOrder.id==order.id)).status,"Delivered")
        events = self.session.scalars(select(OrderFulfillmentEvent).where(
            OrderFulfillmentEvent.purchase_order_id == order.id).order_by(OrderFulfillmentEvent.id)).all()
        self.assertEqual([event.event_type for event in events], ["Dispatch", "Delivery confirmation"])
        self.assertEqual([event.quantity_tonnes for event in events], [20, 20])
        # Delivered stock remains allocated; it cannot be listed a second time.
        self.assertEqual(self.session.get(MarketplaceListing,self.listing.id).quantity_tonnes,80)
        self.assertEqual(available_listing_quantity(self.session,self.listing.id),60)


if __name__ == "__main__":
    unittest.main()

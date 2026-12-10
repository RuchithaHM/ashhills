"""Isolated workflow tests using clearly labelled simulated values, never production data."""
import unittest
from datetime import date, timedelta
from urllib.parse import parse_qs, urlsplit

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from database.connection import Base
from database.connection import _apply_additive_migrations
from database.operations import (
    add_specification_requirement,
    create_specification,
    get_batch_by_id,
    get_batch_history,
    get_batch_evaluations,
    get_results_for_batch,
    record_laboratory_result,
    record_processing_event,
    register_batch,
    register_sample,
    update_result_verification,
)
from passport import build_passport_url, generate_qr_png, load_passport_data
from quality_evaluation import evaluate_batch
from seed_data import seed_simulated_specification


SIMULATED_MEASUREMENTS = {
    "Fineness": (72.0, "%"),
    "Loss on Ignition": (3.0, "%"),
}


class QualityWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine)
        self.batch = register_batch(
            self.session,
            power_plant="SIMULATED PLANT - TEST FIXTURE",
            ash_type="SIMULATED FLY ASH",
            quantity_tonnes=125.5,
            production_date=date.today() - timedelta(days=10),
            description="SIMULATED DATA ONLY; not a real batch.",
        )
        self.sample_one = register_sample(
            self.session,
            batch_id=self.batch.batch_id,
            collection_date=date.today() - timedelta(days=2),
            sampling_method="SIMULATED composite sampling",
            collector="Test Fixture Collector",
            laboratory="SIMULATED LAB - TEST FIXTURE",
            remarks="SIMULATED SAMPLE; not a real collection.",
        )
        self.sample_two = register_sample(
            self.session,
            batch_id=self.batch.batch_id,
            collection_date=date.today() - timedelta(days=1),
            sampling_method="SIMULATED grab sampling",
            collector="Test Fixture Collector",
            laboratory="SIMULATED LAB - TEST FIXTURE",
            remarks="SIMULATED SAMPLE; not a real collection.",
        )

    def tearDown(self):
        self.session.close()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def create_specification(self, *, processing=False, extra_requirement=False):
        specification = create_specification(
            self.session,
            application_name="SIMULATED example application",
            buyer_name="SIMULATED example buyer",
            specification_name="SIMULATED example limits - test only",
            description="SIMULATED test specification; not an external standard.",
            processing_recommended_on_failure=processing,
        )
        add_specification_requirement(
            self.session,
            specification_id=specification.id,
            parameter_name="Fineness",
            measurement_unit="%",
            comparison_operator="min",
            minimum_value=70.0,
        )
        add_specification_requirement(
            self.session,
            specification_id=specification.id,
            parameter_name="Loss on Ignition",
            measurement_unit="%",
            comparison_operator="max",
            maximum_value=5.0,
        )
        if extra_requirement:
            add_specification_requirement(
                self.session,
                specification_id=specification.id,
                parameter_name="Moisture content",
                measurement_unit="%",
                comparison_operator="max",
                maximum_value=1.0,
            )
        return specification

    def record_result(
        self,
        parameter_name,
        measured_value,
        unit="%",
        *,
        sample=None,
        verified=True,
    ):
        sample = sample or self.sample_one
        result = record_laboratory_result(
            self.session,
            sample_id=sample.sample_id,
            parameter_name=parameter_name,
            measured_value=measured_value,
            measurement_unit=unit,
            test_date=date.today(),
            laboratory="SIMULATED LAB - TEST FIXTURE",
            test_method="SIMULATED method reference",
            report_reference="SIMULATED REPORT - NOT REAL",
        )
        if verified:
            update_result_verification(
                self.session,
                result_id=result.id,
                verification_status="Verified",
                reviewer="SIMULATED reviewer",
            )
        return result

    def evaluate(self, specification):
        batch = get_batch_by_id(self.session, self.batch.batch_id)
        selected_specification = self.session.get(type(specification), specification.id)
        selected_specification.requirements
        return evaluate_batch(
            self.session,
            batch=batch,
            specification=selected_specification,
        )

    def test_batch_two_samples_multiple_results_and_verified_evaluation(self):
        self.record_result(
            "Fineness",
            SIMULATED_MEASUREMENTS["Fineness"][0],
            SIMULATED_MEASUREMENTS["Fineness"][1],
            sample=self.sample_one,
        )
        self.record_result(
            "Loss on Ignition",
            SIMULATED_MEASUREMENTS["Loss on Ignition"][0],
            SIMULATED_MEASUREMENTS["Loss on Ignition"][1],
            sample=self.sample_two,
        )
        results = get_results_for_batch(self.session, self.batch.batch_id)
        self.assertEqual(len(results), 2)
        self.assertEqual({result.sample.sample_id for result in results}, {
            self.sample_one.sample_id,
            self.sample_two.sample_id,
        })

        evaluation = self.evaluate(self.create_specification())
        self.assertEqual(evaluation.status, "Suitable for specified application")
        self.assertEqual({item.status for item in evaluation.parameters}, {"Passed"})
        self.assertEqual(
            {item.required_limit for item in evaluation.parameters},
            {">= 70 %", "<= 5 %"},
        )
        self.assertIn("not a universal standards certification", evaluation.explanation)

    def test_missing_result_is_incomplete_not_suitable(self):
        self.record_result("Fineness", SIMULATED_MEASUREMENTS["Fineness"][0])
        evaluation = self.evaluate(self.create_specification())
        self.assertEqual(evaluation.status, "Testing incomplete")
        self.assertEqual(
            {item.parameter_name for item in evaluation.parameters if item.status == "Missing"},
            {"Loss on Ignition"},
        )

    def test_no_test_results_are_pending(self):
        evaluation = self.evaluate(self.create_specification())
        self.assertEqual(evaluation.status, "Pending testing")

    def test_failed_parameter_and_configured_processing_recommendation(self):
        self.record_result("Fineness", SIMULATED_MEASUREMENTS["Fineness"][0])
        self.record_result("Loss on Ignition", 8.0, sample=self.sample_two)
        specification = self.create_specification(processing=True)
        evaluation = self.evaluate(specification)
        self.assertEqual(evaluation.status, "Requires processing")
        self.assertIn("1 verified required parameter(s)", evaluation.explanation)
        self.assertEqual(
            {item.status for item in evaluation.parameters},
            {"Passed", "Failed"},
        )

    def test_unverified_result_requires_follow_up(self):
        self.record_result("Fineness", 72.0, verified=False)
        self.record_result("Loss on Ignition", 3.0, sample=self.sample_two)
        evaluation = self.evaluate(self.create_specification())
        self.assertEqual(evaluation.status, "Further testing required")
        self.assertIn("Unverified", {item.status for item in evaluation.parameters})

    def test_wrong_unit_and_quality_hold_do_not_pass(self):
        self.record_result("Fineness", 72.0, unit="fraction")
        self.record_result("Loss on Ignition", 3.0, sample=self.sample_two)
        specification = self.create_specification()
        evaluation = self.evaluate(specification)
        self.assertEqual(evaluation.status, "Further testing required")
        self.assertEqual(evaluation.matching_score, 100.0)
        self.assertEqual(evaluation.score_coverage, 50.0)
        self.assertIn("Unit mismatch", {item.status for item in evaluation.parameters})

        self.batch.on_hold = True
        self.session.commit()
        evaluation = self.evaluate(specification)
        self.assertEqual(evaluation.status, "On hold")

    def test_weighted_score_is_explained_and_never_overrides_mandatory_failure(self):
        specification = create_specification(
            self.session,
            application_name="SIMULATED weighted application",
            buyer_name="SIMULATED buyer A",
            specification_name="SIMULATED weighted revision",
            description="SIMULATED test limits only; not an industrial standard.",
        )
        add_specification_requirement(
            self.session, specification_id=specification.id,
            parameter_name="Fineness", measurement_unit="%",
            comparison_operator="min", minimum_value=70, weight=3.0,
        )
        add_specification_requirement(
            self.session, specification_id=specification.id,
            parameter_name="Loss on Ignition", measurement_unit="%",
            comparison_operator="max", maximum_value=5, weight=1.0,
        )
        self.record_result("Fineness", 72.0)
        self.record_result("Loss on Ignition", 8.0, sample=self.sample_two)
        evaluation = self.evaluate(specification)
        self.assertEqual(evaluation.status, "Does not meet specified requirements")
        self.assertEqual(evaluation.matching_score, 75.0)
        self.assertEqual(evaluation.score_coverage, 100.0)
        self.assertIn("passed verified weight 3", evaluation.score_explanation)
        self.assertEqual({item.weight for item in evaluation.parameters}, {1.0, 3.0})
        saved = get_batch_evaluations(self.session, self.batch.id)[0]
        self.assertEqual(saved.matching_score, 75.0)
        self.assertIn("score never overrides", saved.score_explanation)
        self.assertEqual({item.weight for item in saved.parameters}, {1.0, 3.0})

    def test_score_coverage_exposes_missing_requirements(self):
        specification = self.create_specification()
        self.record_result("Fineness", 72.0)
        evaluation = self.evaluate(specification)
        self.assertEqual(evaluation.status, "Testing incomplete")
        self.assertEqual(evaluation.matching_score, 100.0)
        self.assertEqual(evaluation.score_coverage, 50.0)
        self.assertIn("score never", evaluation.score_explanation)

    def test_buyer_specific_limits_remain_independent(self):
        self.record_result("Fineness", 75.0)
        self.record_result("Loss on Ignition", 3.0, sample=self.sample_two)
        spec_a = self.create_specification()
        spec_b = create_specification(
            self.session,
            application_name="SIMULATED example application",
            buyer_name="SIMULATED stricter buyer",
            specification_name="SIMULATED stricter buyer limits",
        )
        add_specification_requirement(
            self.session, specification_id=spec_b.id,
            parameter_name="Fineness", measurement_unit="%",
            comparison_operator="min", minimum_value=80,
        )
        add_specification_requirement(
            self.session, specification_id=spec_b.id,
            parameter_name="Loss on Ignition", measurement_unit="%",
            comparison_operator="max", maximum_value=5,
        )
        self.assertEqual(self.evaluate(spec_a).status, "Suitable for specified application")
        self.assertEqual(self.evaluate(spec_b).status, "Does not meet specified requirements")

    def test_additive_migration_preserves_existing_rows(self):
        engine = create_engine("sqlite://")
        with engine.begin() as connection:
            connection.exec_driver_sql("CREATE TABLE application_specifications (id INTEGER PRIMARY KEY, application_name TEXT)")
            connection.exec_driver_sql("INSERT INTO application_specifications VALUES (1, 'SIMULATED existing row')")
            connection.exec_driver_sql("CREATE TABLE specification_requirements (id INTEGER PRIMARY KEY)")
            connection.exec_driver_sql("CREATE TABLE quality_evaluations (id INTEGER PRIMARY KEY)")
            connection.exec_driver_sql("CREATE TABLE evaluation_parameters (id INTEGER PRIMARY KEY)")
        _apply_additive_migrations(engine)
        with engine.connect() as connection:
            self.assertEqual(connection.exec_driver_sql("SELECT application_name FROM application_specifications WHERE id=1").scalar_one(), "SIMULATED existing row")
            for table, expected in {
                "application_specifications": {"industry_type", "reference", "additional_conditions"},
                "specification_requirements": {"weight", "required_verification_status"},
                "quality_evaluations": {"matching_score", "score_coverage", "score_explanation"},
                "evaluation_parameters": {"weight", "is_required"},
            }.items():
                columns = {row[1] for row in connection.exec_driver_sql(f'PRAGMA table_info("{table}")')}
                self.assertTrue(expected <= columns)
        engine.dispose()

    def test_simulated_specification_seed_is_labelled_and_idempotent(self):
        first = seed_simulated_specification(self.session)
        second = seed_simulated_specification(self.session)
        self.assertEqual(first.id, second.id)
        self.assertIn("SIMULATED", first.specification_name)
        self.assertIn("not an industrial limit", first.description.casefold())
        self.assertEqual(len(first.requirements), 2)

    def test_invalid_batch_quantity_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "greater than zero"):
            register_batch(
                self.session,
                power_plant="SIMULATED PLANT",
                ash_type="SIMULATED FLY ASH",
                quantity_tonnes=0,
                production_date=date.today(),
            )
        with self.assertRaisesRegex(ValueError, "Quantity is required"):
            register_batch(
                self.session,
                power_plant="SIMULATED PLANT",
                ash_type="SIMULATED FLY ASH",
                quantity_tonnes=None,
                production_date=date.today(),
            )

    def test_qr_link_targets_the_batch_passport_without_extra_query_data(self):
        url = build_passport_url(
            self.batch.batch_id,
            current_url="https://ashloop.example/scan-batch?internal=discard",
        )
        self.assertIsNotNone(url)
        parsed = urlsplit(url)
        self.assertEqual(parsed.path, "/quality-passport")
        self.assertEqual(parse_qs(parsed.query), {"batch_id": [self.batch.batch_id]})
        png = generate_qr_png(url)
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertIsNone(build_passport_url(self.batch.batch_id, current_url=None))
        with self.assertRaises(ValueError):
            generate_qr_png("not-a-real-url")

    def test_passport_lookup_and_traceability(self):
        self.record_result("Fineness", 72.0)
        passport = load_passport_data(self.session, self.batch.batch_id)
        self.assertEqual(passport["batch"].batch_id, self.batch.batch_id)
        self.assertEqual(len(passport["samples"]), 2)
        self.assertEqual(len(passport["results"]), 1)
        self.assertEqual(len(passport["history"]), 5)
        self.assertIsNone(load_passport_data(self.session, "ASH-INVALID"))

        event = record_processing_event(
            self.session,
            batch_id=self.batch.batch_id,
            processed_at=date.today(),
            description="SIMULATED processing event; not performed in reality.",
        )
        self.assertEqual(event.event_type, "processing")
        self.assertIn(
            "processing",
            {history.event_type for history in get_batch_history(self.session, self.batch.id)},
        )


if __name__ == "__main__":
    unittest.main()

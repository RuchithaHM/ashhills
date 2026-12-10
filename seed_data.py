"""Optional, explicitly simulated Step 4 specification for local demonstration."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from database.connection import SessionLocal, initialize_database
from database.models import ApplicationSpecification
from database.operations import add_specification_requirement, create_specification


DEMO_SPECIFICATION_NAME = "SIMULATED DEMO LIMITS v1 - NOT AN INDUSTRIAL STANDARD"


def seed_simulated_specification(session: Session) -> ApplicationSpecification:
    """Create one labelled example spec; never seeds batches or edits real records."""
    existing = session.scalar(select(ApplicationSpecification).where(
        ApplicationSpecification.specification_name == DEMO_SPECIFICATION_NAME,
        ApplicationSpecification.buyer_name == "SIMULATED DEMO BUYER",
    ))
    if existing:
        return existing
    specification = create_specification(
        session,
        application_name="Cement manufacturing",
        industry_type="SIMULATED demonstration only",
        buyer_name="SIMULATED DEMO BUYER",
        specification_name=DEMO_SPECIFICATION_NAME,
        reference="SIMULATED FIXTURE - no standards reference",
        description=(
            "Synthetic values for demonstrating the evaluator and weighted score only. "
            "Not an industrial limit, standard, buyer contract, or compliance claim. Replace "
            "with requirements verified by an authorized administrator before operational use."
        ),
        additional_conditions="SIMULATED data only; not for procurement or regulatory decisions.",
    )
    add_specification_requirement(
        session,
        specification_id=specification.id,
        parameter_name="Fineness",
        measurement_unit="%",
        comparison_operator="min",
        minimum_value=70.0,
        weight=3.0,
    )
    add_specification_requirement(
        session,
        specification_id=specification.id,
        parameter_name="Loss on Ignition",
        measurement_unit="%",
        comparison_operator="max",
        maximum_value=5.0,
        weight=1.0,
    )
    return specification


if __name__ == "__main__":
    initialize_database()
    with SessionLocal() as db_session:
        specification = seed_simulated_specification(db_session)
        print(f"Ready: {specification.specification_name}")
        print("Synthetic example only. It is not an industrial standard or suitability approval.")

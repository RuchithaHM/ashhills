"""Public-safe passport URL and QR-code helpers."""
import io
import os
from urllib.parse import urlencode, urlsplit, urlunsplit

import qrcode
from sqlalchemy.orm import Session

from database.models import AshBatch
from database.operations import (
    get_batch_by_id,
    get_batch_evaluations,
    get_batch_history,
    get_results_for_batch,
    get_samples_for_batch,
)


PASSPORT_ROUTE = "quality-passport"
APP_ROUTES = {
    "dashboard",
    "register-batch",
    "record-sample",
    "laboratory-results",
    "evaluate-quality",
    PASSPORT_ROUTE,
    "scan-batch",
    "application-specifications",
    "application-recommendations",
    "buyer-specific-matching",
    "matching-results",
    "matching-report",
}


def build_passport_url(
    batch_id: str,
    *,
    current_url: str | None,
    public_base_url: str | None = None,
) -> str | None:
    """Build a real app URL containing only the public batch identifier."""
    identifier = (batch_id or "").strip()
    raw_url = public_base_url or current_url
    if not identifier or not raw_url:
        return None

    try:
        parsed = urlsplit(raw_url.strip())
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.username is not None
            or parsed.password is not None
        ):
            return None
        path = parsed.path.rstrip("/")
        if public_base_url:
            last_segment = path.rsplit("/", 1)[-1]
            if last_segment in APP_ROUTES:
                path = path.rsplit("/", 1)[0]
        else:
            last_segment = path.rsplit("/", 1)[-1]
            if last_segment in APP_ROUTES:
                path = path.rsplit("/", 1)[0]
        passport_path = f"{path}/{PASSPORT_ROUTE}" if path else f"/{PASSPORT_ROUTE}"
        return urlunsplit(
            (
                parsed.scheme,
                parsed.netloc,
                passport_path,
                urlencode({"batch_id": identifier}),
                "",
            )
        )
    except (TypeError, ValueError):
        return None


def current_passport_url(batch_id: str, current_url: str | None) -> str | None:
    return build_passport_url(
        batch_id,
        current_url=current_url,
        public_base_url=os.environ.get("ASHLOOP_PUBLIC_URL"),
    )


def generate_qr_png(url: str) -> bytes:
    """Return a PNG encoding the supplied, already-validated passport URL."""
    if not url.startswith(("http://", "https://")):
        raise ValueError("QR codes can only be generated for an HTTP or HTTPS passport URL.")
    image = qrcode.make(url)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def load_passport_data(session: Session, batch_id: str) -> dict | None:
    batch: AshBatch | None = get_batch_by_id(session, batch_id)
    if batch is None:
        return None
    return {
        "batch": batch,
        "samples": get_samples_for_batch(session, batch.id),
        "results": get_results_for_batch(session, batch.batch_id),
        "evaluations": get_batch_evaluations(session, batch.id),
        "history": get_batch_history(session, batch.id),
    }

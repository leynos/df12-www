"""Attach per-request fields and render them as JSON with femtologging 0.2.0b1."""

import json
import typing as typ

from femtologging import (
    StreamHandlerBuilder,
    get_logger,
    log_context,
)


def _json_record(record: dict[str, object]) -> str:
    """Format the message and its structured fields as one JSON line."""
    metadata = typ.cast("dict[str, object]", record["metadata"])
    return json.dumps(
        {"message": record["message"], "fields": metadata["key_values"]},
        sort_keys=True,
    )


logger = get_logger("service.request")
logger.set_propagate(False)
handler = StreamHandlerBuilder.stdout().with_formatter(_json_record).build()
logger.add_handler(handler)
try:
    # Scoped fields follow the asyncio task; per-call fields win on collision.
    with log_context(route="/orders"):
        logger.info("request accepted", extra={"request_id": 42})
    if not logger.flush_handlers():
        message = "Logging did not flush"
        raise RuntimeError(message)
finally:
    logger.remove_handler(handler)
    handler.close()

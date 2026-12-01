"""Emit a first structured record with femtologging 0.2.0b1."""

import sys

from femtologging import (
    basicConfig,
    get_logger,
)

basicConfig(level="INFO", stream=sys.stdout)
logger = get_logger("survey.transport")
root = get_logger("root")

try:
    logger.info("record received", extra={"specimen": 42})
    # The record propagates to root, which owns the output.
    if not root.flush_handlers():
        message = "Logging did not flush"
        raise RuntimeError(message)
finally:
    root.clear_handlers()

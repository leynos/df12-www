"""Reuse a standard library handler through femtologging 0.2.0b1."""

import io
import logging

from femtologging import (
    StdlibHandlerAdapter,
    get_logger,
)

output = io.StringIO()
stdlib_handler = logging.StreamHandler(output)
stdlib_handler.setFormatter(
    logging.Formatter("%(levelname)s: %(message)s (inspector %(inspector)s)")
)
adapter = StdlibHandlerAdapter(stdlib_handler)
logger = get_logger("survey.adapter")
logger.set_propagate(False)
logger.add_handler(adapter)
try:
    # Structured fields become LogRecord attributes for the stdlib formatter.
    logger.info("interface inspection complete", extra={"inspector": "dinosaur"})
    if not logger.flush_handlers():
        message = "Logging did not flush"
        raise RuntimeError(message)
    expected = "INFO: interface inspection complete (inspector dinosaur)\n"
    if output.getvalue() != expected:
        message = "Adapter output does not match the expected record"
        raise RuntimeError(message)
    print(output.getvalue(), end="")
finally:
    logger.remove_handler(adapter)
    adapter.close()

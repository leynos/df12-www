"""Write one record to the console and a file with femtologging 0.2.0b1."""

from pathlib import Path
from tempfile import TemporaryDirectory

from femtologging import (
    FemtoFileHandler,
    FemtoStreamHandler,
    get_logger,
)

logger = get_logger("survey.output")
logger.set_propagate(False)
console = FemtoStreamHandler.stdout()

with TemporaryDirectory() as directory:
    path = Path(directory) / "survey.log"
    file_handler = FemtoFileHandler(str(path))
    for handler in (console, file_handler):
        logger.add_handler(handler)
    try:
        logger.info("sample prepared")
        if not logger.flush_handlers():
            message = "Logging did not flush"
            raise RuntimeError(message)
        if path.read_text() != "survey.output [INFO] sample prepared\n":
            message = "File output is missing the expected record"
            raise RuntimeError(message)
    finally:
        for handler in (console, file_handler):
            logger.remove_handler(handler)
            handler.close()

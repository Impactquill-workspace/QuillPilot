"""Structured logging setup."""

import logging
import sys


def configure_logging(debug: bool = False) -> None:
    """Configure root logger for backend and worker processes."""
    level = logging.DEBUG if debug else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)],
        force=True,
    )

"""Logging setup shared by the pipeline and the API."""

from __future__ import annotations

import logging

from delivery.config import settings


def get_logger(name: str) -> logging.Logger:
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=settings.log_level.upper(),
            format="%(asctime)s %(levelname)s %(name)s %(message)s",
        )
    return logging.getLogger(name)

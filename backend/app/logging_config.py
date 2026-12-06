"""Application logging. uvicorn only configures its own loggers, so ours get
a handler here. Output goes to stderr: journald (Quadlet) or `podman logs`
keeps it. Never log passwords, tokens or full email addresses."""

import logging
import os


def configure_logging() -> None:
    logger = logging.getLogger("dailyquest")
    if logger.handlers:  # already configured (e.g. module re-import in tests)
        return
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(levelname)s: [%(name)s] %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(os.environ.get("DQ_LOG_LEVEL", "INFO").upper())
    logger.propagate = False

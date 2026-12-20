"""Application logging. uvicorn only configures its own loggers, so ours get
a handler here. Output goes to stderr: journald (Quadlet) or `podman logs`
keeps it. Never log passwords, tokens or full email addresses."""

import logging
import os
import re

# Characters that could break a log line or fake a new one: ASCII and Latin-1
# control characters (line breaks, tabs, terminal escapes) and Unicode line
# separators. Printable text, accents included, is left alone.
_UNSAFE = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029]")


def _escape(char: re.Match) -> str:
    code = ord(char.group())
    return f"\\x{code:02x}" if code < 0x100 else f"\\u{code:04x}"


class SingleLineFormatter(logging.Formatter):
    """Prints every log message on one line, escaping control characters.

    Log messages contain values a visitor chose (a request path is decoded,
    so %0a becomes a real line break): printed as is, they could add a fake
    line to the security log. A traceback attached to the record is ours, not
    the visitor's, and keeps its line breaks."""

    def formatMessage(self, record: logging.LogRecord) -> str:
        return _UNSAFE.sub(_escape, super().formatMessage(record))


def configure_logging() -> None:
    logger = logging.getLogger("dailyquest")
    if logger.handlers:  # already configured (e.g. module re-import in tests)
        return
    handler = logging.StreamHandler()
    handler.setFormatter(SingleLineFormatter("%(levelname)s: [%(name)s] %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(os.environ.get("DQ_LOG_LEVEL", "INFO").upper())
    logger.propagate = False

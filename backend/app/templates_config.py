import os
from pathlib import Path

from fastapi.templating import Jinja2Templates

from app import __version__

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")

# Available in every template.
templates.env.globals["app_version"] = __version__
# Where testers send feedback and privacy requests (an email address). Unset →
# pages say to contact the person who invited them.
templates.env.globals["contact_email"] = os.environ.get("DQ_CONTACT_EMAIL", "").strip() or None

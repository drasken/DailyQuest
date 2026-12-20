"""Server-side admin commands. Run inside the app container, e.g.

    podman exec dailyquest python -m app.admin invite "Marco"
    podman exec dailyquest python -m app.admin invites
    podman exec dailyquest python -m app.admin list-users
    podman exec dailyquest python -m app.admin reset-password someone@example.com
    podman exec dailyquest python -m app.admin backup /app/data/backup-tmp.db
    podman exec dailyquest python -m app.admin purge

`restore` overwrites the live database: stop the app first (see README.org).
"""

import argparse
import secrets
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from sqlalchemy import func, select

from app import models  # noqa: F401 - registers every model
from app.db import DATABASE_URL, SessionLocal
from app.models.character import Character
from app.models.invite import Invite
from app.models.session import Session
from app.models.user import User
from app.security import hash_invite_code, hash_password, is_plausible_email, new_invite_code, normalize_email
from app.session_middleware import GUEST_RETENTION_DAYS, purge_stale_sessions_and_guests
from app.timeutil import utcnow


def _db_path() -> Path:
    if not DATABASE_URL.startswith("sqlite:///"):
        sys.exit(f"Only SQLite databases are supported, got {DATABASE_URL}")
    return Path(DATABASE_URL.removeprefix("sqlite:///"))


def list_users() -> int:
    with SessionLocal() as db:
        total = db.scalar(select(func.count(User.id)))
        registered = db.scalars(select(User).where(User.password_hash.is_not(None)).order_by(User.email)).all()
        guests = total - len(registered)
        with_character = db.scalar(select(func.count(Character.id)))
    print(f"{total} users: {len(registered)} registered, {guests} guests; {with_character} have a hero.")
    for user in registered:
        print(f"  {user.email}")
    return 0


def reset_password(email: str) -> int:
    """Set a random one-time password and log the user out everywhere. Give
    the password to the user privately; they change it in Settings."""
    with SessionLocal() as db:
        user = db.scalars(select(User).where(User.email == normalize_email(email))).first()
        if user is None:
            print(f"No registered user with email {email!r}.", file=sys.stderr)
            return 1
        password = secrets.token_urlsafe(12)
        user.password_hash = hash_password(password)
        db.query(Session).filter(Session.user_id == user.id).delete()
        db.commit()
    print(f"New password for {email}: {password}")
    print("All their sessions were ended. Ask them to change it in Settings.")
    return 0


def change_email(old: str, new: str) -> int:
    """Fix a mistyped email (there's no email confirmation, so a typo at sign-up
    locks the player out). Find the typo with list-users."""
    old, new = normalize_email(old), normalize_email(new)
    if not is_plausible_email(new):
        print(f"{new!r} doesn't look like an email address.", file=sys.stderr)
        return 1
    with SessionLocal() as db:
        user = db.scalars(select(User).where(User.email == old)).first()
        if user is None:
            print(f"No registered user with email {old!r}.", file=sys.stderr)
            return 1
        if db.scalars(select(User).where(User.email == new)).first() is not None:
            print(f"{new!r} is already used by another account.", file=sys.stderr)
            return 1
        user.email = new
        db.commit()
    print(f"Changed {old} to {new}. They log in with the new address and the same password.")
    return 0


# --- Invite codes -------------------------------------------------------------


def _date(moment) -> str:
    return moment.strftime("%Y-%m-%d %H:%M") if moment else "-"


def create_invite(note: str) -> int:
    """Print a new single-use code. Only its fingerprint is stored: copy it now."""
    note = note.strip()
    if len(note) > 100:
        print("The note must be at most 100 characters.", file=sys.stderr)
        return 1
    code = new_invite_code()
    with SessionLocal() as db:
        invite = Invite(code_hash=hash_invite_code(code), note=note)
        db.add(invite)
        db.commit()
        number = invite.id
    print(f"Invite {number} ({note or 'no note'}): {code}")
    print("Send it privately. It works once and can't be shown again.")
    return 0


def list_invites() -> int:
    with SessionLocal() as db:
        rows = db.execute(
            select(Invite, User.email).outerjoin(User, User.id == Invite.used_by).order_by(Invite.id)
        ).all()
    if not rows:
        print("No invites yet. Make one with: python -m app.admin invite NOTE")
        return 0
    counts = {"unused": 0, "used": 0, "cancelled": 0}
    for invite, _ in rows:
        counts[invite.state] += 1
    print(
        f"{len(rows)} invites: {counts['unused']} unused, {counts['used']} used, "
        f"{counts['cancelled']} cancelled. Times in UTC."
    )
    for invite, email in rows:
        if invite.state == "used":
            detail = f"used {_date(invite.used_at)} by {email or '(account deleted)'}"
        elif invite.state == "cancelled":
            detail = f"cancelled {_date(invite.cancelled_at)}"
        else:
            detail = "unused"
        print(f"  {invite.id:>3}  made {_date(invite.created_at)}  {invite.note or '-'}: {detail}")
    return 0


def cancel_invite(number: int) -> int:
    with SessionLocal() as db:
        invite = db.get(Invite, number)
        if invite is None:
            print(f"No invite {number}.", file=sys.stderr)
            return 1
        if invite.state != "unused":
            print(f"Invite {number} is already {invite.state}; nothing to cancel.", file=sys.stderr)
            return 1
        invite.cancelled_at = utcnow()
        db.commit()
    print(f"Invite {number} cancelled: its code no longer works.")
    return 0


def _check(conn: sqlite3.Connection, label: str) -> None:
    result = conn.execute("PRAGMA integrity_check").fetchone()[0]
    if result != "ok":
        raise SystemExit(f"{label} failed integrity check: {result}")
    has_version = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='alembic_version'").fetchone()
    if not has_version:
        raise SystemExit(f"{label} is not a DailyQuestRPG database (no alembic_version table).")


def backup(destination: str) -> int:
    """Consistent copy of the live database via SQLite's online backup API
    (safe while the app is running, unlike `cp` on a WAL database)."""
    dest = Path(destination)
    if dest.exists():
        sys.exit(f"{dest} already exists; refusing to overwrite.")
    # closing(): sqlite3's own context manager commits but doesn't close.
    with closing(sqlite3.connect(_db_path())) as src, closing(sqlite3.connect(dest)) as out:
        src.backup(out)
        out.execute("PRAGMA journal_mode=DELETE")  # a single self-contained file
        _check(out, "Backup")
    print(f"Backup written to {dest}")
    return 0


def restore(source: str) -> int:
    """Replace the live database with a backup. Stop the app first."""
    src_path = Path(source)
    if not src_path.is_file():
        sys.exit(f"{src_path} not found.")
    with closing(sqlite3.connect(f"{src_path.resolve().as_uri()}?mode=ro", uri=True)) as src:
        _check(src, "Source")
        with closing(sqlite3.connect(_db_path())) as live:
            src.backup(live)
            _check(live, "Restored database")
    print(f"Restored {src_path} into {_db_path()}. Start the app again.")
    return 0


def purge() -> int:
    """Delete expired sessions and the Guests nobody can reach any more
    (inactive for GUEST_RETENTION_DAYS). Same as at startup; run nightly."""
    sessions, guests = purge_stale_sessions_and_guests()
    print(f"Purged {sessions} expired sessions and {guests} guests inactive for {GUEST_RETENTION_DAYS}+ days.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.admin", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("invite", help="make a single-use invite code (the note is for you, e.g. a name)")
    p.add_argument("note", nargs="?", default="")
    sub.add_parser("invites", help="list invites and who used them (never the codes)")
    p = sub.add_parser("cancel-invite", help="stop an unused invite code from working")
    p.add_argument("number", type=int)
    sub.add_parser("list-users", help="count users and list registered emails")
    p = sub.add_parser("reset-password", help="set a one-time password for a registered user")
    p.add_argument("email")
    p = sub.add_parser("change-email", help="fix a mistyped email of a registered user")
    p.add_argument("old")
    p.add_argument("new")
    p = sub.add_parser("backup", help="write a consistent copy of the database")
    p.add_argument("destination")
    p = sub.add_parser("restore", help="replace the database with a backup (app stopped!)")
    p.add_argument("source")
    sub.add_parser("purge", help="delete expired sessions and inactive guests (also runs at startup)")
    args = parser.parse_args(argv)

    if args.command == "invite":
        return create_invite(args.note)
    if args.command == "invites":
        return list_invites()
    if args.command == "cancel-invite":
        return cancel_invite(args.number)
    if args.command == "change-email":
        return change_email(args.old, args.new)
    if args.command == "list-users":
        return list_users()
    if args.command == "reset-password":
        return reset_password(args.email)
    if args.command == "backup":
        return backup(args.destination)
    if args.command == "purge":
        return purge()
    return restore(args.source)


if __name__ == "__main__":
    sys.exit(main())

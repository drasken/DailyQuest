"""Invite codes (sign-up gate, report SEC15) and the admin commands around
them, plus change-email for mistyped addresses (report BUG7)."""

import re

import pytest
from conftest import make_client, register
from sqlalchemy.exc import IntegrityError

from app import admin, security
from app.db import SessionLocal
from app.models.invite import Invite
from app.models.user import User
from app.timeutil import utcnow

CODE = re.compile(r"Invite (\d+) \(.*\): ([A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4})")


def _invite(capsys, note="Marco"):
    assert admin.main(["invite", note]) == 0
    number, code = CODE.search(capsys.readouterr().out).groups()
    return int(number), code


# --- Codes ---------------------------------------------------------------------


def test_codes_are_random_readable_and_without_lookalikes():
    codes = {security.new_invite_code() for _ in range(200)}
    assert len(codes) == 200
    for code in codes:
        assert re.fullmatch(r"[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}", code)
        assert not set(code) & set("01OIL")


def test_typing_is_forgiving():
    fingerprint = security.hash_invite_code("K7QF-9M2X-TR4D")
    for typed in ("k7qf-9m2x-tr4d", " K7QF 9M2X TR4D ", "K7QF9M2XTR4D"):
        assert security.hash_invite_code(typed) == fingerprint
    assert security.hash_invite_code("K7QF-9M2X-TR4E") != fingerprint


# --- Admin: invite, invites, cancel-invite ------------------------------------------


def test_invite_stores_only_a_fingerprint(capsys):
    number, code = _invite(capsys)
    with SessionLocal() as db:
        invite = db.get(Invite, number)
        assert invite.note == "Marco" and invite.state == "unused"
        assert invite.code_hash == security.hash_invite_code(code)
        assert code not in invite.code_hash and security.normalize_invite_code(code) not in invite.code_hash


def test_invites_lists_states_but_never_codes(guest, capsys):
    _, used_code = _invite(capsys, "Marco")
    _, deleted_code = _invite(capsys, "Giulia")
    _, cancelled_code = _invite(capsys, "Luca")
    _, unused_code = _invite(capsys, "")
    email, _ = register(guest, email="marco@example.com")
    with make_client() as other:
        other.post("/welcome/guest")
        register(other, email="giulia@example.com")
    with SessionLocal() as db:
        marco = db.query(User).filter_by(email=email).one()
        giulia = db.query(User).filter_by(email="giulia@example.com").one()
        db.get(Invite, 1).used_at, db.get(Invite, 1).used_by = utcnow(), marco.id
        db.get(Invite, 2).used_at, db.get(Invite, 2).used_by = utcnow(), giulia.id
        db.commit()
        db.delete(giulia)  # the account goes, the invite stays spent
        db.commit()
    assert admin.main(["cancel-invite", "3"]) == 0
    capsys.readouterr()

    assert admin.main(["invites"]) == 0
    out = capsys.readouterr().out
    assert "4 invites: 1 unused, 2 used, 1 cancelled." in out
    assert re.search(r"1 +made .* Marco: used .* by marco@example.com", out)
    assert re.search(r"2 +made .* Giulia: used .* by \(account deleted\)", out)
    assert re.search(r"3 +made .* Luca: cancelled", out)
    assert re.search(r"4 +made .* -: unused", out)
    for code in (used_code, deleted_code, cancelled_code, unused_code):
        assert code not in out and security.normalize_invite_code(code) not in out


def test_deleting_the_account_keeps_the_invite_spent(guest, capsys):
    number, _ = _invite(capsys)
    register(guest)
    with SessionLocal() as db:
        user = db.query(User).filter_by(email="hero@example.com").one()
        invite = db.get(Invite, number)
        invite.used_at, invite.used_by = utcnow(), user.id
        db.commit()
        db.delete(user)
        db.commit()
        invite = db.get(Invite, number)
        assert invite.used_by is None and invite.state == "used"


def test_cancel_invite(capsys):
    number, _ = _invite(capsys)
    assert admin.main(["cancel-invite", str(number)]) == 0
    with SessionLocal() as db:
        assert db.get(Invite, number).state == "cancelled"
    assert admin.main(["cancel-invite", str(number)]) == 1  # already cancelled
    assert admin.main(["cancel-invite", "999"]) == 1
    assert "No invite 999" in capsys.readouterr().err


def test_a_used_invite_cannot_be_cancelled(capsys):
    number, _ = _invite(capsys)
    with SessionLocal() as db:
        db.get(Invite, number).used_at = utcnow()
        db.commit()
    assert admin.main(["cancel-invite", str(number)]) == 1
    assert "already used" in capsys.readouterr().err


def test_an_invite_cannot_be_both_used_and_cancelled(capsys):
    number, _ = _invite(capsys)
    with SessionLocal() as db, pytest.raises(IntegrityError):
        invite = db.get(Invite, number)
        invite.used_at = invite.cancelled_at = utcnow()
        db.commit()


def test_invite_note_length_is_limited(capsys):
    assert admin.main(["invite", "x" * 101]) == 1


# --- Admin: change-email (BUG7) -------------------------------------------------


def test_change_email_fixes_a_typo(guest, capsys):
    _, password = register(guest, email="marco@gmial.com")
    assert admin.main(["change-email", "Marco@Gmial.com", " marco@GMAIL.com "]) == 0
    assert "Changed marco@gmial.com to marco@gmail.com" in capsys.readouterr().out
    with make_client() as c:
        r = c.post("/login", data={"email": "marco@gmail.com", "password": password}, follow_redirects=False)
        assert r.status_code == 303
        assert c.post("/login", data={"email": "marco@gmial.com", "password": password}).status_code == 401


def test_change_email_refusals(guest, capsys):
    register(guest, email="marco@example.com")
    with make_client() as other:
        other.post("/welcome/guest")
        register(other, email="giulia@example.com")
    assert admin.main(["change-email", "nobody@example.com", "x@example.com"]) == 1
    assert admin.main(["change-email", "marco@example.com", "giulia@example.com"]) == 1
    assert admin.main(["change-email", "marco@example.com", "not an email"]) == 1
    err = capsys.readouterr().err
    assert "No registered user" in err and "already used" in err and "doesn't look like" in err
    with SessionLocal() as db:
        assert db.query(User).filter_by(email="marco@example.com").count() == 1

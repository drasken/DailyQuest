"""v0.1 alpha features: public info pages, version/banner, data export,
account deletion and the admin CLI."""

import json
import re
import sqlite3

import pytest
from conftest import make_client, play_day, register, start_quest

from app import __version__, admin
from app.db import SessionLocal
from app.models.user import User

# --- Public pages, banner, version -------------------------------------------


@pytest.mark.parametrize("path", ["/about", "/rules", "/privacy"])
def test_info_pages_are_public(client, path):
    r = client.get(path, follow_redirects=False)
    assert r.status_code == 200
    assert f"v{__version__}" in r.text


def test_about_has_attribution_and_licenses(client):
    html = client.get("/about").text
    assert "Riccardo Fregi" in html and "CC BY-NC-SA 4.0" in html and "MIT" in html


def test_alpha_banner_without_contact(client):
    assert "Send feedback to whoever invited you" in client.get("/welcome").text
    assert "Tell the person who invited you" in client.get("/about").text


def test_alpha_banner_with_contact(client, monkeypatch):
    from app.templates_config import templates

    monkeypatch.setitem(templates.env.globals, "contact_email", "alpha@example.com")
    html = client.get("/welcome").text
    assert 'href="mailto:alpha@example.com?subject=DailyQuestRPG%20feedback"' in html
    assert "alpha@example.com" in client.get("/privacy").text
    assert (
        'href="mailto:alpha@example.com?subject=DailyQuestRPG%20feedback">alpha@example.com</a>'
        in client.get("/about").text
    )


# --- Export ------------------------------------------------------------------


def test_export_contains_the_whole_game(guest, clock):
    register(guest, email="hero@example.com")
    start_quest(guest, objective="Climb the tower")
    play_day(guest, clock, completed=9)
    r = guest.get("/settings/export")
    assert r.status_code == 200
    assert r.headers["content-disposition"].startswith('attachment; filename="dailyquest-export-')
    data = json.loads(r.text)
    assert data["app_version"] == __version__
    assert data["account"] == {"email": "hero@example.com", "registered": True}
    assert data["character"]["name"] == "Dunyar"
    quest = data["main_quests"][0]
    assert quest["objective"] == "Climb the tower"
    day1 = quest["days"][0]
    assert day1["tasks_completed"] == 9 and day1["gold_coins_earned"] == 2 and len(day1["tasks"]) == 10
    assert "password" not in r.text and "token" not in r.text


def test_export_for_new_guest_is_empty(guest):
    data = guest.get("/settings/export").json()
    assert data["character"] is None and data["main_quests"] == []


def test_export_requires_session(client):
    assert client.get("/settings/export", follow_redirects=False).status_code == 303


# --- Delete account ----------------------------------------------------------


def _user_count():
    with SessionLocal() as db:
        return db.query(User).count()


def test_guest_deletes_account_with_typed_confirmation(guest, clock):
    start_quest(guest)
    assert guest.post("/settings/delete-account", data={"confirmation": "nope"}).status_code == 400
    assert _user_count() == 1
    r = guest.post("/settings/delete-account", data={"confirmation": "DELETE"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/welcome"
    assert _user_count() == 0
    assert guest.get("/", follow_redirects=False).headers["location"] == "/welcome"


def test_registered_delete_needs_password(guest, clock):
    email, password = register(guest)
    start_quest(guest)
    play_day(guest, clock)
    r = guest.post("/settings/delete-account", data={"password": "wrong password"})
    assert r.status_code == 400 and "not deleted" in r.text
    assert _user_count() == 1
    r = guest.post("/settings/delete-account", data={"password": password}, follow_redirects=False)
    assert r.status_code == 303
    assert _user_count() == 0
    with make_client() as other:  # the login is gone too
        assert other.post("/login", data={"email": email, "password": password}).status_code == 401


def test_delete_password_attempts_are_rate_limited(guest):
    register(guest)
    for _ in range(5):
        guest.post("/settings/delete-account", data={"password": "wrong password"})
    assert guest.post("/settings/delete-account", data={"password": "wrong password"}).status_code == 429


def test_delete_only_removes_own_data(guest, clock):
    start_quest(guest)
    with make_client() as other:
        other.post("/welcome/guest")
        start_quest(other)
        other.post("/settings/delete-account", data={"confirmation": "DELETE"})
    assert _user_count() == 1
    assert "Dunyar" in guest.get("/quest").text


# --- Admin CLI ---------------------------------------------------------------


def test_admin_reset_password(guest, capsys):
    email, old_password = register(guest)
    assert admin.main(["reset-password", email.upper()]) == 0
    new_password = re.search(r"New password for .*: (\S+)", capsys.readouterr().out).group(1)
    assert guest.get("/", follow_redirects=False).status_code == 303  # sessions ended
    with make_client() as c:
        assert c.post("/login", data={"email": email, "password": old_password}).status_code == 401
        assert (
            c.post("/login", data={"email": email, "password": new_password}, follow_redirects=False).status_code == 303
        )


def test_admin_reset_password_unknown_email(capsys):
    assert admin.main(["reset-password", "nobody@example.com"]) == 1


def test_admin_list_users(guest, capsys):
    register(guest, email="listed@example.com")
    with make_client() as c:
        c.post("/welcome/guest")
    admin.main(["list-users"])
    out = capsys.readouterr().out
    assert "2 users: 1 registered, 1 guests" in out and "listed@example.com" in out


def test_admin_backup_and_restore(guest, clock, tmp_path):
    start_quest(guest, objective="Before backup")
    backup_file = tmp_path / "b.db"
    assert admin.main(["backup", str(backup_file)]) == 0
    with sqlite3.connect(backup_file) as conn:
        assert conn.execute("SELECT objective FROM main_quests").fetchone()[0] == "Before backup"

    with pytest.raises(SystemExit):  # never overwrites an existing backup
        admin.main(["backup", str(backup_file)])

    guest.post("/settings/delete-account", data={"confirmation": "DELETE"})
    assert _user_count() == 0
    assert admin.main(["restore", str(backup_file)]) == 0
    assert _user_count() == 1


def test_admin_restore_refuses_non_dailyquest_db(tmp_path):
    other = tmp_path / "other.db"
    with sqlite3.connect(other) as conn:
        conn.execute("CREATE TABLE x (y)")
    with pytest.raises(SystemExit, match="not a DailyQuestRPG database"):
        admin.main(["restore", str(other)])

"""Browser-facing protections. Audit findings B1-B7."""

from conftest import make_guest, quest_ids, start_quest


def test_security_headers_present(guest):
    h = guest.get("/").headers
    csp = h["content-security-policy"]
    assert "script-src 'self'" in csp and "unsafe" not in csp and "frame-ancestors 'none'" in csp
    assert h["x-frame-options"] == "DENY"
    assert h["x-content-type-options"] == "nosniff"
    assert h["referrer-policy"] == "same-origin"


def test_headers_also_on_static_and_redirects(client):
    assert "content-security-policy" in client.get("/static/style.css").headers
    assert "content-security-policy" in client.get("/", follow_redirects=False).headers


def test_no_inline_scripts_in_pages(guest, clock):
    start_quest(guest)
    for path in ["/", "/quest", "/settings", "/log", "/about"]:
        html = guest.get(path).text
        assert "<script>" not in html and "onchange=" not in html and 'style="' not in html, path


def test_cross_site_post_refused(guest):
    for site in ("cross-site", "same-site"):
        r = guest.post("/logout", headers={"Sec-Fetch-Site": site}, follow_redirects=False)
        assert r.status_code == 403
    assert guest.get("/", follow_redirects=False).status_code == 200  # still logged in


def test_same_origin_post_allowed(guest):
    r = guest.post("/logout", headers={"Sec-Fetch-Site": "same-origin"}, follow_redirects=False)
    assert r.status_code == 303


def test_origin_fallback_when_no_fetch_metadata(guest):
    assert guest.post("/logout", headers={"Origin": "https://evil.example"}, follow_redirects=False).status_code == 403
    assert guest.post("/logout", headers={"Origin": "null"}, follow_redirects=False).status_code == 403
    assert guest.post("/logout", headers={"Origin": "http://testserver"}, follow_redirects=False).status_code == 303


def test_api_docs_disabled(guest):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert guest.get(path).status_code == 404


def test_user_content_is_escaped(guest, clock):
    start_quest(guest, character_name="<script>alert(1)</script>", objective='x" onmouseover="y')
    html = guest.get("/quest").text
    assert "<script>alert(1)" not in html and "&lt;script&gt;" in html
    assert 'x" onmouseover' not in html


def test_other_users_cannot_touch_my_quest(guest, clock):
    start_quest(guest)
    dq_id, tasks = quest_ids(guest)
    intruder = make_guest()
    assert intruder.patch(f"/tasks/{tasks[0]}", data={"completed": "on"}).status_code == 404
    assert intruder.patch(f"/daily-quests/{dq_id}", data={"mission_text": "pwned"}).status_code == 404
    assert intruder.post(f"/daily-quests/{dq_id}/close").status_code == 404
    assert "pwned" not in guest.get("/quest").text

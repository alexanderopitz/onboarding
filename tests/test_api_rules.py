"""Security rules of the AD API, tested against a real HTTP server with samba-tool mocked out."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

import ad_api

TOKEN = "t" * 32
MAPPING = {
    "baseOu": "OU=Lab",
    "usersOu": "OU=Employees,OU=Lab",
    "groupsOu": "OU=Groups,OU=Lab",
    "disabledOu": "OU=Disabled,OU=Lab",
    "mailDomain": "lab.internal",
    "baselineGroups": ["GG_All_Employees"],
    "departments": {"IT": {"ou": "OU=IT,OU=Employees,OU=Lab", "groups": ["GG_IT"]}},
    "jobTitleGroups": {"Team Lead": ["GG_Team_Leads"]},
    "privilegedGroups": {"GG_Server_Admins": {"description": "Local admin on servers"}},
}


class FakeDirectory:
    """In-memory stand-in for Samba: records every samba-tool call."""

    def __init__(self):
        self.calls = []
        self.users = {
            "anna.schmidt": {"enabled": True, "groups": ["GG_All_Employees"], "ou": "OU=IT,OU=Employees,OU=Lab"},
            "old.leaver": {"enabled": False, "groups": [], "ou": "OU=Disabled,OU=Lab"},
            "administrator": {"enabled": True, "groups": ["Domain Admins"], "ou": "CN=Users", "managed": False},
        }

    def run(self, args, check=True):
        self.calls.append(args)
        cmd = args[1:3]
        if cmd == ["user", "disable"]:
            self.users[args[3]]["enabled"] = False
        elif cmd == ["user", "enable"]:
            self.users[args[3]]["enabled"] = True
        elif cmd == ["user", "setpassword"]:
            self.users[args[3]]["enabled"] = True  # real samba-tool behaviour (the leaver bug!)
        elif cmd == ["user", "create"]:
            # Like samba-tool (optparse): a positional starting with "-" is an option unless after "--"
            rest = args[3:]
            assert "--" in rest, "username and password must follow '--'"
            options, positional = rest[: rest.index("--")], rest[rest.index("--") + 1 :]
            assert all(o.startswith("--") for o in options)
            username, password = positional
            ou = next(o.split("=", 1)[1] for o in options if o.startswith("--userou="))
            self.users[username] = {"enabled": True, "groups": [], "ou": ou}
            self.created_password = password
        elif cmd == ["group", "addmembers"]:
            self.users[args[4]]["groups"].append(args[3])
        elif cmd == ["group", "removemembers"]:
            self.users[args[4]]["groups"].remove(args[3])
        return None

    def find_user(self, username):
        u = self.users.get(username)
        if not u:
            return None
        return {"username": username, "dn": f"CN={username},{u['ou']},DC=lab,DC=internal", "ou": u["ou"],
                "enabled": u["enabled"], "groups": sorted(u["groups"]), "managed": u.get("managed", True)}


@pytest.fixture
def api(monkeypatch, tmp_path):
    fake = FakeDirectory()
    monkeypatch.setattr(ad_api, "API_TOKEN", TOKEN)
    monkeypatch.setattr(ad_api, "AUDIT_LOG", str(tmp_path / "audit.log"))
    monkeypatch.setattr(ad_api, "load_mapping", lambda: MAPPING)
    monkeypatch.setattr(ad_api, "run", fake.run)
    monkeypatch.setattr(ad_api, "find_user", fake.find_user)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), ad_api.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def call(method, path, body=None, token=TOKEN):
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}{path}", method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:  # noqa: S310 - local test server
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    call.fake = fake
    call.audit = lambda: [json.loads(line) for line in (tmp_path / "audit.log").read_text("utf-8").splitlines()]
    yield call
    srv.shutdown()


def test_health_needs_no_token(api):
    assert api("GET", "/health", token="")[0] == 200


@pytest.mark.parametrize("token", ["", "wrong", TOKEN[:-1], TOKEN + "x"])
def test_wrong_token_is_rejected(api, token):
    assert api("GET", "/roles", token=token)[0] == 401


def test_domain_admins_is_never_granted(api):
    status, body = api("POST", "/users/anna.schmidt/groups", {"add": ["Domain Admins"]})
    assert status == 403
    assert body["groups"] == ["Domain Admins"]
    assert not any(c[1:3] == ["group", "addmembers"] for c in api.fake.calls)


def test_unmanaged_account_cannot_be_changed(api):
    status, _ = api("POST", "/users/administrator/disable", {})
    assert status == 403
    assert api.fake.calls == []


def test_target_ou_must_be_on_allowlist(api):
    status, _ = api("POST", "/users/anna.schmidt/move", {"ou": "OU=Domain Controllers"})
    assert status == 400 or status == 403
    status, _ = api("POST", "/users/anna.schmidt/move", {"ou": "OU=Finance,OU=Employees,OU=Lab"})
    assert status == 403


def test_reset_password_keeps_disabled_account_disabled(api):
    """Regression test for the leaver bug: samba-tool setpassword re-enables accounts."""
    status, body = api("POST", "/users/old.leaver/reset-password", {"mustChange": False})
    assert status == 200
    assert "initialPassword" not in body
    assert api.fake.users["old.leaver"]["enabled"] is False
    assert api.fake.calls[-1][1:3] == ["user", "disable"]


def test_reset_password_does_not_disable_active_account(api):
    api("POST", "/users/anna.schmidt/reset-password", {})
    assert api.fake.users["anna.schmidt"]["enabled"] is True


def test_privileged_group_requires_approval(api):
    status, body = api("POST", "/users/anna.schmidt/groups", {"add": ["GG_Server_Admins"]})
    assert status == 403
    assert "approval" in body["error"].lower()
    assert "GG_Server_Admins" not in api.fake.users["anna.schmidt"]["groups"]


def test_privileged_group_four_eyes(api):
    approval = {"ticket": "42", "requestedBy": "it.lead@lab.internal", "approvedBy": "IT.Lead@lab.internal"}
    status, body = api("POST", "/users/anna.schmidt/groups", {"add": ["GG_Server_Admins"], "approval": approval})
    assert status == 403
    assert "four-eyes" in body["error"]


def test_privileged_group_with_approval_is_granted_and_audited(api):
    approval = {"ticket": "42", "requestedBy": "it.lead@lab.internal", "approvedBy": "ciso@lab.internal"}
    status, body = api("POST", "/users/anna.schmidt/groups", {"add": ["GG_Server_Admins"], "approval": approval})
    assert status == 200
    assert body["added"] == ["GG_Server_Admins"]
    entry = api.audit()[-1]
    assert entry["action"] == "user.groups"
    assert entry["approval"] == approval


def test_removing_privileged_group_needs_no_approval(api):
    api.fake.users["anna.schmidt"]["groups"].append("GG_Server_Admins")
    status, body = api("POST", "/users/anna.schmidt/groups", {"remove": ["GG_Server_Admins"]})
    assert status == 200
    assert body["removed"] == ["GG_Server_Admins"]


def test_normal_groups_need_no_approval(api):
    status, body = api("POST", "/users/anna.schmidt/groups", {"add": ["GG_IT", "GG_Team_Leads"]})
    assert status == 200
    assert body["added"] == ["GG_IT", "GG_Team_Leads"]


def test_audit_log_never_contains_passwords(api, monkeypatch):
    monkeypatch.setattr(ad_api, "PWPUSH_URL", "")
    status, body = api("POST", "/users/anna.schmidt/reset-password", {"returnPassword": True})
    assert status == 200
    pw = body["initialPassword"]
    assert pw not in json.dumps(api.audit())


def test_password_goes_to_password_pusher_only(api, monkeypatch):
    pushed = {}

    def fake_push(password, label):
        pushed["pw"] = password
        return {"url": "https://pwpush.example/p/abc/r", "expiresAfterViews": 1}

    monkeypatch.setattr(ad_api, "PWPUSH_URL", "http://pwpush:5100")
    monkeypatch.setattr(ad_api, "push_password", fake_push)
    status, body = api("POST", "/users/anna.schmidt/reset-password", {"returnPassword": True})
    assert status == 200
    assert body["passwordLink"]["url"].endswith("/r")
    assert "initialPassword" not in body
    assert pushed["pw"] not in json.dumps(body)


@pytest.mark.parametrize("payload", [{"add": "GG_IT"}, {"add": ["GG IT; rm -rf /"]}, {"remove": [1]}])
def test_malformed_group_payloads(api, payload):
    assert api("POST", "/users/anna.schmidt/groups", payload)[0] == 400


def test_username_endpoint(api):
    status, body = api("GET", "/usernames/available?givenName=J%C3%BCrgen&surname=M%C3%BCller")
    assert (status, body) == (200, {"username": "juergen.mueller", "base": "juergen.mueller"})
    api.fake.users["juergen.mueller"] = {"enabled": True, "groups": [], "ou": "OU=IT,OU=Employees,OU=Lab"}
    assert api("GET", "/usernames/available?givenName=J%C3%BCrgen&surname=M%C3%BCller")[1]["username"] == \
        "juergen.mueller2"


def test_ldif_parser_handles_base64_and_folding():
    text = "dn: CN=x,DC=lab\ndescription:: TMO8bmUgw6Rl\nmemberOf: CN=GG_A,OU=G\n roups\n\n"
    [entry] = ad_api.ldif_parse(text)
    assert entry["description"] == ["Lüne äe"]
    assert entry["memberOf"] == ["CN=GG_A,OU=Groups"]


def test_generated_passwords_meet_complexity():
    for _ in range(200):
        pw = ad_api.gen_password()
        assert len(pw) == 20
        assert any(c.islower() for c in pw) and any(c.isupper() for c in pw)
        assert any(c.isdigit() for c in pw) and any(not c.isalnum() for c in pw)


def test_generated_passwords_never_start_with_a_dash():
    # A leading "-" made samba-tool fail with "no such option" (seen in CI, ~1 in 20 joiners)
    assert not any(ad_api.gen_password().startswith("-") for _ in range(5000))


def test_create_passes_username_and_password_after_double_dash(api, monkeypatch):
    monkeypatch.setattr(ad_api, "gen_password", lambda length=20: "-aB3!xyzQWERT12345xy")
    monkeypatch.setattr(ad_api, "find_by_employee_id", lambda _id: None)
    monkeypatch.setattr(ad_api, "ldb_modify", lambda dn, attrs: None)
    monkeypatch.setattr(ad_api, "PWPUSH_URL", "")
    status, body = api("POST", "/users", {"username": "new.person", "givenName": "New", "surname": "Person",
                                          "employeeId": "P-1", "ou": "OU=IT,OU=Employees,OU=Lab"})
    assert status == 201, body
    assert api.fake.created_password == "-aB3!xyzQWERT12345xy"


def test_ous_are_created_parents_first():
    ous = ad_api.all_ous(MAPPING)
    assert ous.index("OU=Lab") < ous.index("OU=Employees,OU=Lab") < ous.index("OU=IT,OU=Employees,OU=Lab")

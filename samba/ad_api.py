#!/usr/bin/env python3
"""
AD API for the JML lab.

A thin, deliberately restricted REST layer in front of Samba AD. n8n only talks
to this API and holds NO domain admin credentials.

Security principles
  * Bearer token (constant-time comparison), reachable only on the internal Docker network
  * Strict input validation; samba-tool is called without a shell (argv list)
  * Only accounts below the managed OU (baseOu) can be changed
    -> Administrator, Domain Admins etc. are out of reach
  * Groups can only be ADDED if they are on the allowlist (role-mapping.json)
  * Target OUs only from the allowlist
  * Audit log (JSON Lines) of every change; passwords are never logged
  * Initial passwords go straight to Password Pusher (one-time link); neither
    n8n nor the ticket system ever sees the password itself
  * Privileged groups only with a four-eyes approval reference

Python standard library only, no dependencies.
"""
import base64
import hmac
import json
import os
import re
import secrets
import string
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.request
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

API_TOKEN = os.environ.get("AD_API_TOKEN", "")
LISTEN_PORT = int(os.environ.get("AD_API_PORT", "8000"))
ROLE_MAPPING_FILE = os.environ.get("ROLE_MAPPING_FILE", "/config/role-mapping.json")
AUDIT_LOG = os.environ.get("AD_API_AUDIT_LOG", "/var/log/jml/audit.log")
SAM_LDB = "/var/lib/samba/private/sam.ldb"
REALM = os.environ.get("SAMBA_REALM", "LAB.INTERNAL").lower()
DOMAIN_DN = ",".join(f"DC={p}" for p in REALM.split("."))
# Password Pusher (one-time links). Unset -> the password is returned in the response (legacy).
PWPUSH_URL = os.environ.get("PWPUSH_URL", "").rstrip("/")
PWPUSH_API_TOKEN = os.environ.get("PWPUSH_API_TOKEN", "")
PWPUSH_EXPIRE_DAYS = int(os.environ.get("PWPUSH_EXPIRE_DAYS", "3"))
PWPUSH_EXPIRE_VIEWS = int(os.environ.get("PWPUSH_EXPIRE_VIEWS", "1"))
SAM_ACCOUNT_NAME_MAX = 20

RE_USERNAME = re.compile(r"^[a-z0-9][a-z0-9.\-]{1,19}$")
RE_PERSON_NAME = re.compile(r"^[\w' .\-]{1,64}$", re.UNICODE)
RE_NAME = re.compile(r"^[\w\-' .]{1,64}$", re.UNICODE)
RE_TEXT = re.compile(r"^[^\x00-\x1f\x7f]{0,256}$")
RE_EMAIL = re.compile(r"^[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9.\-]{1,190}\.[A-Za-z]{2,}$")
RE_EMPLOYEE_ID = re.compile(r"^[A-Za-z0-9\-]{1,32}$")
RE_GROUP = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")
RE_RDN_OU = re.compile(r"^(OU=[A-Za-z0-9 _\-]{1,64})(,OU=[A-Za-z0-9 _\-]{1,64})*$")

_lock = threading.Lock()  # serialize samba-tool changes


class ApiError(Exception):
    def __init__(self, status, message, **extra):
        super().__init__(message)
        self.status = status
        self.message = message
        self.extra = extra


# --------------------------------------------------------------------------- #
# Username derivation (pure functions, covered by tests/test_usernames.py)
# --------------------------------------------------------------------------- #
# German convention for umlauts (ä -> ae instead of a), plus letters that Unicode
# does not decompose into "base letter + accent".
TRANSLIT = {
    "ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "ẞ": "ss",
    "æ": "ae", "ø": "oe", "œ": "oe", "ł": "l", "đ": "d", "ð": "d", "þ": "th", "ı": "i",
}


def translit(name):
    """'Jürgen' -> 'juergen', 'Zoë' -> 'zoe', 'Anna Maria' -> 'anna-maria'."""
    s = unicodedata.normalize("NFC", str(name)).strip().lower()
    s = "".join(TRANSLIT.get(c, c) for c in s)
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[\s_]+", "-", s)          # double first names: "Anna Maria" -> anna-maria
    s = re.sub(r"[^a-z0-9-]", "", s)      # apostrophes, dots, anything non-ASCII
    s = re.sub(r"-{2,}", "-", s).strip("-")
    return s


def username_base(given_name, surname, max_len=SAM_ACCOUNT_NAME_MAX):
    """firstname.lastname, transliterated, max. 20 characters (sAMAccountName limit)."""
    first, last = translit(given_name), translit(surname)
    base = f"{first}.{last}"[:max_len].rstrip(".-")
    if not first or not last or not RE_USERNAME.match(base):
        raise ApiError(400, "Name cannot be converted to a username")
    return base


def username_candidates(base, max_len=SAM_ACCOUNT_NAME_MAX, limit=99):
    """base, base2, base3 ... - always within max_len (the base is shortened for the suffix)."""
    yield base
    for i in range(2, limit + 1):
        suffix = str(i)
        yield base[: max_len - len(suffix)].rstrip(".-") + suffix


def first_free_username(base, exists):
    for candidate in username_candidates(base):
        if not exists(candidate):
            return candidate
    raise ApiError(409, "No free username found", base=base)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def load_mapping():
    with open(ROLE_MAPPING_FILE, encoding="utf-8") as fh:
        return json.load(fh)


def managed_groups(m):
    groups = set(m.get("baselineGroups", []))
    for d in m.get("departments", {}).values():
        groups.update(d.get("groups", []))
    for g in m.get("jobTitleGroups", {}).values():
        groups.update(g)
    groups.update(m.get("privilegedGroups", {}))
    return groups


def privileged_groups(m):
    return set(m.get("privilegedGroups", {}))


def allowed_ous(m):
    ous = {m["usersOu"], m["disabledOu"]}
    ous.update(d["ou"] for d in m.get("departments", {}).values())
    return ous


def all_ous(m):
    """All OUs to create, parents before children."""
    ous = set()
    for ou in allowed_ous(m) | {m["baseOu"], m["groupsOu"]}:
        parts = ou.split(",")
        for i in range(len(parts)):
            ous.add(",".join(parts[i:]))
    return sorted(ous, key=lambda o: o.count(","))


def run(args, check=True):
    p = subprocess.run(args, capture_output=True, text=True, timeout=120)
    if check and p.returncode != 0:
        err = (p.stderr or p.stdout).strip().splitlines()
        raise ApiError(500, "samba-tool failed", detail=err[-1] if err else "unknown")
    return p


def audit(action, target, actor, result="ok", **details):
    entry = {
        "ts": datetime.now(UTC).isoformat(),
        "action": action,
        "target": target,
        "actor": actor,
        "result": result,
        **details,
    }
    os.makedirs(os.path.dirname(AUDIT_LOG), exist_ok=True)
    with open(AUDIT_LOG, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def gen_password(length=20):
    rnd = secrets.SystemRandom()
    pools = [string.ascii_lowercase, string.ascii_uppercase, string.digits, "!#%+-=?@_"]
    chars = [rnd.choice(p) for p in pools]
    chars += [rnd.choice("".join(pools)) for _ in range(length - len(chars))]
    rnd.shuffle(chars)
    # Never start with "-": as a positional argument samba-tool would read it as an option
    # ("no such option: -a"). create_user also passes "--", this is the second safety net.
    if chars[0] == "-":
        i = next(i for i, c in enumerate(chars) if c.isalnum())
        chars[0], chars[i] = chars[i], chars[0]
    return "".join(chars)


def push_password(password, label):
    """Store the password in Password Pusher and return a one-time link.

    The password leaves the AD API only towards Password Pusher; n8n, Zammad and
    the audit log only ever see the link.
    """
    payload = json.dumps({"push": {
        "payload": password,
        "expire_after_days": PWPUSH_EXPIRE_DAYS,
        "expire_after_views": PWPUSH_EXPIRE_VIEWS,
        "retrieval_step": True,        # link previews (chat, mail scanners) do not burn the view
        "deletable_by_viewer": True,
        "note": label,                 # only visible to the creator, not to the recipient
    }}).encode()
    req = urllib.request.Request(  # noqa: S310 - http(s) only, checked in main()
        f"{PWPUSH_URL}/api/v2/pushes", data=payload, method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json",
                 "Authorization": f"Bearer {PWPUSH_API_TOKEN}"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310 - http(s) only, checked in main()
            url = json.loads(resp.read())["html_url"]
    except Exception as e:  # never include the password in the error
        raise ApiError(502, "Password Pusher not reachable", detail=type(e).__name__) from None
    return {"url": url, "expiresAfterDays": PWPUSH_EXPIRE_DAYS, "expiresAfterViews": PWPUSH_EXPIRE_VIEWS}


def hand_over(result, password, username):
    """Password Pusher configured -> one-time link only; otherwise the password itself (legacy)."""
    if PWPUSH_URL:
        result["passwordLink"] = push_password(password, f"JML initial password {username}")
    else:
        result["initialPassword"] = password
    return result


def ldif_parse(text):
    """Minimal LDIF parser (line folding + base64) -> list of dicts."""
    unfolded = []
    for line in text.splitlines():
        if line.startswith(" ") and unfolded:
            unfolded[-1] += line[1:]
        else:
            unfolded.append(line)
    entries, cur = [], None
    for line in unfolded:
        if line.startswith("#") or not line.strip():
            if cur:
                entries.append(cur)
                cur = None
            continue
        if line.startswith("ref:"):
            continue
        if "::" in line and line.index("::") < line.index(":") + 1:
            k, v = line.split("::", 1)
            v = base64.b64decode(v.strip()).decode("utf-8", "replace")
        elif ":" in line:
            k, v = line.split(":", 1)
            v = v.strip()
        else:
            continue
        if k == "dn":
            if cur:
                entries.append(cur)
            cur = {"dn": [v]}
        elif cur is not None:
            cur.setdefault(k, []).append(v)
    if cur:
        entries.append(cur)
    return entries


def ldb_search(base, expr, attrs, scope="sub"):
    p = run(["ldbsearch", "-H", SAM_LDB, "-b", base, "-s", scope, expr, *attrs], check=False)
    if p.returncode != 0:
        return []
    return ldif_parse(p.stdout)


def ldb_modify(dn, changes):
    """changes: {attr: value|None}; None/'' = remove the attribute."""
    lines = [f"dn: {dn}", "changetype: modify"]
    for attr, value in changes.items():
        if value is None or value == "":
            # 'delete' fails if the attribute does not exist -> 'replace' without a value
            lines += [f"replace: {attr}", "-"]
        else:
            # base64 encoding prevents LDIF injection via line breaks
            enc = base64.b64encode(str(value).encode("utf-8")).decode()
            lines += [f"replace: {attr}", f"{attr}:: {enc}", "-"]
    with tempfile.NamedTemporaryFile("w", suffix=".ldif", delete=False, encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
        path = fh.name
    try:
        run(["ldbmodify", "-H", SAM_LDB, path])
    finally:
        os.unlink(path)


def dn_to_cn(dn):
    first = dn.split(",", 1)[0]
    return first.split("=", 1)[1] if "=" in first else first


def find_user(username):
    res = ldb_search(
        DOMAIN_DN,
        f"(&(objectClass=user)(sAMAccountName={username}))",
        ["sAMAccountName", "givenName", "sn", "displayName", "mail", "department", "title",
         "employeeID", "description", "memberOf", "userAccountControl", "userPrincipalName",
         "whenCreated"],
    )
    if not res:
        return None
    e = res[0]
    def one(k):
        return (e.get(k) or [None])[0]
    dn = one("dn")
    uac = int(one("userAccountControl") or 0)
    base = f"{load_mapping()['baseOu']},{DOMAIN_DN}".lower()
    return {
        "username": one("sAMAccountName"),
        "dn": dn,
        "ou": dn.split(",", 1)[1][: -(len(DOMAIN_DN) + 1)] if "," in dn else "",
        "givenName": one("givenName"),
        "surname": one("sn"),
        "displayName": one("displayName"),
        "mail": one("mail"),
        "userPrincipalName": one("userPrincipalName"),
        "department": one("department"),
        "jobTitle": one("title"),
        "employeeId": one("employeeID"),
        "description": one("description"),
        "enabled": not (uac & 0x2),
        "groups": sorted(dn_to_cn(g) for g in e.get("memberOf", [])),
        "managed": dn.lower().endswith("," + base),
        "whenCreated": one("whenCreated"),
    }


def find_by_employee_id(employee_id):
    res = ldb_search(DOMAIN_DN, f"(&(objectClass=user)(employeeID={employee_id}))", ["sAMAccountName"])
    return res[0]["sAMAccountName"][0] if res else None


def require_managed(username):
    if not RE_USERNAME.match(username or ""):
        raise ApiError(400, "Invalid username")
    user = find_user(username)
    if not user:
        raise ApiError(404, "User not found", username=username)
    if not user["managed"]:
        # Protects privileged / unmanaged accounts from being modified
        raise ApiError(403, "Account is outside the managed OU")
    return user


def v(body, key, regex, required=True, default=None):
    val = body.get(key, default)
    if val is None or val == "":
        if required:
            raise ApiError(400, f"Field '{key}' is missing")
        return default
    if not isinstance(val, str) or not regex.match(val):
        raise ApiError(400, f"Field '{key}' is invalid")
    return val


# --------------------------------------------------------------------------- #
# Bootstrap: ensure OUs and groups from role-mapping.json exist (idempotent)
# --------------------------------------------------------------------------- #
def bootstrap():
    m = load_mapping()
    existing_ous = {e["dn"][0].lower() for e in ldb_search(DOMAIN_DN, "(objectClass=organizationalUnit)", ["dn"])}
    for ou in all_ous(m):
        if f"{ou},{DOMAIN_DN}".lower() in existing_ous:
            continue
        p = run(["samba-tool", "ou", "add", ou], check=False)
        if p.returncode != 0:
            run(["samba-tool", "ou", "create", ou])
        print(f"[ad-api] OU created: {ou}", flush=True)
    existing_groups = {e["sAMAccountName"][0].lower()
                       for e in ldb_search(DOMAIN_DN, "(objectClass=group)", ["sAMAccountName"])}
    for g in sorted(managed_groups(m)):
        if g.lower() in existing_groups:
            continue
        run(["samba-tool", "group", "add", g, f"--groupou={m['groupsOu']}",
             "--description=Managed by JML automation (n8n)"])
        print(f"[ad-api] Group created: {g}", flush=True)


# --------------------------------------------------------------------------- #
# Handler
# --------------------------------------------------------------------------- #
class Handler(BaseHTTPRequestHandler):
    server_version = "jml-ad-api/1.0"

    def log_message(self, fmt, *args):  # compact access log without bodies
        sys.stdout.write(f"[ad-api] {self.address_string()} {fmt % args}\n")

    # ---- Plumbing --------------------------------------------------------------
    def _send(self, status, payload):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > 64 * 1024:
            raise ApiError(413, "Body too large")
        if not length:
            return {}
        try:
            body = json.loads(self.rfile.read(length))
        except json.JSONDecodeError:
            raise ApiError(400, "Invalid JSON") from None
        if not isinstance(body, dict):
            raise ApiError(400, "JSON object expected")
        return body

    def _auth(self):
        header = self.headers.get("Authorization", "")
        token = header[7:] if header.startswith("Bearer ") else ""
        if not hmac.compare_digest(token.encode(), API_TOKEN.encode()):
            raise ApiError(401, "Unauthorized")

    def _actor(self):
        # n8n sends X-Correlation-Id (e.g. the execution ID); it ends up in the audit log
        return self.headers.get("X-Correlation-Id", "unknown")[:80]

    def _dispatch(self, method):
        try:
            url = urlparse(self.path)
            parts = [p for p in url.path.split("/") if p]
            if parts == ["health"] and method == "GET":
                return self._send(200, {"status": "ok"})
            self._auth()
            route = getattr(self, f"_route_{method.lower()}")
            status, payload = route(parts, parse_qs(url.query))
            self._send(status, payload)
        except ApiError as e:
            self._send(e.status, {"error": e.message, **e.extra})
        except Exception as e:  # pragma: no cover
            print(f"[ad-api] Unexpected error: {e!r}", file=sys.stderr, flush=True)
            self._send(500, {"error": "Internal error"})

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PATCH(self):
        self._dispatch("PATCH")

    # ---- Routes ----------------------------------------------------------------
    def _route_get(self, parts, query):
        if parts == ["roles"]:
            return 200, load_mapping()
        if parts == ["usernames", "available"]:
            given = (query.get("givenName") or [""])[0]
            surname = (query.get("surname") or [""])[0]
            if given or surname:
                if not RE_PERSON_NAME.match(given) or not RE_PERSON_NAME.match(surname):
                    raise ApiError(400, "Invalid name")
                base = username_base(given, surname)
            else:  # legacy: ?base=
                base = (query.get("base") or [""])[0]
                if not RE_USERNAME.match(base):
                    raise ApiError(400, "Invalid username base")
            free = first_free_username(base, lambda u: find_user(u) is not None)
            return 200, {"username": free, "base": base}
        if len(parts) == 2 and parts[0] == "users":
            user = find_user(parts[1]) if RE_USERNAME.match(parts[1]) else None
            if not user:
                raise ApiError(404, "User not found", username=parts[1])
            return 200, user
        if parts == ["audit"]:
            limit = min(int((query.get("limit") or ["50"])[0]), 500)
            if not os.path.exists(AUDIT_LOG):
                return 200, []
            with open(AUDIT_LOG, encoding="utf-8") as fh:
                lines = fh.readlines()[-limit:]
            return 200, [json.loads(line) for line in lines]
        raise ApiError(404, "Unknown route")

    def _route_post(self, parts, query):
        body = self._body()
        actor = self._actor()
        m = load_mapping()
        with _lock:
            if parts == ["users"]:
                return self._create_user(body, actor, m)
            if len(parts) == 3 and parts[0] == "users":
                username, action = parts[1], parts[2]
                user = require_managed(username)
                if action == "groups":
                    return self._groups(user, body, actor, m)
                if action == "move":
                    ou = v(body, "ou", RE_RDN_OU)
                    if ou not in allowed_ous(m):
                        raise ApiError(403, "Target OU not allowed", ou=ou)
                    if user["ou"].lower() != ou.lower():
                        run(["samba-tool", "user", "move", username, f"{ou},{DOMAIN_DN}"])
                    audit("user.move", username, actor, fromOu=user["ou"], toOu=ou)
                    return 200, find_user(username)
                if action == "disable":
                    run(["samba-tool", "user", "disable", username])
                    audit("user.disable", username, actor)
                    return 200, find_user(username)
                if action == "enable":
                    run(["samba-tool", "user", "enable", username])
                    audit("user.enable", username, actor)
                    return 200, find_user(username)
                if action == "reset-password":
                    pw = gen_password()
                    args = ["samba-tool", "user", "setpassword", username, f"--newpassword={pw}"]
                    if body.get("mustChange", True):
                        args.append("--must-change-at-next-login")
                    run(args)
                    # WARNING: samba-tool setpassword re-enables disabled accounts!
                    # Fatal for leavers -> restore the previous state.
                    if not user["enabled"]:
                        run(["samba-tool", "user", "disable", username])
                    audit("user.reset_password", username, actor, returned=bool(body.get("returnPassword")))
                    out = {"username": username, "passwordReset": True}
                    if body.get("returnPassword"):
                        hand_over(out, pw, username)
                    return 200, out
        raise ApiError(404, "Unknown route")

    def _route_patch(self, parts, query):
        body = self._body()
        actor = self._actor()
        if len(parts) == 2 and parts[0] == "users":
            with _lock:
                user = require_managed(parts[1])
                fields = {"department": "department", "jobTitle": "title",
                          "description": "description", "employeeId": "employeeID"}
                changes = {}
                for key, attr in fields.items():
                    if key in body:
                        val = body[key]
                        if val not in (None, "") and (not isinstance(val, str) or not RE_TEXT.match(val)):
                            raise ApiError(400, f"Field '{key}' is invalid")
                        changes[attr] = val
                if not changes:
                    raise ApiError(400, "No updatable fields provided")
                ldb_modify(user["dn"], changes)
                audit("user.update", user["username"], actor, fields=sorted(body.keys() & fields.keys()))
                return 200, find_user(user["username"])
        raise ApiError(404, "Unknown route")

    # ---- Actions ---------------------------------------------------------------
    def _create_user(self, body, actor, m):
        username = v(body, "username", RE_USERNAME)
        given = v(body, "givenName", RE_NAME)
        surname = v(body, "surname", RE_NAME)
        mail = v(body, "mail", RE_EMAIL, required=False)
        department = v(body, "department", RE_TEXT, required=False)
        job_title = v(body, "jobTitle", RE_TEXT, required=False)
        employee_id = v(body, "employeeId", RE_EMPLOYEE_ID)
        ou = v(body, "ou", RE_RDN_OU)
        if ou not in allowed_ous(m):
            raise ApiError(403, "Target OU not allowed", ou=ou)

        # Idempotency: same employee ID -> no duplicate account (webhook retries!)
        existing = find_by_employee_id(employee_id)
        if existing:
            raise ApiError(409, "Employee ID already exists", username=existing)
        if find_user(username):
            raise ApiError(409, "Username already exists", username=username)

        pw = gen_password()
        args = ["samba-tool", "user", "create",
                f"--userou={ou}", f"--given-name={given}", f"--surname={surname}",
                "--use-username-as-cn", "--must-change-at-next-login"]
        if mail:
            args.append(f"--mail-address={mail}")
        if department:
            args.append(f"--department={department}")
        if job_title:
            args.append(f"--job-title={job_title}")
        # "--" ends the options: username and password are never parsed as options
        args += ["--", username, pw]
        run(args)
        user = find_user(username)
        ldb_modify(user["dn"], {"employeeID": employee_id, "displayName": f"{given} {surname}"})
        if body.get("disabled"):
            run(["samba-tool", "user", "disable", username])
        audit("user.create", username, actor, ou=ou, employeeId=employee_id, disabled=bool(body.get("disabled")))
        result = find_user(username)
        return 201, hand_over(result, pw, username)  # link (or password) once, never in the log

    def _groups(self, user, body, actor, m):
        add = body.get("add") or []
        remove = body.get("remove") or []
        if not isinstance(add, list) or not isinstance(remove, list):
            raise ApiError(400, "'add' and 'remove' must be lists")
        allow = managed_groups(m)
        for g in add + remove:
            if not isinstance(g, str) or not RE_GROUP.match(g.replace(" ", "_")):
                raise ApiError(400, "Invalid group name", group=g)
        forbidden = [g for g in add if g not in allow]
        if forbidden:
            # The automation has no way to grant Domain Admins & co.
            raise ApiError(403, "Group not on the allowlist", groups=forbidden)
        current = set(user["groups"])
        privileged = [g for g in add if g in privileged_groups(m) and g not in current]
        approval = body.get("approval") or {}
        if privileged:
            # Four-eyes principle: privileged groups only with a documented approval
            # (ticket + approver who is not the requester). See docs/approval.md.
            if not isinstance(approval, dict) or not str(approval.get("ticket", "")).isdigit() \
                    or not RE_EMAIL.match(str(approval.get("approvedBy", ""))) \
                    or not RE_EMAIL.match(str(approval.get("requestedBy", ""))):
                raise ApiError(403, "Privileged group requires an approval", groups=privileged)
            if approval["approvedBy"].lower() == approval["requestedBy"].lower():
                raise ApiError(403, "Approver must not be the requester (four-eyes principle)",
                               groups=privileged)
        added = [g for g in add if g not in current]
        removed = [g for g in remove if g in current and g.lower() != "domain users"]
        for g in added:
            run(["samba-tool", "group", "addmembers", g, user["username"]])
        for g in removed:
            run(["samba-tool", "group", "removemembers", g, user["username"]])
        extra = {"approval": {k: approval[k] for k in ("ticket", "approvedBy", "requestedBy")}} if privileged else {}
        audit("user.groups", user["username"], actor, added=added, removed=removed, **extra)
        result = find_user(user["username"])
        result["added"], result["removed"] = added, removed
        return 200, result


def main():
    if len(API_TOKEN) < 24:
        sys.exit("[ad-api] AD_API_TOKEN is missing or too short (min. 24 characters).")
    if PWPUSH_URL and not PWPUSH_URL.startswith(("http://", "https://")):
        sys.exit("[ad-api] PWPUSH_URL must be an http(s) URL.")
    # Wait until the Samba database is ready
    for _ in range(60):
        if os.path.exists(SAM_LDB) and ldb_search(DOMAIN_DN, "(objectClass=domain)", ["dn"], scope="base"):
            break
        time.sleep(2)
    bootstrap()
    srv = ThreadingHTTPServer(("0.0.0.0", LISTEN_PORT), Handler)
    print(f"[ad-api] listening on :{LISTEN_PORT} (domain {DOMAIN_DN})", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
AD-API fuer das JML-Lab.

Duenne, bewusst eingeschraenkte REST-Schicht vor Samba AD. n8n spricht nur mit
dieser API und besitzt KEINE Domain-Admin-Zugangsdaten.

Sicherheitsprinzipien
  * Bearer-Token (konstantzeitiger Vergleich), nur im internen Docker-Netz erreichbar
  * Strikte Eingabevalidierung, samba-tool wird ohne Shell (argv-Liste) aufgerufen
  * Nur Konten unterhalb der verwalteten OU (baseOu) duerfen veraendert werden
    -> Administrator, Domain Admins usw. sind unerreichbar
  * Gruppen duerfen nur aus der Allowlist (role-mapping.json) HINZUGEFUEGT werden
  * Ziel-OUs nur aus der Allowlist
  * Audit-Log (JSON Lines) jeder Aenderung, Passwoerter werden nie geloggt

Nur Python-Standardbibliothek, keine Abhaengigkeiten.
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
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

API_TOKEN = os.environ.get("AD_API_TOKEN", "")
LISTEN_PORT = int(os.environ.get("AD_API_PORT", "8000"))
ROLE_MAPPING_FILE = os.environ.get("ROLE_MAPPING_FILE", "/config/role-mapping.json")
AUDIT_LOG = os.environ.get("AD_API_AUDIT_LOG", "/var/log/jml/audit.log")
SAM_LDB = "/var/lib/samba/private/sam.ldb"
REALM = os.environ["SAMBA_REALM"].lower()
DOMAIN_DN = ",".join(f"DC={p}" for p in REALM.split("."))

if len(API_TOKEN) < 24:
    sys.exit("[ad-api] AD_API_TOKEN fehlt oder ist zu kurz (min. 24 Zeichen).")

RE_USERNAME = re.compile(r"^[a-z0-9][a-z0-9.\-]{1,19}$")
RE_NAME = re.compile(r"^[\w\-' .]{1,64}$", re.UNICODE)
RE_TEXT = re.compile(r"^[^\x00-\x1f\x7f]{0,256}$")
RE_EMAIL = re.compile(r"^[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9.\-]{1,190}\.[A-Za-z]{2,}$")
RE_EMPLOYEE_ID = re.compile(r"^[A-Za-z0-9\-]{1,32}$")
RE_GROUP = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")
RE_RDN_OU = re.compile(r"^(OU=[A-Za-z0-9 _\-]{1,64})(,OU=[A-Za-z0-9 _\-]{1,64})*$")

_lock = threading.Lock()  # samba-tool-Aenderungen serialisieren


class ApiError(Exception):
    def __init__(self, status, message, **extra):
        super().__init__(message)
        self.status = status
        self.message = message
        self.extra = extra


# --------------------------------------------------------------------------- #
# Hilfsfunktionen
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
    return groups


def allowed_ous(m):
    ous = {m["usersOu"], m["disabledOu"]}
    ous.update(d["ou"] for d in m.get("departments", {}).values())
    return ous


def all_ous(m):
    """Alle zu erzeugenden OUs, Eltern vor Kindern."""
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
        raise ApiError(500, "samba-tool fehlgeschlagen", detail=err[-1] if err else "unbekannt")
    return p


def audit(action, target, actor, result="ok", **details):
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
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
    return "".join(chars)


def ldif_parse(text):
    """Minimaler LDIF-Parser (Zeilenfaltung + base64) -> Liste von dicts."""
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
    """changes: {attr: value|None}; None = Attribut loeschen."""
    lines = [f"dn: {dn}", "changetype: modify"]
    for attr, value in changes.items():
        if value is None or value == "":
            # delete schlaegt fehl, wenn das Attribut nicht existiert -> replace ohne Wert
            lines += [f"replace: {attr}", "-"]
        else:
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
    one = lambda k: (e.get(k) or [None])[0]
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
        raise ApiError(400, "Ungueltiger Benutzername")
    user = find_user(username)
    if not user:
        raise ApiError(404, "Benutzer nicht gefunden", username=username)
    if not user["managed"]:
        # Schutz vor Manipulation privilegierter / nicht verwalteter Konten
        raise ApiError(403, "Konto liegt ausserhalb der verwalteten OU")
    return user


def v(body, key, regex, required=True, default=None):
    val = body.get(key, default)
    if val is None or val == "":
        if required:
            raise ApiError(400, f"Feld '{key}' fehlt")
        return default
    if not isinstance(val, str) or not regex.match(val):
        raise ApiError(400, f"Feld '{key}' ist ungueltig")
    return val


# --------------------------------------------------------------------------- #
# Bootstrap: OUs und Gruppen aus role-mapping.json sicherstellen (idempotent)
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
        print(f"[ad-api] OU angelegt: {ou}", flush=True)
    existing_groups = {e["sAMAccountName"][0].lower()
                       for e in ldb_search(DOMAIN_DN, "(objectClass=group)", ["sAMAccountName"])}
    for g in sorted(managed_groups(m)):
        if g.lower() in existing_groups:
            continue
        run(["samba-tool", "group", "add", g, f"--groupou={m['groupsOu']}",
             "--description=Verwaltet durch JML-Automation (n8n)"])
        print(f"[ad-api] Gruppe angelegt: {g}", flush=True)


# --------------------------------------------------------------------------- #
# Handler
# --------------------------------------------------------------------------- #
class Handler(BaseHTTPRequestHandler):
    server_version = "jml-ad-api/1.0"

    def log_message(self, fmt, *args):  # kompaktes Zugriffslog ohne Bodies
        sys.stdout.write(f"[ad-api] {self.address_string()} {fmt % args}\n")

    # ---- Infrastruktur -----------------------------------------------------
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
            raise ApiError(413, "Body zu gross")
        if not length:
            return {}
        try:
            body = json.loads(self.rfile.read(length))
        except json.JSONDecodeError:
            raise ApiError(400, "Kein gueltiges JSON")
        if not isinstance(body, dict):
            raise ApiError(400, "JSON-Objekt erwartet")
        return body

    def _auth(self):
        header = self.headers.get("Authorization", "")
        token = header[7:] if header.startswith("Bearer ") else ""
        if not hmac.compare_digest(token.encode(), API_TOKEN.encode()):
            raise ApiError(401, "Nicht autorisiert")

    def _actor(self):
        # n8n setzt X-Correlation-Id (z. B. Execution-ID), landet im Audit-Log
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
            print(f"[ad-api] Unerwarteter Fehler: {e!r}", file=sys.stderr, flush=True)
            self._send(500, {"error": "Interner Fehler"})

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PATCH(self):
        self._dispatch("PATCH")

    # ---- Routen --------------------------------------------------------------
    def _route_get(self, parts, query):
        if parts == ["roles"]:
            return 200, load_mapping()
        if parts == ["usernames", "available"]:
            base = (query.get("base") or [""])[0]
            if not RE_USERNAME.match(base):
                raise ApiError(400, "Ungueltige Basis fuer Benutzernamen")
            for i in range(1, 100):
                suffix = "" if i == 1 else str(i)
                candidate = base[: 20 - len(suffix)].rstrip(".-") + suffix
                if not find_user(candidate):
                    return 200, {"username": candidate}
            raise ApiError(409, "Kein freier Benutzername gefunden")
        if len(parts) == 2 and parts[0] == "users":
            user = find_user(parts[1]) if RE_USERNAME.match(parts[1]) else None
            if not user:
                raise ApiError(404, "Benutzer nicht gefunden", username=parts[1])
            return 200, user
        if parts == ["audit"]:
            limit = min(int((query.get("limit") or ["50"])[0]), 500)
            if not os.path.exists(AUDIT_LOG):
                return 200, []
            with open(AUDIT_LOG, encoding="utf-8") as fh:
                lines = fh.readlines()[-limit:]
            return 200, [json.loads(l) for l in lines]
        raise ApiError(404, "Unbekannte Route")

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
                        raise ApiError(403, "Ziel-OU nicht erlaubt", ou=ou)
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
                    # ACHTUNG: samba-tool setpassword aktiviert deaktivierte Konten wieder!
                    # Fuer Leaver fatal -> urspruenglichen Status wiederherstellen.
                    if not user["enabled"]:
                        run(["samba-tool", "user", "disable", username])
                    audit("user.reset_password", username, actor, returned=bool(body.get("returnPassword")))
                    out = {"username": username, "passwordReset": True}
                    if body.get("returnPassword"):
                        out["initialPassword"] = pw
                    return 200, out
        raise ApiError(404, "Unbekannte Route")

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
                            raise ApiError(400, f"Feld '{key}' ist ungueltig")
                        changes[attr] = val
                if not changes:
                    raise ApiError(400, "Keine aenderbaren Felder uebergeben")
                ldb_modify(user["dn"], changes)
                audit("user.update", user["username"], actor, fields=sorted(body.keys() & fields.keys()))
                return 200, find_user(user["username"])
        raise ApiError(404, "Unbekannte Route")

    # ---- Aktionen ------------------------------------------------------------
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
            raise ApiError(403, "Ziel-OU nicht erlaubt", ou=ou)

        # Idempotenz: gleiche Personalnummer -> kein Doppelkonto (Webhook-Retries!)
        existing = find_by_employee_id(employee_id)
        if existing:
            raise ApiError(409, "Personalnummer existiert bereits", username=existing)
        if find_user(username):
            raise ApiError(409, "Benutzername existiert bereits", username=username)

        pw = gen_password()
        args = ["samba-tool", "user", "create", username, pw,
                f"--userou={ou}", f"--given-name={given}", f"--surname={surname}",
                "--use-username-as-cn", "--must-change-at-next-login"]
        if mail:
            args.append(f"--mail-address={mail}")
        if department:
            args.append(f"--department={department}")
        if job_title:
            args.append(f"--job-title={job_title}")
        run(args)
        user = find_user(username)
        ldb_modify(user["dn"], {"employeeID": employee_id, "displayName": f"{given} {surname}"})
        if body.get("disabled"):
            run(["samba-tool", "user", "disable", username])
        audit("user.create", username, actor, ou=ou, employeeId=employee_id, disabled=bool(body.get("disabled")))
        result = find_user(username)
        result["initialPassword"] = pw  # nur einmalig in der Antwort, nie im Log
        return 201, result

    def _groups(self, user, body, actor, m):
        add = body.get("add") or []
        remove = body.get("remove") or []
        if not isinstance(add, list) or not isinstance(remove, list):
            raise ApiError(400, "'add' und 'remove' muessen Listen sein")
        allow = managed_groups(m)
        for g in add + remove:
            if not isinstance(g, str) or not RE_GROUP.match(g.replace(" ", "_")):
                raise ApiError(400, "Ungueltiger Gruppenname", group=g)
        forbidden = [g for g in add if g not in allow]
        if forbidden:
            # Kein Weg, ueber die Automation privilegierte Gruppen zu vergeben
            raise ApiError(403, "Gruppe nicht in der Allowlist", groups=forbidden)
        current = set(user["groups"])
        added = [g for g in add if g not in current]
        removed = [g for g in remove if g in current and g.lower() != "domain users"]
        for g in added:
            run(["samba-tool", "group", "addmembers", g, user["username"]])
        for g in removed:
            run(["samba-tool", "group", "removemembers", g, user["username"]])
        audit("user.groups", user["username"], actor, added=added, removed=removed)
        result = find_user(user["username"])
        result["added"], result["removed"] = added, removed
        return 200, result


def main():
    # Warten, bis die Samba-Datenbank bereit ist
    for _ in range(60):
        if os.path.exists(SAM_LDB) and ldb_search(DOMAIN_DN, "(objectClass=domain)", ["dn"], scope="base"):
            break
        time.sleep(2)
    bootstrap()
    srv = ThreadingHTTPServer(("0.0.0.0", LISTEN_PORT), Handler)
    print(f"[ad-api] lauscht auf :{LISTEN_PORT} (Domaene {DOMAIN_DN})", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()

# AD API (reference)

Internal REST API in the `samba-dc` container on port `8000`. It is only reachable on the Docker network `jml` (`http://samba-dc:8000`). Source: [`samba/ad_api.py`](../samba/ad_api.py).

**Authentication:** `Authorization: Bearer <AD_API_TOKEN>` (except `/health`)
**Optional:** `X-Correlation-Id: <text>`. The value is written to the audit log as `actor`.

| Method | Path | Body | Result |
|---|---|---|---|
| GET | `/health` | – | `200 {status:"ok"}` |
| GET | `/roles` | – | Contents of `role-mapping.json` |
| GET | `/usernames/available?givenName=Jürgen&surname=Müller` | – | `{username, base}`: derives `juergen.mueller` (umlauts, accents, double names, 20 chars) and returns the first free name (`base`, `base2` …). `?base=` still works |
| GET | `/users/{username}` | – | User object (see below) or `404` |
| POST | `/users` | `{username, givenName, surname, employeeId, ou, mail?, department?, jobTitle?, disabled?}` | `201` user + `passwordLink {url, expiresAfterViews, expiresAfterDays}` (Password Pusher). Without `PWPUSH_URL`: `initialPassword`. `409` for a duplicate username or employee ID |
| PATCH | `/users/{u}` | `{department?, jobTitle?, description?, employeeId?}` | Updated user |
| POST | `/users/{u}/groups` | `{add?: [], remove?: [], approval?: {ticket, approvedBy, requestedBy}}` | User + `added`, `removed`. `403` if a group in `add` is not on the allowlist, or if it is a **privileged** group without `approval` or with approver = requester |
| POST | `/users/{u}/move` | `{ou}` | User. `403` if the OU is not allowed |
| POST | `/users/{u}/disable` | – | User |
| POST | `/users/{u}/enable` | – | User |
| POST | `/users/{u}/reset-password` | `{mustChange?: true, returnPassword?: false}` | `{passwordReset:true, passwordLink?}`. A disabled account stays disabled |
| GET | `/audit?limit=50` | – | Latest audit entries |

Every endpoint with `{u}` returns `403` if the account is outside the managed OU.

**User object**

```json
{
  "username": "zoe.weiss",
  "dn": "CN=zoe.weiss,OU=Sales,OU=Employees,OU=Lab,DC=lab,DC=internal",
  "ou": "OU=Sales,OU=Employees,OU=Lab",
  "givenName": "Zoë", "surname": "Weiß", "displayName": "Zoë Weiß",
  "mail": "zoe.weiss@lab.internal", "userPrincipalName": "zoe.weiss@lab.internal",
  "department": "Sales", "jobTitle": "Account Manager", "employeeId": "P-20001",
  "description": null, "enabled": true,
  "groups": ["GG_All_Employees", "GG_CRM_Users", "GG_Sales", "GG_VPN_Users"],
  "managed": true, "whenCreated": "20261219195614.0Z"
}
```

**Manual test** (inside the container, token from `.env`):

```bash
docker compose exec samba-dc sh -c 'python3 -c "
import urllib.request, os, json
r = urllib.request.Request(\"http://127.0.0.1:8000/users/juergen.mueller-lued\", headers={\"Authorization\": \"Bearer \" + os.environ[\"AD_API_TOKEN\"]})
print(json.dumps(json.load(urllib.request.urlopen(r)), indent=2, ensure_ascii=False))"'
```

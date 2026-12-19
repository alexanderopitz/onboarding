# AD-API (Referenz)

Interne REST-API im Container `samba-dc`, Port `8000`. Sie ist nur im Docker-Netz `jml` erreichbar (`http://samba-dc:8000`). Quellcode: [`samba/ad_api.py`](../samba/ad_api.py).

**Authentifizierung:** `Authorization: Bearer <AD_API_TOKEN>` (außer `/health`)
**Optional:** `X-Correlation-Id: <text>`. Der Wert wird als `actor` ins Audit-Log geschrieben.

| Methode | Pfad | Body | Ergebnis |
|---|---|---|---|
| GET | `/health` | – | `200 {status:"ok"}` |
| GET | `/roles` | – | Inhalt von `role-mapping.json` |
| GET | `/usernames/available?base=max.muster` | – | `{username}`: erster freier Name (`base`, `base2` …) |
| GET | `/users/{username}` | – | Benutzerobjekt (siehe unten) oder `404` |
| POST | `/users` | `{username, givenName, surname, employeeId, ou, mail?, department?, jobTitle?, disabled?}` | `201` Benutzer + `initialPassword`. `409` bei doppeltem Namen oder doppelter Personalnummer |
| PATCH | `/users/{u}` | `{department?, jobTitle?, description?, employeeId?}` | aktualisierter Benutzer |
| POST | `/users/{u}/groups` | `{add?: [], remove?: []}` | Benutzer + `added`, `removed`. `403`, wenn eine Gruppe aus `add` nicht in der Allowlist steht |
| POST | `/users/{u}/move` | `{ou}` | Benutzer. `403`, wenn die OU nicht erlaubt ist |
| POST | `/users/{u}/disable` | – | Benutzer |
| POST | `/users/{u}/enable` | – | Benutzer |
| POST | `/users/{u}/reset-password` | `{mustChange?: true, returnPassword?: false}` | `{passwordReset:true, initialPassword?}`. Der Status (deaktiviert) bleibt erhalten |
| GET | `/audit?limit=50` | – | letzte Audit-Einträge |

Alle Endpunkte mit `{u}` antworten mit `403`, wenn das Konto außerhalb der verwalteten OU liegt.

**Benutzerobjekt**

```json
{
  "username": "zoe.weiss",
  "dn": "CN=zoe.weiss,OU=Vertrieb,OU=Mitarbeiter,OU=Lab,DC=lab,DC=internal",
  "ou": "OU=Vertrieb,OU=Mitarbeiter,OU=Lab",
  "givenName": "Zoë", "surname": "Weiß", "displayName": "Zoë Weiß",
  "mail": "zoe.weiss@lab.internal", "userPrincipalName": "zoe.weiss@lab.internal",
  "department": "Vertrieb", "jobTitle": "Recruiterin", "employeeId": "P-20001",
  "description": null, "enabled": true,
  "groups": ["GG_Alle_Mitarbeiter", "GG_CRM_Benutzer", "GG_VPN_Benutzer", "GG_Vertrieb"],
  "managed": true, "whenCreated": "20261219195614.0Z"
}
```

**Manuell testen** (im Container, Token aus `.env`):

```bash
docker compose exec samba-dc sh -c 'python3 -c "
import urllib.request, os, json
r = urllib.request.Request(\"http://127.0.0.1:8000/users/zoe.weiss\", headers={\"Authorization\": \"Bearer \" + os.environ[\"AD_API_TOKEN\"]})
print(json.dumps(json.load(urllib.request.urlopen(r)), indent=2, ensure_ascii=False))"'
```

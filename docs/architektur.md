# Architektur

## Überblick

```mermaid
flowchart LR
    HR["HR-System<br/>(curl / Script)"] -- "POST + X-JML-Token" --> WH

    subgraph n8n["n8n (Automation)"]
        WH[Webhooks<br/>joiner / mover / leaver] --> WF[JML-Workflows]
        WF -. Fehler .-> EH[Fehlerbehandlung]
    end

    subgraph dc["samba-dc (Identity)"]
        API["AD-API :8000<br/>Bearer-Token, Allowlist, Audit"] --> ST[samba-tool / ldb]
        ST --> AD[(Samba AD<br/>LAB.INTERNAL)]
    end

    subgraph zm["Zammad (Ticketing)"]
        ZN[nginx :8080] --> ZR[railsserver] --> ZDB[(PostgreSQL)]
    end

    WF -- "Bearer AD_API_TOKEN" --> API
    WF -- "Token (Agent n8n-automation)" --> ZN
    EH --> ZN
    CFG[[config/role-mapping.json]] -. read-only .-> API
```

## Container

| Service | Image | Zweck | Netz |
|---|---|---|---|
| `samba-dc` | eigener Build (`samba/`) | Samba AD DC + AD-API | `jml` |
| `n8n` | `n8nio/n8n:3.7.4` | Workflow-Engine | `n8n`, `jml` |
| `n8n-postgres` | `postgres:17-alpine` | n8n-Datenbank | `n8n` |
| `n8n-import` | `n8nio/n8n` (One-Shot) | Credentials und Workflows importieren | `n8n` |
| `zammad-*` | `zammad/zammad:7.3` | Helpdesk (railsserver, scheduler, websocket, nginx) | `zammad`, `jml` |
| `zammad-init` | `zammad/zammad` (One-Shot) | DB-Migration | `zammad`, `jml` |
| `zammad-bootstrap` | `zammad/zammad` (One-Shot) | Admin, Gruppe, Service-Agent, Token | `zammad`, `jml` |
| `zammad-postgresql`, `-redis`, `-memcached` | offizielle Images | Zammad-Backends | `zammad` |

**Netzsegmentierung:** Die Datenbanken liegen in eigenen Netzen. Die AD-API ist nur im Netz `jml` erreichbar und nicht auf dem Host veröffentlicht. Alle veröffentlichten Ports sind an `127.0.0.1` gebunden.

## Startreihenfolge

```mermaid
flowchart TD
    zp[zammad-postgresql/redis/memcached healthy] --> zi[zammad-init] --> zb[zammad-bootstrap]
    zp --> zr[zammad-railsserver healthy] --> zn[zammad-nginx]
    np[n8n-postgres healthy] --> ni[n8n-import] --> n8n
    sd[samba-dc healthy] --> n8n
```

`n8n-import` ist idempotent. Ein Marker im Volume `n8n-data` verhindert, dass Änderungen aus der UI bei jedem Neustart überschrieben werden. n8n ab Version 3 legt den Datenschlüssel erst beim ersten `n8n start` an, deshalb startet der Import n8n einmal kurz und importiert erst danach.

## Warum eine AD-API statt des n8n-LDAP-Nodes?

n8n hat einen LDAP-Node. Für AD-Kontoverwaltung reicht er aber nicht:

1. **Passwörter:** AD erwartet `unicodePwd` als UTF-16LE-Binärwert über eine verschlüsselte Verbindung. Der LDAP-Node überträgt nur Strings.
2. **Least Privilege:** Mit dem LDAP-Node bräuchte n8n ein Konto mit Schreibrechten im AD. Wird n8n kompromittiert, ist dann das ganze Verzeichnis betroffen.
3. **Leitplanken:** Die API erzwingt Regeln, die sich in n8n jederzeit wegklicken ließen: nur die verwaltete OU, nur Gruppen aus der Allowlist, Audit-Log.

Die API ist bewusst klein (ca. 500 Zeilen, nur Python-Standardbibliothek, keine Abhängigkeiten) und ruft `samba-tool` ohne Shell auf. In einer echten Umgebung entspräche das einem Provisioning-Service oder einem IGA-Connector, etwa Microsoft Entra Provisioning, SailPoint oder midPoint.

## Datenmodell im AD

```
DC=lab,DC=internal
└── OU=Lab                       ← verwaltete Basis (alles außerhalb ist tabu)
    ├── OU=Mitarbeiter
    │   ├── OU=IT
    │   ├── OU=Vertrieb
    │   ├── OU=Finanzen
    │   └── OU=Personal
    ├── OU=Gruppen               ← GG_* (Global Groups aus role-mapping.json)
    └── OU=Deaktiviert           ← Leaver bis zur Löschung
```

| Attribut | Quelle |
|---|---|
| `sAMAccountName` / CN | `vorname.nachname`, transliteriert, max. 20 Zeichen, Suffix bei Kollision |
| `userPrincipalName` | `<username>@lab.internal` |
| `employeeID` | Personalnummer, Schlüssel für Idempotenz |
| `department`, `title` | aus HR-Payload, wird beim Wechsel aktualisiert |
| `description` | Leaver: `Ausgetreten <Datum> \| Zammad #<Nr> \| via n8n` |

## Zammad

- Gruppe **IT-Onboarding** nimmt alle JML-Tickets auf.
- **Kunde** des Tickets ist die vorgesetzte Person (`managerEmail`, per `guess:` automatisch angelegt). So kann sie den Vorgang verfolgen.
- Der technische Benutzer **n8n-automation** hat nur die Rolle *Agent* und nur Zugriff auf *IT-Onboarding*. Sein Token hat nur die Berechtigung `ticket.agent`.
- Interne Artikel (`internal: true`) sind für Kunden nicht sichtbar. Dort steht das Initialpasswort.

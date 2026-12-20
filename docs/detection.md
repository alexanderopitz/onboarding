# Detection: identity changes outside the workflow

Automation only helps if it is the **only** way access changes. If an admin adds someone to a group directly in AD, the process (ticket, approval, audit trail) is bypassed. That is also exactly what an attacker does after taking over an admin account (MITRE ATT&CK [T1098.007](https://attack.mitre.org/techniques/T1098/007/), [T1136.002](https://attack.mitre.org/techniques/T1136/002/)).

Profile `siem` adds Loki, Alloy and Grafana and turns such changes into tickets:

```
Samba AD ──JSON audit──► /var/log/jml/samba-*.json ─┐
AD API   ──audit log───► /var/log/jml/audit.log ────┼─► Alloy ─► Loki ─► Grafana alert rules
                                                    │                          │
                                                    │             webhook (bearer token)
                                                    │                          ▼
                                                    │           n8n "JML - Security Alert"
                                                    │                          ▼
                                                    └──────────── Zammad ticket in IT-Security
```

## The idea

The AD API writes **locally** to the Samba database (`sam.ldb`). Samba's JSON audit (`dsdb_json_audit`, `dsdb_group_json_audit`) only records changes that arrive **over the network**: LDAP, RPC, RSAT, the PowerShell AD module, `ldapmodify`, an attacker's tooling. So:

> Every group change in the Samba audit log happened outside the JML workflow.

This needs no correlation between two log sources and has no false positives from the automation. The e2e test checks both: 10+ group changes by the workflows produce **no** alert, one manual LDAP change produces one.

## Rules

`monitoring/grafana/alerting/jml-detections.yaml`, evaluated every 30 seconds:

| Rule | LogQL | MITRE |
|---|---|---|
| AD group membership changed outside the JML workflow | `sum(count_over_time({job="samba-audit", type="groupChange"} [5m]))` | T1098.007 |
| AD account created, deleted or (de)activated outside the JML workflow | `dsdbChange` with operation `Add`/`Delete` or a `userAccountControl` change on objects under `OU=Lab` or `CN=Users` | T1136.002 |

The second rule also catches a **re-enabled leaver**, one of the most common real-world findings.

Each alert creates a high-priority ticket in Zammad (`IT-Security`) with a triage checklist. Grafana sends one notification per firing alert and repeats it after 4 hours at the earliest.

## Try it

```bash
# COMPOSE_PROFILES=full,siem in .env, then docker compose up -d
docker compose exec samba-dc sh -c \
  'samba-tool group addmembers GG_Finance <user> -H ldap://dc1 -U "Administrator%$SAMBA_ADMIN_PASSWORD"'
```

About a minute later there is a ticket *Security alert: AD group membership changed outside the JML workflow*. In Grafana (`http://localhost:3000`, user `admin`, password `GRAFANA_ADMIN_PASSWORD` from `.env`) the dashboard **JML / JML identity audit** shows both sources side by side, and *Explore* with `{job="samba-audit", type="groupChange"}` shows who (`userSid`) did it from where (`remoteAddress`).

## Limits

- Someone with **root on the domain controller** can change `sam.ldb` locally, like the AD API, and is not seen by these rules. Protect the DC host, and alert on unexpected AD API audit entries too (e.g. actors that are not n8n).
- One Loki instance without authentication on an internal network. In production: a SIEM with retention, access control and alerting on gaps in the log stream (an attacker would stop the shipper first).
- The account rule is deliberately broad (`userAccountControl`). In a real AD it would need exclusions for e.g. password expiry jobs.
- The same pattern carries over to the detection lab: forward the same logs to Wazuh or Sentinel and reuse the rules.

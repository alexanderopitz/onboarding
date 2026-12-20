# Four-eyes approval for privileged groups

Birthright access (department and job title groups) is granted automatically. **Privileged** access is not: someone other than the requester has to approve it. This is the standard control in identity governance (separation of duties).

## Configuration

`config/role-mapping.json`:

```json
"jobTitleGroups": { "System Administrator": ["GG_Server_Admins"] },
"privilegedGroups": { "GG_Server_Admins": { "description": "Local administrator on member servers" } },
"approvers": ["admin@lab.internal"]
```

A group in `privilegedGroups` is never part of an automatic grant, no matter which rule would assign it.

## Flow

```
HR: mover "System Administrator"
  │
  ▼
JML - Mover ── normal groups: granted, old ones revoked
  │            privileged: NOT granted
  └─► Zammad ticket in IT-Approvals (written by the n8n service account,
      with a machine-readable request: user, groups, requester, move ticket)

Approver opens the ticket in Zammad and sets the state to "approved" or "rejected"
  │
  ▼
Zammad trigger ──(webhook, bearer token)──► JML - Access Approval
  1. read ticket, articles, history
  2. request must be written by the n8n service account
  3. decider = who set the state (ticket history), must be
       - on the approver list
       - not the requester
       - not the automation account
  4. approved  -> AD API adds the group WITH the approval reference
     rejected  -> note in the move ticket, nothing granted
     violation -> error workflow -> high-priority ticket, nothing granted
```

The AD API is the last line of defense: it refuses privileged groups without an approval reference (ticket, approver, requester) and refuses approver = requester, even if n8n were compromised or misconfigured. The approval ends up in the audit log:

```json
{"action": "user.groups", "target": "juergen.mueller-lued", "actor": "n8n:JML - Access Approval:exec-5",
 "added": ["GG_Server_Admins"], "approval": {"ticket": "73006", "approvedBy": "admin@lab.internal", "requestedBy": "it.lead@lab.internal"}}
```

## Why the automation cannot approve itself

- In `IT-Approvals` the Zammad service agent only has `create` and `read`. It can file requests but cannot change the state.
- The approval workflow ignores decisions made by the service account anyway.
- Only requests written by the service account are trusted. A ticket that someone else creates in `IT-Approvals` with a fake request is rejected.

## Try it

```bash
./scripts/test-jml.sh joiner
./scripts/test-jml.sh mover samples/mover-privileged.json   # -> pendingApproval.ticket
```

In Zammad (`http://localhost:8080`, admin account): open the ticket *Approval required: GG_Server_Admins ...* in the group **IT-Approvals**, set the state to **approved** and save. A few seconds later the move ticket gets a note "Privileged access granted" and the account is in `GG_Server_Admins`.

Negative test: send the request with `"managerEmail": "admin@lab.internal"` and approve it as admin. The workflow refuses (approver = requester) and opens an error ticket.

Moving the person to a role without the privileged group (normal mover) removes it again without approval, because less access never needs one.

## Limits (lab)

- Approvals do not expire, and privileged access is not time-limited. In production: just-in-time access with an end date (PAM), recertification.
- The AD API checks that an approval reference exists, but does not verify it in Zammad itself. In production it would check the ticket with its own read-only token.
- The lite profile has no Zammad triggers, so approvals only work in the `full` profile.

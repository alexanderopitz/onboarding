# Initial password handover

The first password of a new employee is the most exposed secret in the whole lifecycle. It often sits in a ticket, a chat or an email for weeks, and nobody notices when someone else used it first.

## In the lab: one-time link (Password Pusher)

```
AD API ──(password)──► Password Pusher ──► one-time link ──► n8n ──► Zammad (internal note)
   │                                                                      │
   └── creates the account                     employee + IT open it once ┘
```

1. The AD API creates the account with a random 20-character password (*must change at next logon*).
2. It sends the password **directly** to the self-hosted [Password Pusher](https://github.com/pglombardo/PasswordPusher) (container `pwpush`, API v2, token auth) and only returns the link.
3. n8n writes the link into an internal note of the onboarding ticket.

| Property | Setting |
|---|---|
| Views | **1** (`PWPUSH_EXPIRE_VIEWS`), then the password is deleted |
| Lifetime | 3 days (`PWPUSH_EXPIRE_DAYS`) |
| Retrieval step | on: link previews (chat, mail scanners) do not burn the single view |
| Deletable by viewer | on: the employee can delete it right after reading |
| Who can create links | only the AD API (API token). Logins, sign-ups and anonymous pushes are disabled |

What this achieves:
- The password is **never** stored in n8n (executions), Zammad, the webhook response or any log. The e2e test checks this.
- A used link is visible: if the employee opens it and sees "expired", someone else was first. Then the password is reset (checklist in the ticket).

Open the link together with the employee after checking their ID. In the lab it points to `http://localhost:5100`.

## In production: passwordless with an Entra Temporary Access Pass

With Entra ID (Azure AD) there is a better way: no initial password at all. A **Temporary Access Pass (TAP)** is a time-limited passcode that only works to sign in **and register strong methods** (Windows Hello for Business, FIDO2 key, passkey in Microsoft Authenticator). After that the user never needs a password.

Flow with n8n:

```
HR event ─► n8n joiner ─► Entra: create user (Microsoft Graph)
                     └──► Graph: create TAP (start date 07:00, 8 h, one-time use)
                     └──► Intune: device is assigned / Autopilot profile
   Day one:  user signs in on the Autopilot device with the TAP
             ─► registers Windows Hello / passkey ─► TAP is gone
```

The Graph call (application permission `UserAuthenticationMethod.ReadWrite.All`):

```http
POST https://graph.microsoft.com/v1.0/users/{user-id}/authentication/temporaryAccessPassMethods
Content-Type: application/json

{
  "startDateTime": "2027-01-04T07:00:00+01:00",
  "lifetimeInMinutes": 480,
  "isUsableOnce": true
}
```

The response contains `temporaryAccessPass` once. It goes to the manager or IT the same way as in the lab (one-time link or in person), never into a ticket.

Prerequisites and good practice:
- Authentication methods policy: TAP enabled for a group of new employees only, `isUsableOnce` enforced, maximum lifetime limited.
- Conditional Access: *Register security information* only from compliant devices or trusted locations, so a stolen TAP cannot register an attacker's authenticator remotely.
- Intune: Windows Autopilot with Windows Hello for Business. The TAP is used during the out-of-box experience.
- n8n gets an app registration with **only** `User.ReadWrite.All` (or an administrative unit scope) and `UserAuthenticationMethod.ReadWrite.All`, a certificate instead of a client secret, and no directory roles.
- Monitoring: Entra audit log events *Admin registered temporary access pass method for user* go to the SIEM, like the Samba audit log in this lab.

Comparison:

| | Ticket note (old lab) | One-time link (lab) | Temporary Access Pass |
|---|---|---|---|
| Password visible to IT | yes | once | no password at all |
| Stays usable after first use | yes | no | no (`isUsableOnce`) |
| Leaves traces in ticket/automation | password | link only | nothing reusable |
| Phishing-resistant afterwards | no | no | yes (passkey/WHfB) |

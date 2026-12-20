# Samba AD DC for the JML lab (stand-in for a real Active Directory)
# + a lean "AD API" (Python stdlib) that n8n uses to manage accounts.
FROM debian:trixie-slim

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1

# Package versions are not pinned on purpose: Debian stable only ships security
# fixes, and every rebuild picks them up (Trivy checks the result in CI).
# hadolint ignore=DL3008
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      samba samba-ad-dc samba-ad-provision samba-dsdb-modules samba-vfs-modules \
      winbind krb5-user ldb-tools python3 ca-certificates tini procps \
 && rm -rf /var/lib/apt/lists/* \
 && rm -f /etc/samba/smb.conf

COPY entrypoint.sh /usr/local/bin/entrypoint.sh
COPY ad_api.py /opt/ad-api/ad_api.py
RUN chmod 0755 /usr/local/bin/entrypoint.sh

# 53 DNS, 88 Kerberos, 389/636 LDAP(S), 445 SMB, 8000 AD API (Docker network only)
EXPOSE 53 88 389 636 445 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=90s --retries=5 \
  CMD ["python3", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=4).status==200 else 1)"]

ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/entrypoint.sh"]

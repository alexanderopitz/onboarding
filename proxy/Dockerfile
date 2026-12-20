# Webhook gateway for the JML lab: TLS, HMAC signature check, replay protection,
# rate limiting. Only the three HR webhooks are reachable through it.
FROM nginx:1.29-alpine

# Security updates on every build; openssl creates the self-signed lab certificate
# hadolint ignore=DL3018
RUN apk upgrade --no-cache \
 && apk add --no-cache openssl \
 && mkdir -p /etc/nginx/certs /etc/nginx/njs \
 && rm -f /etc/nginx/conf.d/default.conf

COPY nginx.conf /etc/nginx/nginx.conf
COPY webhook.js /etc/nginx/njs/webhook.js
COPY 10-lab-cert.sh /docker-entrypoint.d/10-lab-cert.sh
RUN chmod 0755 /docker-entrypoint.d/10-lab-cert.sh

EXPOSE 8443

HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=5 \
  CMD ["wget", "-q", "--no-check-certificate", "-O", "/dev/null", "https://127.0.0.1:8443/health"]

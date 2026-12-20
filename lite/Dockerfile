# Zammad stand-in for the "lite" profile (Python standard library only)
FROM python:3.13-alpine

# Security updates on every build. pip/setuptools are removed: the service only
# needs the standard library, and every extra package is attack surface (Trivy).
RUN apk upgrade --no-cache \
 && rm -rf /usr/local/lib/python3.*/site-packages/pip* /usr/local/lib/python3.*/site-packages/setuptools* /usr/local/bin/pip* \
 && adduser -D -u 10001 app && mkdir /data && chown app /data
COPY zammad_lite.py /app/zammad_lite.py
USER 10001
ENV PYTHONUNBUFFERED=1
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --retries=5 \
  CMD ["python3", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/health',timeout=2).status==200 else 1)"]
ENTRYPOINT ["python3", "/app/zammad_lite.py"]

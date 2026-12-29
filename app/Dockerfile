FROM debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    python3 python3-psycopg2 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY service.py .
USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=4s --timeout=3s --retries=10 \
    CMD ["python3", "-B", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/healthz',timeout=2).close()"]
CMD ["/usr/bin/python3", "-B", "-u", "/app/service.py"]

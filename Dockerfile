# SPDX-License-Identifier: AGPL-3.0-or-later
FROM python:3.13-slim-trixie AS fetch
WORKDIR /build
COPY upstream/ ./
RUN python -I fetch_server.py && ./terracotta-server --version

FROM python:3.13-slim-trixie
WORKDIR /app
ENV HOME=/tmp TMPDIR=/tmp PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY --from=fetch /build/terracotta-server /usr/local/bin/terracotta-server
COPY LICENSE /usr/share/doc/terracotta-server/LICENSE
COPY THIRD_PARTY.md /usr/share/doc/terracotta-server/NOTICE.md
COPY runtime/ ./
RUN groupadd --gid 65532 terracotta \
    && useradd -K UID_MAX=65532 --uid 65532 --gid 65532 --no-log-init \
       --no-create-home --home-dir /tmp --shell /bin/sh terracotta \
    && chmod 0555 /app /app/*.py /usr/local/bin/terracotta-server
USER 65532:65532
RUN python /app/start.py --check && /usr/local/bin/terracotta-server --version
STOPSIGNAL SIGINT
HEALTHCHECK --interval=20s --timeout=5s --start-period=45s --retries=3 CMD ["python", "/app/health.py"]
ENTRYPOINT ["python", "-u", "/app/start.py"]

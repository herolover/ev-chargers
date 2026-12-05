FROM python:3.13-alpine

WORKDIR /app
COPY server.py aggregator.py model.py ./
COPY sources ./sources
COPY web ./web

# Runs as an unprivileged user; TLS is handled by the reverse proxy (Caddy).
RUN adduser -D -H app && mkdir .cache && chown app .cache
USER app

ENV HOST=0.0.0.0 PORT=8000 REFRESH_SECONDS=600 PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["python", "server.py"]

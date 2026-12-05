FROM python:3.13-alpine

WORKDIR /app
COPY server.py aggregator.py model.py db.py auth.py places_repo.py ./
COPY sources ./sources
COPY web ./web

# Runs as an unprivileged user; TLS is handled by the reverse proxy (Caddy).
RUN adduser -D -H -u 1000 app && mkdir .cache data && chown app .cache data
USER app

ENV HOST=0.0.0.0 PORT=8000 REFRESH_SECONDS=600 PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["python", "server.py"]

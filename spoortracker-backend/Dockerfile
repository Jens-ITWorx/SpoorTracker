FROM python:3.12-slim@sha256:09f7da3bc104798d0afb40bc08d23ab2da20a76130cec1f2ef170848f5d85217

ARG SPOORTRACK_RUNTIME_UID=10001
ARG SPOORTRACK_RUNTIME_GID=10001

WORKDIR /app

RUN apt-get update \
  && apt-get install -y --no-install-recommends curl gcc \
  && rm -rf /var/lib/apt/lists/* \
  && groupadd --gid "$SPOORTRACK_RUNTIME_GID" spoortracker \
  && useradd --uid "$SPOORTRACK_RUNTIME_UID" --gid spoortracker \
       --home-dir /app --no-create-home --shell /usr/sbin/nologin spoortracker

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
RUN mkdir -p /data \
  && chown spoortracker:spoortracker /data

ENV SPOORTRACK_DATA_DIR=/data
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1
ENV HOME=/tmp
ENV ENABLE_RATE_LIMIT=true

USER spoortracker

EXPOSE 8501

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD curl -f http://localhost:8501/health/ready || exit 1

# --proxy-headers honoreert X-Forwarded-For van een reverse proxy zodat rate
# limiting per echte client werkt. Standaard vertrouwt uvicorn alleen
# 127.0.0.1; zet FORWARDED_ALLOW_IPS naar het proxy-IP bij split deployments.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8501", "--proxy-headers"]

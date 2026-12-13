# SPDX-License-Identifier: GPL-3.0-or-later
# Lotería · Code por Hombrelobo
# Imagen de Lotería. Se usa con docker-compose.yml (servicios «web» y «copia»).
FROM python:3.12-slim

# Commit desplegado, para el pie de la web (lo pasa deploy/docker-actualizar.sh)
ARG GIT_COMMIT=""

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Europe/Madrid \
    LOTERIA_DATA=/data \
    LOTERIA_COMMIT=${GIT_COMMIT} \
    PUID=1000 \
    PGID=1000

# tzdata: sin ella TZ no hace nada y la cuenta atrás iría en hora UTC
RUN apt-get update \
 && apt-get install -y --no-install-recommends tzdata \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN chmod +x docker/entrypoint.sh && mkdir -p /data

VOLUME /data
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/', timeout=4)" || exit 1

ENTRYPOINT ["/app/docker/entrypoint.sh"]
CMD ["gunicorn", "--workers", "2", "--threads", "4", "--bind", "0.0.0.0:8000", "--access-logfile", "-", "wsgi:app"]

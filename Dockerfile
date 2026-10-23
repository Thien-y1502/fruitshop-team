# Starting point only. Hardening (multi-stage, hash-locked deps, pinned digest) is TV5's task (SR-20).
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update \
    && apt-get install -y --no-install-recommends default-libmysqlclient-dev pkg-config gcc \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
RUN python manage.py collectstatic --noinput --settings=config.settings.dev \
    && useradd --uid 10001 appuser
USER appuser
EXPOSE 8080
# Migrations at startup keep staging simple; TV5 moves them to a separate job (DR-03).
CMD ["sh", "-c", "python manage.py migrate --noinput && gunicorn -b 0.0.0.0:8080 -w 2 config.wsgi:application"]

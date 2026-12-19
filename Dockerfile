FROM python:3.12-slim-trixie
WORKDIR /srv
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client-17 && rm -rf /var/lib/apt/lists/*
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt .
RUN pip install --disable-pip-version-check --no-cache-dir -r requirements.txt && \
    useradd --system --create-home tracker && mkdir /config && chown tracker /config
COPY app app
COPY tests tests
USER tracker
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--threads", "20", "--timeout", "90", "app.web:app"]

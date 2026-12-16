FROM python:3.15.3-slim@sha256:b70a7fb3e60ceaf202ec9643be7d05cfddd334840ec58c54cda64242d743e41d
WORKDIR /service
COPY requirements.lock .
RUN python -m pip install --require-hashes --no-cache-dir --no-deps -r requirements.lock && python -m pip check
COPY app app
COPY migrations migrations
COPY fixtures/policies fixtures/policies
COPY fixtures/replay fixtures/replay
COPY contracts/ops-alerts.schema.json contracts/ops-alerts.example.jsonl contracts/
COPY fixtures/m5/units.json fixtures/m5/
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--no-access-log"]

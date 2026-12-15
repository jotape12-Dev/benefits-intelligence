FROM python:3.15.3-slim
WORKDIR /service
COPY requirements.lock .
RUN python -m pip install --no-cache-dir --no-deps -r requirements.lock && python -m pip check
COPY app app
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--no-access-log"]

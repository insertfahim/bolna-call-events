FROM python:3.12-slim AS runtime
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY main.py .
USER 10001
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]

FROM runtime AS tests
USER root
RUN pip install --no-cache-dir pytest==8.4.2 httpx==0.28.1
COPY test_calls.py .
USER 10001
CMD ["pytest", "-q", "-p", "no:cacheprovider"]

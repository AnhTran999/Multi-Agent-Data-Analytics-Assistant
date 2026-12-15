FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt pyproject.toml ./
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ ./src/
COPY services/ ./services/
COPY knowledge/ ./knowledge/
COPY infra/ ./infra/

RUN pip install --no-cache-dir setuptools && pip install --no-cache-dir --no-deps --no-build-isolation -e .

EXPOSE 8000

CMD ["uvicorn", "analytics_ai.agents.host_a2a:app", "--host", "0.0.0.0", "--port", "8000"]

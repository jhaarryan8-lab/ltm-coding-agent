FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml ./
COPY ltm_agent ./ltm_agent

RUN pip install --no-cache-dir .

ENV LTM_DB_PATH=/data/ltm_agent.db
ENV LTM_LOG_LEVEL=INFO

VOLUME ["/data"]
EXPOSE 8080

CMD ["ltm-agent", "serve", "--host", "0.0.0.0", "--port", "8080"]

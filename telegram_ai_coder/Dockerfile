FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc git curl && \
    rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . /app/telegram_ai_coder/

ENV WORKSPACE_ROOT=/data/workspace
ENV LOG_LEVEL=INFO

VOLUME ["/data"]

CMD ["python", "-m", "telegram_ai_coder"]

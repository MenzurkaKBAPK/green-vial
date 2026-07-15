FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY discord/requirements.txt /app/requirements.txt

RUN pip install --no-cache-dir -r requirements.txt

COPY discord /app
COPY static /app/static

RUN addgroup --system bot \
    && adduser --system --ingroup bot bot \
    && mkdir -p logs \
    && chown -R bot:bot /app

USER bot

CMD ["python", "main.py"]

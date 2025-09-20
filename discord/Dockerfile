FROM python:3.13-slim

WORKDIR /app

COPY discord /app
COPY static /app/static

RUN pip install --no-cache-dir -r requirements.txt

RUN mkdir -p logs

CMD ["python", "main.py"]

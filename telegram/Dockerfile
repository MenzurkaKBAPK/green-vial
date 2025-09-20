FROM python:3.13-slim

WORKDIR /app

COPY telegram /app

RUN pip install --no-cache-dir -r requirements.txt

RUN mkdir -p logs data

CMD ["python", "main.py"]

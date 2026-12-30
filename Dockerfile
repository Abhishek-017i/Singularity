FROM python:3.11-slim

WORKDIR /app

COPY . .

RUN pip install --no-cache-dir pandas==3.1.2 numpy==2.4.6

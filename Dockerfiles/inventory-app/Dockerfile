FROM alpine:3.19

RUN apk add --no-cache \
    python3 \
    py3-pip \
    build-base \
    python3-dev \
    postgresql-dev \
    wget

WORKDIR /app

COPY src/inventory-app/requirements.txt ./

RUN pip install --no-cache-dir --break-system-packages -r requirements.txt

COPY src/inventory-app/ ./

EXPOSE 8080

CMD ["opentelemetry-instrument", "python3", "server.py"]

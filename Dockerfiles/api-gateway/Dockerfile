FROM alpine:3.19

RUN apk add --no-cache \
    python3 \
    py3-pip \
    gcc \
    musl-dev

WORKDIR /app

COPY src/api-gateway/requirements.txt ./

RUN pip install --no-cache-dir --break-system-packages -r requirements.txt

COPY src/api-gateway/ ./

RUN mkdir -p /var/logs/api-gateway

EXPOSE 3000

CMD ["opentelemetry-instrument", "python3", "server.py"]
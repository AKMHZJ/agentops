FROM alpine:3.19

RUN apk add --no-cache \
    postgresql16 \
    postgresql16-client \
  && mkdir -p /run/postgresql \
  && chown postgres:postgres /run/postgresql \
  && mkdir -p /var/lib/postgresql/data \
  && chown postgres:postgres /var/lib/postgresql/data

COPY init.sql /init.sql
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

EXPOSE 5432

USER postgres

CMD ["/entrypoint.sh"]

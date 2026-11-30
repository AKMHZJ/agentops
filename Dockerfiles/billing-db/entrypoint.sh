#!/bin/sh

set -e 

if [ ! -d "/var/lib/postgresql/data/global" ]; then
    initdb -D /var/lib/postgresql/data
    # Allow remote MD5-authenticated connections from any host
    echo "host all all 0.0.0.0/0 md5" >> /var/lib/postgresql/data/pg_hba.conf
    pg_ctl start -D /var/lib/postgresql/data \
        -o "-c listen_addresses='*'" \
        -l /tmp/pg_init.log
    psql -U postgres -c \
        "ALTER USER postgres WITH PASSWORD '$POSTGRES_PASSWORD';"
    # Create the configured POSTGRES_USER (if not postgres) and the database owned by that user
    if [ -n "$POSTGRES_USER" ] && [ "$POSTGRES_USER" != "postgres" ]; then
        psql -U postgres -c "CREATE USER \"$POSTGRES_USER\" WITH PASSWORD '$POSTGRES_PASSWORD';"
        psql -U postgres -c "CREATE DATABASE \"$POSTGRES_DB\" OWNER \"$POSTGRES_USER\";"
    else
        psql -U postgres -c "CREATE DATABASE \"$POSTGRES_DB\";"
    fi
    if [ -n "$POSTGRES_USER" ] && [ "$POSTGRES_USER" != "postgres" ]; then
        psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
            -f /init.sql
    else
        psql -U postgres -d "$POSTGRES_DB" \
            -f /init.sql
    fi
    pg_ctl stop -D /var/lib/postgresql/data
fi

exec postgres -D /var/lib/postgresql/data -c listen_addresses='*'

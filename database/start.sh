#!/bin/sh
# Invoked as root by Terraform. The stock entrypoint drops to postgres.
set -eu
test "$POSTGRES_DB" = orders
test "$POSTGRES_USER" = postgres
umask 077
mkdir -p /run/til /backups
chown postgres:10001 /run/til
chmod 0750 /run/til
chown postgres:postgres /backups
chmod 0700 /backups

ensure_password() {
    if [ ! -s "$1" ]; then
        if [ -s "$PGDATA/PG_VERSION" ]; then
            echo "Missing credential for existing cluster. Restore its matching volume." >&2
            exit 1
        fi
        value=$(od -An -v -N32 -tx1 /dev/urandom | tr -d ' \n')
        test "${#value}" = 64
        printf '%s\n' "$value" > "$1.tmp"
        unset value
        mv "$1.tmp" "$1"
    fi
    chown "postgres:$2" "$1"
    chmod "$3" "$1"
}

# The admin file lives outside the only credential volume the apps can mount.
export POSTGRES_PASSWORD_FILE=/var/lib/postgresql/.til-admin
ensure_password "$POSTGRES_PASSWORD_FILE" postgres 0600
ensure_password /run/til/reader 10001 0440
umask 022
exec /usr/local/bin/docker-entrypoint.sh postgres

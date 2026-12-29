#!/bin/sh
# A committed deletion in the synthetic orders database. No client credentials.
set -eu
test "$POSTGRES_DB" = orders
test "$POSTGRES_USER" = postgres
if [ "$(id -u)" -eq 0 ]; then
    exec gosu postgres sh "$0"
fi
umask 077
cd /backups
exec 9>.drill.lock
flock -n 9 || { echo "A recovery drill is already running." >&2; exit 1; }

base='1:4200,2:5800,3:2500'
damaged='1:4200,3:2500,9001:1500'
merged='1:4200,2:5800,3:2500,9001:1500'
scratch="til_restore_$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')"
created=no
db() { psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d orders "$@"; }
state() {
    psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d "$1" \
        -c "SELECT string_agg(id || ':' || amount_cents, ',' ORDER BY id) FROM public.orders"
}
expect() {
    if [ "$(state "$1")" != "$2" ]; then
        echo "Unexpected order data in $1. Stopping without replacing other rows." >&2
        exit 1
    fi
}
cleanup() {
    if [ "$created" = yes ]; then dropdb -U postgres "$scratch"; fi
    if [ -f .restore-pending ]; then
        echo "Recovery pending. Retain the backup volume and rerun the drill." >&2
    fi
}
trap cleanup EXIT
trap 'exit 1' HUP TERM INT

# Only replace a known-good archive when the original fixture is intact.
# The marker persists across process termination, before any DML commits.
resumed=false
if [ -f .restore-pending ]; then
    resumed=true
    test -s orders.dump
else
    expect orders "$base"
    pg_dump -U postgres -Fc -f orders.partial orders
    pg_restore --list orders.partial >/dev/null
    mv orders.partial orders.dump
    touch .restore-pending
fi

if [ "$(state orders)" = "$base" ]; then
    db <<'SQL'
BEGIN;
LOCK TABLE public.orders IN SHARE ROW EXCLUSIVE MODE;
DO $$
BEGIN
    IF (SELECT string_agg(id || ':' || amount_cents, ',' ORDER BY id) FROM public.orders)
       IS DISTINCT FROM '1:4200,2:5800,3:2500' THEN
        RAISE EXCEPTION 'Data changed since backup';
    END IF;
    DELETE FROM public.orders WHERE id = 2;
    INSERT INTO public.orders VALUES (9001, 1500);
END $$;
COMMIT;
SQL
fi
current=$(state orders)
if [ "$current" != "$merged" ]; then expect orders "$damaged"; fi

# Never restore over the live database. Transfer only the missing row.
createdb -U postgres -T template0 "$scratch"
created=yes
pg_restore --exit-on-error -U postgres -d "$scratch" orders.dump
expect "$scratch" "$base"
missing=$(psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d "$scratch" \
    -c 'SELECT amount_cents FROM public.orders WHERE id = 2')
test "$missing" = 5800
if [ "$current" = "$damaged" ]; then
    db -v amount="$missing" <<'SQL'
INSERT INTO public.orders VALUES (2, :amount);
SQL
fi
expect orders "$merged"
after=$(db -c 'SELECT sum(amount_cents) FROM public.orders')
db -c 'DELETE FROM public.orders WHERE id = 9001 AND amount_cents = 1500'
expect orders "$base"
final=$(db -c 'SELECT sum(amount_cents) FROM public.orders')
rm .restore-pending
printf '{"restored_id":2,"restored_cents":%s,"preserved_id":9001,"merged_total_cents":%s,"final_total_cents":%s,"backup_bytes":%s,"resumed":%s,"status":"passed"}\n' \
    "$missing" "$after" "$final" "$(wc -c < orders.dump | tr -d ' ')" "$resumed"

#!/bin/sh
# Invoked via docker exec inside the proxy. The desired policy arrives on stdin.
set -eu
dir=/etc/nginx/til.d
main=/etc/nginx/nginx.conf
grep -Fq '/etc/nginx/til.d/*.conf' "$main" || {
    echo 'Missing policy include in nginx.conf' >&2
    exit 1
}

# Stage next to the target, outside the live *.conf glob. Preview never
# installs files, even if the policy directory has not been created yet.
if [ "$1" = preview ]; then
    work=$(mktemp -d /tmp/til-check.XXXXXX)
else
    mkdir -p "$dir"
    work=$(mktemp -d "$dir/.stage.XXXXXX")
fi
trap 'rm -f "$work"/*.conf "$work/main.test"; rmdir "$work"' EXIT
for file in "$dir"/*.conf; do
    if [ -f "$file" ]; then
        cp "$file" "$work/"
    fi
done
cat > "$work/policy.conf"
chmod 0644 "$work/policy.conf"
sed "s|/etc/nginx/til[.]d/[*][.]conf|$work/*.conf|g" "$main" > "$work/main.test"
nginx -t -c "$work/main.test" >&2

if cmp -s "$work/policy.conf" "$dir/policy.conf"; then
    echo unchanged
else
    if [ "$1" = apply ]; then
        mv -f "$work/policy.conf" "$dir/policy.conf"
    fi
    echo changed
fi

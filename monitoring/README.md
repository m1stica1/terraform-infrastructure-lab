# Monitoring the two-replica dev lab

Use Docker Compose v2 and Python 3.11 or newer. Run from the repository root after deploying the default dev environment and seeding three orders. The checks expect exactly two replicas on the Terraform network `til-dev-web`.

The `til-mon` Compose project keeps its own network for Grafana, Alertmanager and the local webhook receiver. Only Prometheus and the blackbox exporter also join the web network.

## Failover drill

```sh
docker compose -f monitoring/compose.yaml up -d
python monitoring/check.py healthy
docker stop til-dev-app-2
python monitoring/check.py degraded
docker start til-dev-app-2
python monitoring/check.py recovered
```

If you interrupt the drill, restart the stopped container. Remove monitoring **before** destroying the Terraform network. This command deletes the monitoring samples too.

```sh
docker compose -f monitoring/compose.yaml down -v
```

[Grafana](http://127.0.0.1:23000/d/til-orders) allows anonymous viewing on localhost. [Prometheus](http://127.0.0.1:29090/alerts) collects readiness probes and application metrics every two seconds and retains six hours. [Alertmanager](http://127.0.0.1:29093) delivers notifications to the [local event history](http://127.0.0.1:29094/events). The receiver keeps the last 100 events in memory. Keep the published ports bound to loopback.

Each check executes all six dashboard queries through Grafana and checks the four Prometheus rules. Allow up to two minutes for initial startup and one minute per transition.

| Phase | Ready replicas | Nginx /healthz | Expected notification |
| --- | ---: | --- | --- |
| healthy | 2 | HTTP 200 | No firing alerts |
| degraded | 1 | HTTP 200 | ReplicaUnavailable for app-2 after 4s |
| recovered | 2 | HTTP 200 | Resolution with the same replica and start time |

A failed Nginx readiness probe raises `ProxyUnavailable`. If all reporting replicas lose database access, `DatabaseUnavailable` fires. `ProbeMissing` detects missing probe data independently. The readiness graph shows each path, even when Nginx masks a failed replica.

## Rule tests without deploying dev

The following commands use the same pinned Prometheus image as the lab. Run them in a POSIX shell.

```sh
prom=$(docker compose -f monitoring/compose.yaml config --images | grep '^prom/prometheus:')
docker run --rm --network none --entrypoint /bin/promtool \
  -v "$PWD/monitoring/prometheus:/inputs:ro" -w /inputs "$prom" check config prometheus.yml
docker run --rm --network none --entrypoint /bin/promtool \
  -v "$PWD/monitoring/prometheus:/inputs:ro" -w /inputs "$prom" test rules rules.test.yml
```

## Optional Telegram delivery

By default all notifications stay local. The optional overlay also sends alerts and resolutions to a Telegram chat. Enable it only for an authorized destination.

1. Create the ignored directory `monitoring/secrets/`. Save only the bot token in `monitoring/secrets/telegram_bot_token`. Restrict access to the file while keeping it readable by the Alertmanager container.
2. Copy `monitoring/alertmanager.yml` to `monitoring/secrets/alertmanager.yml`. Append this block to the copy at the same indentation as `webhook_configs`. Replace the placeholder with your numeric chat ID.

```yaml
    telegram_configs:
      - bot_token_file: /run/secrets/telegram_bot_token
        chat_id: 123456789
        send_resolved: true
        parse_mode: ""
```

3. To enable outbound delivery, run the command below. Reapply the base Compose file alone to return to local delivery.

```sh
docker compose -f monitoring/compose.yaml -f monitoring/telegram.example.yaml up -d
```

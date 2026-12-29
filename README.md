# Terraform Infrastructure Lab

[![Terraform Infrastructure Lab](https://github.com/m1stica1/terraform-infrastructure-lab/actions/workflows/lab.yml/badge.svg?branch=main)](https://github.com/m1stica1/terraform-infrastructure-lab/actions/workflows/lab.yml)
[Русская инструкция](docs/operations.ru.md) · [Drill report](evidence/drill.json) · [Profile isolation](evidence/profiles.json)

**Can an order service survive a replica failure, recover from configuration drift and restore a deleted order without losing a newer one?** This lab provisions the service on a single Docker engine and tests those outcomes over HTTP, through the Docker API and against PostgreSQL.

![Terraform web and data modules, Nginx, application replicas, PostgreSQL and the monitoring path](diagrams/topology.svg)

## Run it

Use Python 3.11+, a local Linux Docker engine with Buildx and Compose v2, and internet access for the first build. The host needs no cloud credentials. Use a trusted checkout on a disposable engine. Terraform and Ansible containers mount the Docker socket, which grants control of the daemon.

```sh
git clone https://github.com/m1stica1/terraform-infrastructure-lab.git
cd terraform-infrastructure-lab
python tests/validate.py
python lab.py up
curl -i http://127.0.0.1:18080/healthz
python lab.py drill --monitoring
python lab.py down
```

Use `python3` if needed. The drill changes **synthetic data in dev** and temporarily stops, removes and adds application containers. It saves a successful report to `.run/drill.json`. The optional monitoring stack starts and stops with the drill. To explore the dashboard interactively, follow the [monitoring guide](monitoring/README.md).

**Cleanup removes the selected profile's containers, networks and volumes, including its backup.** Keep `.run/` until cleanup finishes. Run one operation per environment at a time.

## Observed results

The [local drill](evidence/drill.json) ran against real containers. HTTP samples include application identity, the Ansible response header, order count and total. A failed request fails the sample.

| Experiment | Observation |
| --- | --- |
| Stop `app-2` | 20 of 20 requests returned HTTP 200 from `app-1`. Both replicas served traffic after restart |
| Watch the outage | Grafana queried six panels. Alertmanager delivered matching `firing` and `resolved` events for `ReplicaUnavailable` to the local webhook |
| Set `restart=always` manually | The plan contained one update. Terraform restored `unless-stopped` without replacing the container |
| Delete `app-2` | One create action restored the missing replica under a new ID |
| Scale 2 → 3 → 2 | Only `app-3` was created and removed. All three replicas served requests at peak |
| Recover one order | Restored order 2 from a PostgreSQL archive while preserving newer order 9001. The total reached 14,000 cents before fixture cleanup |
| Reconcile again | The final Terraform plan exited 0 with no changes. The repeat Ansible run reported `changed=0` |

**What broke on the first attempt** — one request returned 504 when a connection to a stopped replica timed out during DNS convergence. The [Nginx configuration](infra/modules/web/nginx.conf) now allows one internal redirect to select a fresh upstream for read-only traffic. The measured client issues each request once. This short drill provides no uptime guarantee.

## How it works

- [Data module](infra/modules/data) owns an internal bridge, PostgreSQL 18 and separate volumes for data, the reader credential and dumps. PostgreSQL generates credentials inside the container. Terraform receives no database password.
- [Web module](infra/modules/web) creates stable `for_each` keys for two to five read-only Python containers. Nginx discovers addresses through a shared Docker DNS alias. Only Nginx publishes an application port, bound to loopback.
- [Ansible](ansible/README.md) tests the complete Nginx configuration with a staged header policy, atomically installs changes and reloads the proxy through a handler.
- [Recovery script](database/README.md) takes a real `pg_dump`, commits a deletion and a new order, runs `pg_restore` in a scratch database and copies back only the missing row. Comparing counts alone would miss this failure.
- [Operator CLI](lab.py) calls Terraform in a pinned container, checks plan actions before fault recovery and applies the saved plan. A plain `plan` previews changes. Each `up` makes and applies its own plan.

## Profiles on one engine

| Profile | Endpoint | Default replicas | State directory |
| --- | --- | ---: | --- |
| dev | [127.0.0.1:18080](http://127.0.0.1:18080) | 2 | `.run/dev/` |
| stage | [127.0.0.1:18081](http://127.0.0.1:18081) | 2 | `.run/stage/` |
| prod | [127.0.0.1:18082](http://127.0.0.1:18082) | 3 | `.run/prod/` |

The [isolation test](tests/profiles.py) inspected 13 containers, six networks and nine volumes across three running profiles. It verified loopback bindings, database isolation and read-only credential mounts, then checked 20 responses per endpoint. See the [recorded samples](evidence/profiles.json).

```sh
python lab.py up
python lab.py up --env stage
python lab.py up --env prod
python tests/profiles.py
python lab.py down --env prod
python lab.py down --env stage
python lab.py plan --replicas 3
python lab.py up --replicas 3
python lab.py up
python lab.py down
```

Profiles use [separate inputs](infra/environments), local state and provider directories. A replica override lasts for one command. The dev monitoring queries assume two replicas. A manual `check` verifies HTTP responses without applying a plan.

## Continuous integration

The [workflow](.github/workflows/lab.yml) grants read-only repository access. Pull requests run validation on disposable GitHub-hosted runners. Pushes to `main` and manual runs on `main` also deploy dev, run the full drill, upload only the JSON report as `dev-drill` and clean up even on failure.

| Local validation | Coverage |
| --- | --- |
| Terraform and TFLint | Formatting, locked provider initialization, validation, seven mock-provider contract tests and recursive linting |
| Checkov | 26 application Dockerfile checks and nine checks across the three Terraform container declarations. [Three local policies](tests/policies) reject privileged mode, automatic port publication and non-loopback bindings |
| Python | Five unit tests for the HTTP service and metrics |
| Compose and Prometheus | Configuration validation, four alert rules and three rule-test scenarios |

Versions are pinned in [images.json](images.json), the [Terraform lock file](infra/.terraform.lock.hcl), Dockerfiles and [Compose](monitoring/compose.yaml). Distribution packages are installed at build time.

## Operating limits

The profile named `prod` demonstrates configuration reuse. The host, proxy and PostgreSQL instance are each single points of failure. A local backup volume helps with accidental row deletion but shares the host's failure domain. State is local. For a team deployment, plan for protected remote state with locking, independent backups and a tested recovery path for host loss. Telegram delivery requires explicit configuration and credentials. Default tests send notifications only to the local receiver.

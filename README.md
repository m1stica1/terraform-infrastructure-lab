# Terraform Infrastructure Lab

[![GitHub Actions on main](https://github.com/m1stica1/terraform-infrastructure-lab/actions/workflows/lab.yml/badge.svg?branch=main)](https://github.com/m1stica1/terraform-infrastructure-lab/actions/workflows/lab.yml)

Terraform and Ansible deploy an order service on one Docker engine. The lab tests whether the service keeps answering when a replica stops, how Terraform repairs drift, and whether PostgreSQL can restore a deleted order while preserving a newer one.

[Architecture](#architecture) · [Quick start](#quick-start) · [Verified results](#verified-results) · [Scope](#scope-and-limitations) · [Русская инструкция](docs/operations.ru.md)

## Architecture

![Terraform web and data modules, Nginx, application replicas, PostgreSQL and the monitoring path](diagrams/topology.svg)

<a name="how-it-works"></a>

- The [web module](infra/modules/web) exposes Nginx on loopback. Nginx uses Docker DNS to discover two to five read-only Python replicas with stable Terraform `for_each` keys.
- The [data module](infra/modules/data) provisions an internal network, PostgreSQL 18 and separate volumes for data, reader credentials and backups. The database container generates the passwords. Terraform never receives them.
- [Ansible](ansible/README.md) validates the full Nginx configuration with a staged header policy. A change triggers an atomic file replacement and a reload.
- The [monitoring stack](monitoring/README.md) checks each replica independently of Nginx. A working proxy can mask a failed replica.
- The [recovery script](database/README.md) loads a `pg_dump` archive into a scratch database with `pg_restore` and copies back only the missing row.

## Quick start

<a name="run-it"></a>

Use **Python 3.11+**, Git, curl and a local Linux Docker engine with Buildx and Compose v2. The first run downloads images, packages and the Terraform provider. No cloud credentials are required. Use a trusted checkout on a disposable engine because the Terraform and Ansible containers mount the Docker socket and can control the daemon.

```sh
git clone https://github.com/m1stica1/terraform-infrastructure-lab.git
cd terraform-infrastructure-lab
python tests/validate.py
python lab.py up
curl -i http://127.0.0.1:18080/healthz
```

Use `python3` if needed. Expect **HTTP 200**, the header `X-Lab-Environment: dev`, three orders and a total of 12,500 cents. Run `python lab.py check` to repeat the HTTP checks without applying a plan.

### Run the recovery drill

Use the default two-replica **dev** profile. The drill stops and removes a replica, changes a restart policy, scales the service and modifies synthetic orders. Run one operation at a time per profile.

```sh
python lab.py drill --monitoring
```

A successful run writes `.run/drill.json`. The drill starts and stops its own monitoring stack. For an interactive dashboard, follow the [monitoring guide](monitoring/README.md) separately. If the database exercise stops midway, follow the [recovery procedure](database/README.md#if-interrupted) before cleanup.

### Cleanup

Stop any manually started monitoring stack first. Keep `.run/` until cleanup finishes. **The following command removes the dev containers, networks and volumes, including the backup.**

```sh
python lab.py down
```

### Profiles on one engine

Each profile has [separate inputs](infra/environments), local state and a provider directory. The [operator CLI](lab.py) previews changes with `plan`. Each `up` creates its own plan and applies it if changes are needed. A replica override lasts for one command.

| Profile | Endpoint | Default replicas | State directory |
| --- | --- | ---: | --- |
| dev | [127.0.0.1:18080](http://127.0.0.1:18080) | 2 | `.run/dev/` |
| stage | [127.0.0.1:18081](http://127.0.0.1:18081) | 2 | `.run/stage/` |
| prod | [127.0.0.1:18082](http://127.0.0.1:18082) | 3 | `.run/prod/` |

This optional sequence starts all three profiles, [checks isolation](tests/profiles.py), removes stage and prod, then scales dev up and back down before cleanup.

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

## Verified results

<a name="observed-results"></a>

### Local verification on 2026-12-30

All [**five Python tests**](tests/test_app.py) passed on Windows with Python 3.12.16. They covered replica identity, database errors, unknown routes, request counts and Prometheus label escaping. This run exercised the service in isolation. Terraform plans and the live recovery drill are covered separately below.

### GitHub Actions

<!-- ci:results:start -->

[Run #2](https://github.com/m1stica1/terraform-infrastructure-lab/actions/runs/52821326132) **passed** on 2026-12-30 UTC at commit [`9bf2305`](https://github.com/m1stica1/terraform-infrastructure-lab/commit/9bf2305a3cfa8ba940dbab93f1aa48aa000e9c8f). [Workflow](.github/workflows/lab.yml)

<a name="continuous-integration"></a>

The [validation job](https://github.com/m1stica1/terraform-infrastructure-lab/actions/runs/52821326132/job/163507541977) passed seven Terraform contract tests, 35 Checkov checks and five Python tests, along with the format, lint and monitoring checks listed below.

The [live recovery job](https://github.com/m1stica1/terraform-infrastructure-lab/actions/runs/52821326132/job/163643438740) deployed dev with Terraform 1.12.2 and Docker Engine 28.0.4. The `dev-drill` report recorded **20/20 successful requests** through `app-1` while `app-2` was down. The local webhook received both `firing` and `resolved` for `ReplicaUnavailable`.

Terraform corrected drift, recreated the missing replica and scaled 2 → 3 → 2. Database recovery restored order `2` and preserved order `9001`. The second Ansible pass made zero changes, the final Terraform plan was empty and cleanup checks passed.

<!-- ci:results:end -->

Pull requests run [validation](tests/validate.py). Pushes and manual runs on `main` also run the recovery job. The workflow retains the JSON report for 14 days. The three-profile test runs separately.

| Validation | Coverage |
| --- | --- |
| Terraform and TFLint | Formatting, locked provider initialization, validation, [mock-provider contract tests](infra/tests/contracts.tftest.hcl) and recursive linting |
| Checkov | Application Dockerfile and Terraform checks. [Three local policies](tests/policies) cover privileged mode, automatic port publication and non-loopback bindings across all three container declarations. |
| Python | [Unit tests](tests/test_app.py) for the HTTP service and metrics |
| Compose and Prometheus | Configuration validation, four alert rules and three [rule-test scenarios](monitoring/prometheus/rules.test.yml) |

Tool and image versions are pinned in [images.json](images.json), the [Terraform lock file](infra/.terraform.lock.hcl), Dockerfiles and [Compose](monitoring/compose.yaml). Distribution packages are installed at build time.

### Local container tests

The [dev drill](evidence/drill.json) ran with Terraform 1.12.2 and Docker Engine 29.9.2. Each measured request checks the HTTP status, environment header, replica identity, order count and total. The client sends each request once.

| Scenario | Observed result |
| --- | --- |
| Stop `app-2` | `app-1` served **20/20 requests with HTTP 200**. Both replicas served traffic after restart. |
| Track the outage | Grafana queried six panels. Alertmanager delivered matching `firing` and `resolved` events for `ReplicaUnavailable` to the local webhook. |
| Change the restart policy to `always` | Terraform restored `unless-stopped` with one in-place update. |
| Delete `app-2` | A single create action restored the missing replica with a new container ID. |
| Scale 2 → 3 → 2 | Only `app-3` was added and removed. All three replicas served requests at peak. Nginx and PostgreSQL kept their IDs. |
| Restore a deleted order | Order `2` returned alongside newer order `9001`. The total reached 14,000 cents and returned to 12,500 after fixture cleanup. |
| Repeat the configuration | The second Ansible pass reported `changed=0`. The final Terraform plan exited 0 with no changes. |
| [Check profile isolation](evidence/profiles.json) | A separate run verified 13 containers, six networks and nine volumes across three profiles, including loopback bindings, database isolation and read-only credential mounts. **60/60 HTTP requests passed**, 20 per profile. |

An earlier attempt returned HTTP 504 during DNS convergence. The [Nginx configuration](infra/modules/web/nginx.conf) now allows one internal redirect to select a fresh upstream for read-only traffic. The sample measures this specific drill and gives no uptime guarantee.

## Scope and limitations

<a name="operating-limits"></a>

- The `prod` profile demonstrates configuration reuse. The host, Nginx proxy and database are each single points of failure. Terraform repairs drift when an operator applies a plan.
- The local backup shares the host's failure domain. For a team deployment, plan for protected remote state with locking, independent backups and a tested recovery path for host loss.
- Default notifications go only to a local receiver. Telegram delivery requires explicit configuration and credentials.

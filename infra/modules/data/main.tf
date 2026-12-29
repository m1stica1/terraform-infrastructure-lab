variable "environment" {
  type = string
}
variable "image" {
  type = string
}
variable "scripts" {
  type = object({ start = string, init = string, drill = string })
}

locals {
  prefix = "til-${var.environment}"
}

resource "docker_network" "data" {
  name     = "${local.prefix}-data"
  internal = true
}

resource "docker_volume" "store" {
  for_each = toset(["pgdata", "credentials", "backups"])
  name     = "${local.prefix}-${each.key}"
  labels {
    label = "io.github.m1stica1.til"
    value = var.environment
  }
}

resource "docker_container" "db" {
  name         = "${local.prefix}-db"
  image        = var.image
  entrypoint   = ["/bin/sh"]
  command      = ["/opt/til/start.sh"]
  env          = ["POSTGRES_DB=orders", "POSTGRES_USER=postgres"]
  restart      = "unless-stopped"
  wait         = true
  wait_timeout = 90
  memory       = 512
  memory_swap  = -1
  stop_timeout = 20

  labels {
    label = "io.github.m1stica1.til"
    value = var.environment
  }
  networks_advanced {
    name    = docker_network.data.name
    aliases = ["db"]
  }
  dynamic "volumes" {
    for_each = { pgdata = "/var/lib/postgresql", credentials = "/run/til", backups = "/backups" }
    content {
      volume_name    = docker_volume.store[volumes.key].name
      container_path = volumes.value
    }
  }
  dynamic "upload" {
    for_each = var.scripts
    content {
      file        = upload.key == "init" ? "/docker-entrypoint-initdb.d/10-init.sh" : "/opt/til/${upload.key}.sh"
      content     = upload.value
      permissions = "0644"
    }
  }
  healthcheck {
    test     = ["CMD", "pg_isready", "-h", "127.0.0.1", "-U", "postgres", "-d", "orders"]
    interval = "3s"
    timeout  = "2s"
    retries  = 20
  }
}

output "id" {
  value = docker_container.db.id
}
output "network" {
  value      = docker_network.data.name
  depends_on = [docker_container.db]
}
output "credentials" {
  value = docker_volume.store["credentials"].name
}

variable "environment" {
  type = string
}
variable "replicas" {
  type = number
}
variable "port" {
  type = number
}
variable "db_network" {
  type = string
}
variable "credentials" {
  type = string
}
variable "app_image" {
  type = string
}
variable "proxy_image" {
  type = string
}

locals {
  prefix = "til-${var.environment}"
}

resource "docker_network" "web" {
  name = "${local.prefix}-web"
}

resource "docker_container" "app" {
  for_each      = toset([for i in range(var.replicas) : "app-${i + 1}"])
  name          = "${local.prefix}-${each.key}"
  image         = var.app_image
  env           = ["INSTANCE=${each.key}", "ENVIRONMENT=${var.environment}", "DB_HOST=db", "DB_NAME=orders", "DB_USER=reader"]
  read_only     = true
  security_opts = ["no-new-privileges:true"]
  memory        = 128
  memory_swap   = -1
  restart       = "unless-stopped"
  wait          = true
  wait_timeout  = 60
  capabilities {
    drop = ["ALL"]
  }
  labels {
    label = "io.github.m1stica1.til"
    value = var.environment
  }
  networks_advanced {
    name    = docker_network.web.name
    aliases = [each.key, "backend"]
  }
  networks_advanced {
    name = var.db_network
  }
  volumes {
    volume_name    = var.credentials
    container_path = "/run/til"
    read_only      = true
  }
  healthcheck {
    test     = ["CMD", "python3", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/healthz',timeout=2)"]
    interval = "4s"
    timeout  = "3s"
    retries  = 10
  }
}

resource "docker_container" "proxy" {
  name         = "${local.prefix}-proxy"
  image        = var.proxy_image
  memory       = 128
  memory_swap  = -1
  restart      = "unless-stopped"
  wait         = true
  wait_timeout = 60
  depends_on   = [docker_container.app]

  labels {
    label = "io.github.m1stica1.til"
    value = var.environment
  }
  networks_advanced {
    name    = docker_network.web.name
    aliases = ["proxy"]
  }
  ports {
    internal = 80
    external = var.port
    ip       = "127.0.0.1"
  }
  upload {
    file        = "/etc/nginx/nginx.conf"
    content     = file("${path.module}/nginx.conf")
    permissions = "0644"
  }
  healthcheck {
    test     = ["CMD", "wget", "-qO-", "http://127.0.0.1/healthz"]
    interval = "3s"
    timeout  = "2s"
    retries  = 10
  }
}

output "ids" {
  value = merge({ for k, app in docker_container.app : k => app.id }, { proxy = docker_container.proxy.id })
}

variable "environment" {
  type        = string
  description = "Profile selected by the operator."
  validation {
    condition     = contains(["dev", "stage", "prod"], var.environment)
    error_message = "Use dev, stage or prod."
  }
}

variable "replicas" {
  type        = number
  description = "Number of HTTP workers."
  validation {
    condition     = floor(var.replicas) == var.replicas && var.replicas >= 2 && var.replicas <= 5
    error_message = "Choose a whole number from 2 through 5."
  }
}

variable "images" {
  type        = object({ app = string, db = string, proxy = string })
  description = "Content-addressed image IDs resolved on the target engine by lab.py."
  validation {
    condition     = alltrue([for id in values(var.images) : can(regex("^sha256:[0-9a-f]{64}$", id))])
    error_message = "Supply immutable Docker image IDs."
  }
}

locals {
  ports = { dev = 18080, stage = 18081, prod = 18082 }
  port  = lookup(local.ports, var.environment, 18080)
}

module "data" {
  source      = "./modules/data"
  environment = var.environment
  image       = var.images.db
  scripts     = { for name in ["start", "init", "drill"] : name => file("${path.root}/../database/${name}.sh") }
}

module "web" {
  source      = "./modules/web"
  environment = var.environment
  replicas    = var.replicas
  port        = local.port
  db_network  = module.data.network
  credentials = module.data.credentials
  app_image   = var.images.app
  proxy_image = var.images.proxy
}

output "endpoint" {
  value = "http://127.0.0.1:${local.port}"
}

output "containers" {
  value = merge(module.web.ids, { db = module.data.id })
}

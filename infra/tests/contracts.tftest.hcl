mock_provider "docker" {}

variables {
  environment = "dev"
  replicas    = 2
  images = {
    app   = "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    db    = "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
    proxy = "sha256:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
  }
}

run "default_layout" {
  command = plan
  assert {
    condition     = output.endpoint == "http://127.0.0.1:18080" && toset(keys(output.containers)) == toset(["app-1", "app-2", "db", "proxy"])
    error_message = "Expected two replicas, DB and a loopback proxy."
  }
}

run "scaled_layout" {
  command = plan
  variables {
    environment = "prod"
    replicas    = 5
  }
  assert {
    condition     = output.endpoint == "http://127.0.0.1:18082" && length(output.containers) == 7
    error_message = "Scaling must retain the database and proxy."
  }
}

run "unknown_environment" {
  command = plan
  variables {
    environment = "development"
  }
  expect_failures = [var.environment]
}

run "single_replica" {
  command = plan
  variables {
    replicas = 1
  }
  expect_failures = [var.replicas]
}

run "fractional_replica" {
  command = plan
  variables {
    replicas = 2.5
  }
  expect_failures = [var.replicas]
}

run "upper_bound" {
  command = plan
  variables {
    replicas = 6
  }
  expect_failures = [var.replicas]
}

run "mutable_tag" {
  command = plan
  variables {
    images = {
      app   = "app:latest"
      db    = "db:latest"
      proxy = "nginx:latest"
    }
  }
  expect_failures = [var.images]
}

# Nginx response policy

Terraform provisions the proxy and its main configuration. Ansible owns one file inside the running proxy, `/etc/nginx/til.d/policy.conf`. Apply it after provisioning and whenever Terraform replaces the proxy. The playbook is safe to rerun after scaling.

Run from the repository root in a POSIX shell. Use a trusted checkout because the mounted Docker socket grants control of the host daemon.

```sh
docker build -t til-ansible:1 ansible
docker run --rm --network none \
  -v /var/run/docker.sock:/var/run/docker.sock -v "$PWD:/work:ro" \
  til-ansible:1 -e lab_env=dev
curl -fsS -D - -o /dev/null http://127.0.0.1:18080/healthz
```

With Ansible Core and the Docker CLI installed locally, run `ansible-playbook -i localhost, ansible/proxy.yml -e lab_env=dev`. The playbook defaults to `dev` and also accepts `stage` and `prod`. Append `--check` to validate a candidate without installing it or reloading Nginx.

## How to verify

1. Check for `X-Lab-Environment: dev`, `X-Content-Type-Options: nosniff` and `X-Frame-Options: DENY` in the HTTP response.
2. Run the same command again. Expect `changed=0` and no reload.

The playbook sends the rendered policy to the proxy over stdin. It tests a copy of the full configuration with the candidate include directory using `nginx -t`. A failed test leaves the deployed file untouched. A changed, valid policy replaces the old file by atomic rename on the same filesystem and triggers the reload handler.

Run one deployment per environment at a time. If the reload itself fails, inspect the proxy logs and rerun `docker exec til-dev-proxy nginx -s reload` after correcting the cause. The handler only runs on file changes.

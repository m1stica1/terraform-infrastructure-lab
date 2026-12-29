"""Portable helpers for an isolated Terraform root per environment."""
from pathlib import Path
import json
import re
import subprocess
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
IMAGES = json.loads((ROOT / "images.json").read_text(encoding="utf-8"))
SOCKET = "/var/run/docker.sock:/var/run/docker.sock"
LABEL = "io.github.m1stica1.til"
ENVIRONMENTS = ("dev", "stage", "prod")


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def run(*cmd, accept=(0,), echo=False, timeout=360):
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, encoding="utf-8",
                          errors="replace", timeout=timeout)
    if proc.returncode not in accept:
        raise RuntimeError(f"{cmd[0]} exited {proc.returncode}\n"
                           f"{proc.stdout[-2500:]}\n{proc.stderr[-1500:]}")
    if echo:
        print(proc.stdout.strip())
    return proc


def docker(*args, **kwargs):
    return run("docker", *args, **kwargs).stdout.strip()


def inspect(name):
    return json.loads(docker("container", "inspect", name))[0]


def prepare():
    print("Preparing the app and Ansible runner", flush=True)
    for name in ("app", "ansible"):
        # A timestamped BuildKit attestation changes the local manifest ID on every build.
        docker("build", "--provenance=false", "-t", f"til-{name}:1", name, timeout=600)
    for name in ("db", "proxy"):
        if run("docker", "image", "inspect", IMAGES[name], accept=(0, 1)).returncode:
            docker("pull", IMAGES[name])


def image_ids():
    result = json.loads(docker("image", "inspect", "til-app:1", IMAGES["db"], IMAGES["proxy"]))
    return {key: item["Id"] for key, item in zip(("app", "db", "proxy"), result, strict=True)}


def changes(lines):
    events = [json.loads(line) for line in lines.splitlines() if line.strip()]
    return {event["change"]["resource"]["addr"]: event["change"]["action"]
            for event in events if event["type"] == "planned_change"}


class Lab:
    def __init__(self, env):
        require(env in ENVIRONMENTS, "Unknown profile")
        self.env = env
        self.prefix = f"til-{env}-"
        self.path = f"/work/.run/{env}"
        self.local = ROOT / ".run" / env
        self.local.mkdir(exist_ok=True, parents=True)
        self.planfile = f"{self.path}/{uuid4().hex}.tfplan"
        self.images = None

    def tf(self, *args, **kwargs):
        return run("docker", "run", "--rm", "-v", SOCKET, "-v", f"{ROOT}:/work",
                   "-w", "/work/infra", "-e", f"TF_DATA_DIR={self.path}/.terraform",
                   IMAGES["terraform"], *args, **kwargs)

    def init(self):
        print(f"Initializing {self.env}", flush=True)
        self.tf("init", "-input=false", "-no-color", "-lockfile=readonly",
                f"-backend-config=path={self.path}/terraform.tfstate")

    def outputs(self):
        out = json.loads(self.tf("output", "-json").stdout)
        require("containers" in out, "Run up first")
        return {key: entry["value"] for key, entry in out.items()}

    def owned(self, key, outputs):
        cid = outputs["containers"][key]
        item = inspect(cid)
        require(item["Name"] == "/" + self.prefix + key and
                item["Config"]["Labels"].get(LABEL) == self.env and item["Id"] == cid,
                f"Unexpected container for {key}")
        return cid

    def plan(self, replicas=None, destroy=False):
        if self.images is None:
            self.images = image_ids()
        opts = ["plan", "-input=false", "-json", "-detailed-exitcode",
                f"-out={self.planfile}", f"-var-file=environments/{self.env}.tfvars",
                "-var=images=" + json.dumps(self.images, separators=(",", ":"))]
        if replicas is not None:
            opts.append(f"-var=replicas={replicas}")
        if destroy:
            opts.append("-destroy")
        proc = self.tf(*opts, accept=(0, 2))
        planned = changes(proc.stdout)
        print(f"{self.env} plan (exit {proc.returncode}): {planned}", flush=True)
        require(bool(planned) == (proc.returncode == 2),
                "Unexpected output-only change. Inspect terraform plan before applying.")
        return planned

    def apply(self, replicas=None, *, expected=None, destroy=False):
        planned = self.plan(replicas, destroy)
        if expected is not None:
            require(planned == expected, f"Unexpected plan, expected {expected}")
        if not destroy and planned:
            existing = set(docker("volume", "ls", "--format", "{{.Name}}").splitlines())
            for addr, action in planned.items():
                if "docker_volume." in addr:
                    require(action == "create", "Refusing to modify persistent storage")
                    key = json.loads(addr.split("[", 1)[1][:-1])
                    require(self.prefix + key not in existing,
                            f"Untracked {self.prefix}{key} volume. Restore matching state first.")
        if planned:
            self.tf("apply", "-input=false", "-no-color", self.planfile)
        return planned

    def configure(self):
        self.owned("proxy", self.outputs())
        text = docker("run", "--rm", "--network", "none", "-v", SOCKET,
                      "-v", f"{ROOT}:/work:ro", "til-ansible:1", "-e", f"lab_env={self.env}")
        result = re.search(r"changed=(\d+)\s+unreachable=0\s+failed=0", text)
        require(result, "Missing successful Ansible recap")
        count = int(result[1])
        print(f"{self.env} Ansible changed={count}", flush=True)
        return count

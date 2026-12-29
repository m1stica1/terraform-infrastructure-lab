"""Operate the lab using Python 3.11+ and a local Linux Docker engine."""
from collections import Counter
from datetime import datetime, timezone
from http.client import HTTPException
from urllib.request import build_opener, ProxyHandler
import argparse
import json
import subprocess
import sys
import time

from runner import Lab, ENVIRONMENTS, ROOT, docker, inspect, prepare, require, run

HTTP = build_opener(ProxyHandler({}))
COMPOSE = ("compose", "-f", "monitoring/compose.yaml")
APP = 'module.web.docker_container.app["app-{}"]'


def request(outputs, env):
    url = outputs["endpoint"] + "/healthz"
    require(url.startswith("http://127.0.0.1:"), "Expected loopback endpoint")
    with HTTP.open(url, timeout=6) as response:
        require(response.status == 200 and response.headers.get("X-Lab-Environment") == env,
                "Invalid response status or environment header")
        data = json.load(response)
    name = data.pop("instance")
    require(data == {"status": "ok", "orders": 3, "total_cents": 12500, "environment": env},
            f"Unexpected response from {name}: {data}")
    return name


def sample(outputs, env, expected=None, count=20):
    target = expected or (set(outputs["containers"]) - {"proxy", "db"})
    hits = Counter(request(outputs, env) for _ in range(count))
    require(set(hits) == target, f"Expected {target}, got {hits}")
    print(f"{env} HTTP 200: {dict(hits)}", flush=True)
    return dict(hits)


def ready(outputs, env):
    # Allow Docker DNS to converge after a network endpoint changes.
    deadline = time.monotonic() + 40
    target = set(outputs["containers"]) - {"proxy", "db"}
    seen = set()
    while seen != target:
        try:
            name = request(outputs, env)
            seen.add(name)
            if name not in target:
                seen.clear()
        except (OSError, RuntimeError, HTTPException):
            seen.clear()
        require(time.monotonic() < deadline, f"Timeout waiting for {target}, saw {seen}")
        time.sleep(0.25)
    return sample(outputs, env)


def monitor(phase):
    print(f"Checking monitoring: {phase}", flush=True)
    return json.loads(run(sys.executable, "monitoring/check.py", phase).stdout)


def outage(lab, outputs, monitoring):
    result = {}
    cid = lab.owned("app-2", outputs)
    if monitoring:
        require(not docker(*COMPOSE, "ps", "-aq"), "Stop the existing til-mon project first")
    try:
        if monitoring:
            docker(*COMPOSE, "up", "-d", timeout=600)
            result["healthy"] = monitor("healthy")
        try:
            docker("stop", "-t", "3", cid)
            require(not inspect(cid)["State"]["Running"], "Replica did not stop")
            result["during_outage"] = sample(outputs, lab.env, {"app-1"})
            if monitoring:
                result["degraded"] = monitor("degraded")
        finally:
            docker("start", cid)
        result["after_restart"] = ready(outputs, lab.env)
        if monitoring:
            result["recovered"] = monitor("recovered")
    finally:
        if monitoring:
            docker(*COMPOSE, "down", "-v")
    return result


def drill(lab, monitoring):
    require(lab.env == "dev", "Fault injection is limited to dev")
    dest = ROOT / ".run" / "drill.json"
    dest.unlink(missing_ok=True)
    report = {"started_utc": datetime.now(timezone.utc).isoformat(),
              "engine": docker("version", "--format", "{{.Server.Version}}"),
              "terraform": json.loads(lab.tf("version", "-json").stdout)["terraform_version"]}
    original = lab.outputs()
    ids = original["containers"]
    require(set(ids) == {"proxy", "db", "app-1", "app-2"}, "Run up with default dev settings")
    for key in ids:
        lab.owned(key, original)
    lab.apply(expected={})
    report["ansible_changes"] = lab.configure()
    require(report["ansible_changes"] == 0, "Second Ansible pass changed the policy")
    report["baseline"] = ready(original, lab.env)
    report["failover"] = outage(lab, original, monitoring)

    cid = lab.owned("app-1", original)
    docker("update", "--restart=always", cid)
    require(inspect(cid)["HostConfig"]["RestartPolicy"]["Name"] == "always", "Drift not injected")
    report["drift"] = lab.apply(expected={APP.format(1): "update"})
    require(inspect(cid)["HostConfig"]["RestartPolicy"]["Name"] == "unless-stopped",
            "Restart policy was not restored in place")

    old = lab.owned("app-2", original)
    docker("rm", "-f", old)
    report["recreate"] = lab.apply(expected={APP.format(2): "create"})
    healed = lab.outputs()
    require(lab.owned("app-2", healed) != old, "Missing replacement")
    report["after_recreate"] = ready(healed, lab.env)

    report["scale_out"] = lab.apply(3, expected={APP.format(3): "create"})
    expanded = lab.outputs()
    report["three_replicas"] = ready(expanded, lab.env)
    report["scale_in"] = lab.apply(expected={APP.format(3): "delete"})
    restored = lab.outputs()
    require(healed == restored, "Scale cycle changed another resource")
    for key in ("db", "proxy", "app-1"):
        require(ids[key] == lab.owned(key, restored), f"{key} was replaced")
    db = lab.owned("db", restored)
    recovery = json.loads(docker("exec", db, "sh", "/opt/til/drill.sh"))
    require(recovery["status"] == "passed" and recovery["restored_id"] == 2 and
            recovery["preserved_id"] == 9001 and recovery["merged_total_cents"] == 14000
            and recovery["final_total_cents"] == 12500, "Recovery evidence mismatch")
    report["recovery"] = recovery
    report["final"] = ready(restored, lab.env)
    report["final_plan"] = lab.apply(expected={})
    report["finished_utc"] = datetime.now(timezone.utc).isoformat()
    report["status"] = "passed"
    dest.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print("Drill passed. Report saved to .run/drill.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["up", "plan", "check", "configure", "drill", "down"])
    parser.add_argument("--env", choices=ENVIRONMENTS, default="dev")
    parser.add_argument("--replicas", type=int, choices=range(2, 6))
    parser.add_argument("--monitoring", action="store_true", help="Verify alert delivery during drill")
    args = parser.parse_args()
    cmd = args.command
    if args.replicas and cmd not in {"plan", "up"}:
        parser.error("--replicas is available for plan or up")
    if args.monitoring and cmd != "drill":
        parser.error("--monitoring is a drill option")
    lab = Lab(args.env)
    if cmd in {"up", "plan"}:
        prepare()
        lab.init()
    if cmd == "plan":
        lab.plan(args.replicas)
    if cmd == "up":
        lab.apply(args.replicas)
        lab.configure()
    if cmd in {"up", "check"}:
        outputs = lab.outputs()
        ready(outputs, lab.env)
        print(outputs["endpoint"])
    if cmd == "configure":
        lab.configure()
    if cmd == "drill":
        drill(lab, args.monitoring)
    if cmd == "down":
        if not (lab.local / "terraform.tfstate").is_file():
            print("No local state. Nothing to remove.")
            return
        lab.apply(destroy=True)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, subprocess.TimeoutExpired) as error:
        sys.exit(str(error))

"""Check three running labs on the same Docker engine without changing them."""
import json
from datetime import datetime, timezone
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab import sample
from runner import ENVIRONMENTS, ROOT, Lab, docker, inspect, require


def check():
    report = {}
    seen = set()
    for env, port, size in zip(ENVIRONMENTS, (18080, 18081, 18082), (2, 2, 3), strict=True):
        lab = Lab(env)
        out = lab.outputs()
        require(out["endpoint"] == f"http://127.0.0.1:{port}", "Unexpected endpoint")
        require(len(out["containers"]) == size + 2, "Unexpected replica count")
        data, web = (lab.prefix + name for name in ("data", "web"))
        bridges = json.loads(docker("network", "inspect", data, web))
        require(bridges[0]["Internal"] and not bridges[1]["Internal"], "Unexpected network scope")
        volumes = {lab.prefix + v for v in ("pgdata", "backups", "credentials")}
        for key in out["containers"]:
            item = inspect(lab.owned(key, out))
            networks = set(item["NetworkSettings"]["Networks"])
            published = item["HostConfig"]["PortBindings"] or {}
            mounts = {v["Name"]: v["RW"] for v in item["Mounts"] if v["Type"] == "volume"}
            if key == "proxy":
                require(networks == {web} and not mounts, "Proxy crossed the data boundary")
                require(published == {"80/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(port)}]},
                        "Proxy must listen only on loopback")
            elif key == "db":
                require(networks == {data} and not published, "Database exposed")
                require(set(mounts) == volumes, "Unexpected database volume")
            else:
                require(networks == {data, web} and not published, "Unexpected application networks")
                require(mounts == {lab.prefix + "credentials": False}, "Unexpected credential access")
        resources = volumes | {b["Id"] for b in bridges} | set(out["containers"].values())
        require(seen.isdisjoint(resources), "Shared resource between profiles")
        seen.update(resources)
        report[env] = {"endpoint": out["endpoint"], "responses": sample(out, env),
                       "containers": size + 2, "volumes": len(volumes), "networks": len(bridges)}
    report["checked_utc"] = datetime.now(timezone.utc).isoformat()
    report["status"] = "passed"
    dest = ROOT / ".run" / "profiles.json"
    dest.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print("Profile isolation passed. Report saved to .run/profiles.json")


if __name__ == "__main__":
    check()

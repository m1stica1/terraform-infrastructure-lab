"""Check the dev dashboard and prove delivery of a matched alert pair."""
import argparse
from datetime import datetime
from http.client import HTTPException
import json
from pathlib import Path
import time
from urllib.parse import urlencode
from urllib.request import urlopen


GRAFANA = "http://127.0.0.1:23000/api"
PROM = GRAFANA + "/datasources/proxy/uid/til-prom/api/v1"
SINK = "http://127.0.0.1:29094/events"
SPEC = Path(__file__).parent / "grafana/dashboards/orders.json"
ALERT = "ReplicaUnavailable"


def get(url):
    with urlopen(url, timeout=4) as response:
        return json.load(response)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def verify_delivery(mode, events, down, firing):
    history = [item for item in events if item["name"] == ALERT]
    if mode == "healthy":
        return []
    require(history, "Waiting for a webhook from Alertmanager")
    last = history[-1]
    if mode == "degraded":
        require(last["status"] == "firing" and last["component"] == down,
                f"Waiting for firing event on {down}")
        require(len(firing) == 1 and firing[0]["labels"]["component"] == down,
                "Firing alert and failed replica do not match")
        active = datetime.fromisoformat(firing[0]["activeAt"].replace("Z", "+00:00"))
        sent = datetime.fromisoformat(last["start"].replace("Z", "+00:00"))
        require(sent >= active, "Stale webhook from a previous drill")
        return [last]
    require(last["status"] == "resolved", "Waiting for resolved webhook")
    matches = [item for item in history[:-1] if item["status"] == "firing"
               and (item["component"], item["start"]) == (last["component"], last["start"])]
    require(matches, "Resolution has no corresponding firing event")
    return [matches[-1], last]


def check(mode):
    spec = json.loads(SPEC.read_text(encoding="utf-8"))
    dashboard = get(GRAFANA + "/dashboards/uid/" + spec["uid"])["dashboard"]
    panels = {p["id"]: p for p in dashboard["panels"]}
    groups = get(PROM + "/rules")["data"]["groups"]
    rules = [r for g in groups if g["name"] == "orders" for r in g["rules"]]
    require(len(rules) == 4 and all(r["health"] == "ok" for r in rules), "Rules not ready")
    firing = [a for r in rules for a in (r.get("alerts") or []) if a["state"] == "firing"]
    active = [a["labels"]["alertname"] for a in firing]
    require(active == ([ALERT] if mode == "degraded" else []), f"Firing alerts: {active}")

    ready = {}
    expected = [1, 1 if mode == "degraded" else 2, 1, 3]
    for item in spec["panels"]:
        panel = panels[item["id"]]
        query = panel["targets"][0]["expr"]
        require(query == item["targets"][0]["expr"] and panel["datasource"]["uid"] == "til-prom",
                f"Unexpected configuration in {item['title']}")
        series = get(PROM + "/query?" + urlencode({"query": query}))["data"]["result"]
        if item["id"] <= 4:
            values = [float(s["value"][1]) for s in series]
            require(values == [expected[item["id"] - 1]], f"{item['title']} returned {values}")
        else:
            samples = {s["metric"]["component"]: float(s["value"][1]) for s in series}
            require(set(samples) == {"proxy", "app-1", "app-2"}, f"Missing probes: {samples}")
            if item["id"] == 5:
                ready = samples
    failed = [name for name, value in ready.items() if not value]
    require(ready["proxy"] == 1 and len(failed) == int(mode == "degraded"), f"Readiness: {ready}")
    delivery = verify_delivery(mode, get(SINK), next(iter(failed), None), firing)
    return {"phase": mode, "readiness": ready, "firing": active, "notifications": delivery,
            "panels": len(panels), "rules": len(rules)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["healthy", "degraded", "recovered"])
    args = parser.parse_args()
    deadline = time.monotonic() + (120 if args.phase == "healthy" else 60)
    while True:
        try:
            print(json.dumps(check(args.phase), sort_keys=True))
            break
        except (OSError, HTTPException, ValueError, KeyError) as error:
            if time.monotonic() >= deadline:
                raise SystemExit(f"Monitoring {args.phase} failed: {error}")
            time.sleep(2)

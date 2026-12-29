"""Validate the lab with pinned tools, no Docker socket or deployed environment."""
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]


def run(image, *args, mounts, cwd="/work", options=(), online=False, capture=False):
    if not re.fullmatch(r"[a-z0-9][\w./:-]+@sha256:[0-9a-f]{64}", image):
        raise ValueError(f"Expected a pinned image, got {image!r}")
    cmd = ["docker", "run", "--rm", "--workdir", cwd]
    if not online:
        cmd += ["--network", "none"]
    for folder in mounts:
        source = ROOT / folder
        if source.resolve() != source or not source.is_dir():
            raise ValueError(f"Expected a local directory at {source}")
        cmd += ["-v", f"{source}:/work/{folder}:ro"]
    print("+", image.split("@")[0], *args, flush=True)
    return subprocess.run([*cmd, *options, image, *args], check=not capture,
                          stdout=subprocess.PIPE if capture else None)


def terraform(image):
    # Keep provider downloads and module metadata away from every live workspace.
    with TemporaryDirectory() as scratch:
        options = ["-v", f"{scratch}:/work/.run/validate",
                   "-e", "TF_DATA_DIR=/work/.run/validate/.terraform",
                   "-e", "CHECKPOINT_DISABLE=1", "-e", "HOME=/tmp"]
        if hasattr(os, "getuid"):
            options += ["--user", f"{os.getuid()}:{os.getgid()}"]
        for args in [
            ("fmt", "-check", "-recursive"),
            ("init", "-backend=false", "-lockfile=readonly", "-input=false"),
            ("validate",),
            ("test",),
        ]:
            run(image, *args, "-no-color", mounts=["infra", "database"],
                cwd="/work/infra", options=options, online=args[0] == "init")


def check_policies(image):
    scan = run(image, "--skip-download", "--framework", "terraform", "-d", "/work/infra",
               "--external-checks-dir", "/work/tests/policies", "--output", "json",
               mounts=["infra", "database", "tests/policies"], capture=True)
    report = json.loads(scan.stdout)
    summary = report.get("summary", report)
    print("Checkov Terraform", summary, flush=True)
    records = report.get("results", {})
    for issue in records.get("failed_checks", []):
        print(issue["resource"], issue["check_id"], issue["check_name"])
    scan.check_returncode()
    # Checkov can exit successfully with no matching policies. Require coverage.
    for policy in ("CKV_TIL_1", "CKV_TIL_2", "CKV_TIL_3"):
        covered = {item["resource"].split(".")[-1] for item in records.get("passed_checks", [])
                   if item["check_id"] == policy}
        missing = {"app", "db", "proxy"} - covered
        if missing:
            raise SystemExit(f"{policy} missing for {sorted(missing)}")


def main():
    images = json.loads((ROOT / "images.json").read_text(encoding="utf-8"))
    print("+ docker compose config", flush=True)
    compose = subprocess.check_output(
        ["docker", "compose", "-f", "monitoring/compose.yaml", "config", "--format", "json"],
        cwd=ROOT,
    )
    services = json.loads(compose)["services"]
    terraform(images["terraform"])
    run(images["tflint"], "--recursive", mounts=["infra", "database"], cwd="/work/infra")
    check_policies(images["checkov"])
    run(images["checkov"], "--skip-download", "--framework", "dockerfile",
        "-f", "/work/app/Dockerfile", mounts=["app"])
    run(services["sink"]["image"], "python", "-B", "-m", "unittest", "discover",
        "-s", "tests", mounts=["app", "tests"])
    for args in [("check", "config", "prometheus.yml"), ("test", "rules", "rules.test.yml")]:
        run(services["prometheus"]["image"], *args, mounts=["monitoring/prometheus"],
            cwd="/work/monitoring/prometheus", options=["--entrypoint", "/bin/promtool"])
    print("All checks passed.")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        raise SystemExit(error.returncode) from None

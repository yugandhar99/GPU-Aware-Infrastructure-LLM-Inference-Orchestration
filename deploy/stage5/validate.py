"""Offline checks for lab-specific deployment boundaries and repository links."""
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

import yaml


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def load(path):
    return yaml.safe_load(Path(path).read_text())


def kubernetes():
    kind = load("deploy/stage2/kind.yaml")
    require(kind == {"apiVersion": "kind.x-k8s.io/v1alpha4", "kind": "Cluster",
                     "nodes": [{"role": "control-plane"}]}, "Unexpected Kind topology")
    rendered = subprocess.check_output(["kubectl", "kustomize", "deploy/stage2"], text=True)
    pod, = yaml.safe_load_all(rendered)
    require((pod["apiVersion"], pod["kind"]) == ("v1", "Pod"), "Expected one v1 Pod")
    spec = pod["spec"]
    require(spec["automountServiceAccountToken"] is False, "Pod mounts a service account token")
    for key in ("hostNetwork", "hostPID", "hostIPC", "volumes", "initContainers", "ephemeralContainers"):
        require(not spec.get(key), f"Unexpected Pod field {key}")
    security = spec["securityContext"]
    require(security["runAsNonRoot"] is True and security["runAsUser"] > 0
            and security["seccompProfile"]["type"] == "RuntimeDefault", "Pod security policy failed")
    container, = spec["containers"]
    context = container["securityContext"]
    require(context["allowPrivilegeEscalation"] is False and not context.get("privileged")
            and context["readOnlyRootFilesystem"] is True
            and context["capabilities"] == {"drop": ["ALL"]}, "Container security policy failed")
    require(not any("hostPort" in port for port in container.get("ports", [])), "Pod requests a host port")
    for field in ("requests", "limits"):
        quantity = container["resources"][field]["nvidia.com/gpu"]
        require(type(quantity) is int and quantity == 1, f"Invalid GPU {field}: {quantity!r}")
    print("PASS: offline Kind structure and rendered v1 Pod with equal integer GPU quantities of 1")


def compose():
    rendered = subprocess.check_output(
        ["docker", "compose", "-f", "deploy/stage4/compose.yaml",
         "config", "--no-env-resolution", "--format", "json"], text=True,
    )
    services = json.loads(rendered)["services"]
    require(set(services) == {"api", "prometheus", "grafana"}, "Unexpected Compose service set")
    for name, service in services.items():
        require(service.get("network_mode") in (None, "bridge"), f"{name}: unexpected network mode")
        require(not service.get("privileged"), f"{name}: privileged mode")
        ports = service["ports"]
        require(ports and all(port["host_ip"] == "127.0.0.1" for port in ports),
                f"{name}: published port must bind to IPv4 loopback")
    api = services["api"]
    require(api["read_only"] is True and "ALL" in api["cap_drop"]
            and "no-new-privileges:true" in api["security_opt"], "API Compose sandbox weakened")
    grafana = services["grafana"]["environment"]
    require(grafana["GF_AUTH_ANONYMOUS_ENABLED"] == "false"
            and grafana["GF_USERS_ALLOW_SIGN_UP"] == "false", "Grafana login policy weakened")
    print("PASS: three loopback-only services, Grafana login controls and API runtime sandbox")


def source():
    paths = subprocess.check_output(["git", "ls-files", "-z", "--cached", "--others",
                                     "--exclude-standard"]).decode().split("\0")
    count = 0
    for name in paths:
        path = Path(name)
        if path.suffix == ".py" and path.is_file():
            compile(path.read_bytes(), name, "exec")
            count += 1
        if path.suffix == ".sh" and path.is_file():
            subprocess.run(["bash", "-n", name], check=True)
    print(f"PASS: {count} Python files compile and shell scripts parse")


def links():
    files = [Path("README.md"), *Path("docs").rglob("*.md")]
    count = 0
    for path in files:
        for href in re.findall(r"\]\(([^\s)]+)\)", path.read_text()):
            if re.match(r"\w+:", href):
                continue
            name, _, anchor = unquote(href).partition("#")
            target = path.parent / name if name else path
            require(target.exists(), f"{path}: broken link {href}")
            if anchor and target.suffix == ".md":
                headings = re.findall(r"^#{1,6} (.+)$", target.read_text(), re.MULTILINE)
                slugs = {re.sub(r"[^\w -]", "", heading.lower()).replace(" ", "-")
                         for heading in headings}
                require(anchor in slugs, f"{path}: missing heading {href}")
            count += 1
    screenshot = Path("docs/images/stage4-grafana.png")
    original = subprocess.check_output(["git", "show", "a07ae72:docs/images/stage4-grafana.png"])
    require(screenshot.read_bytes() == original, "Original Stage 4 capture changed")
    print(f"PASS: {count} local Markdown links across {len(files)} files; original dashboard PNG unchanged")


if __name__ == "__main__":
    {"kubernetes": kubernetes, "compose": compose, "source": source, "links": links}[sys.argv[1]]()

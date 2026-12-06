"""Print sanitized scanner results and enforce the application gate."""
import csv
import json
import sys
from collections import Counter
from pathlib import Path


def read_report(name):
    return json.loads((folder / f"{name}.json").read_text())


folder = Path(sys.argv[1])
gate = sys.argv[2] == "gate"
blocked = False
names = ("dependencies", "api") if gate else ("prometheus", "grafana")
writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
writer.writerow(("scan", "component", "class", "advisory", "package", "severity", "installed", "fixed"))

for name in names:
    report = read_report(name)
    totals = Counter()
    results = report.get("Results") or []
    if not results:
        raise SystemExit(f"{name}: no components analyzed")
    if name == "dependencies":
        for path in ("requirements.txt", "deploy/stage5/requirements.txt"):
            component = next((result for result in results if result["Target"] == path), {})
            installed = {pkg["Name"].lower().replace("_", "-"): pkg["Version"]
                         for pkg in component.get("Packages", [])}
            expected = dict(line.strip().lower().replace("_", "-").split("==")
                            for line in Path(path).read_text().splitlines())
            if installed != expected:
                raise SystemExit(f"{path}: Trivy package coverage differs from the pins")
            print(f"# {path}: {len(installed)} pinned packages analyzed")
    else:
        image_id = report.get("Metadata", {}).get("ImageID")
        if not image_id:
            raise SystemExit(f"{name}: missing local image ID")
        print(f"# {name} {report['ArtifactName']} {image_id}")
    for result in results:
        for item in result.get("Vulnerabilities") or []:
            totals[item["Severity"]] += 1
            writer.writerow((name, result["Target"], result["Class"], item["VulnerabilityID"],
                             item["PkgName"], item["Severity"], item["InstalledVersion"],
                             item.get("FixedVersion") or "unlisted"))
    levels = ("CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN")
    print(f"# {name}: " + " ".join(f"{level}={totals[level]}" for level in levels))
    blocked |= bool(gate and (totals["HIGH"] or totals["CRITICAL"]))

if gate:
    secrets = read_report("secrets").get("Results") or []
    findings = sum(len(result.get("Secrets") or []) for result in secrets)
    print(f"# Source secret findings: {findings}")
    blocked |= bool(findings)

sys.exit(int(blocked))

#!/usr/bin/env bash
set -euo pipefail
destination=${1:?Pass the directory where Trivy should be installed}
mkdir -p "$destination"
archive=$(mktemp "$destination/trivy.XXXXXXXX")
trap 'rm -f "$archive"' EXIT
curl --fail --silent --show-error --location --retry 3 \
  https://github.com/aquasecurity/trivy/releases/download/v0.77.0/trivy_0.77.0_Linux-64bit.tar.gz \
  --output "$archive"
echo "c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6  $archive" | sha256sum --check
tar -xzf "$archive" -C "$destination" trivy

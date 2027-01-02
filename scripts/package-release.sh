#!/usr/bin/env bash
# Package a built ./bloodrouter binary into dist/ as a release tarball.
# Usage: bash scripts/package-release.sh <version> <platform>
#   e.g. bash scripts/package-release.sh v0.1.0 linux-x86_64
set -euo pipefail
cd "$(dirname "$0")/.."

VERSION="${1:?usage: package-release.sh <version> <platform>}"
PLATFORM="${2:?usage: package-release.sh <version> <platform>}"
NAME="bloodrouter-${VERSION}-${PLATFORM}"

[ -x ./bloodrouter ] || { echo "missing ./bloodrouter binary; run blood build first" >&2; exit 1; }

rm -rf dist
mkdir -p "dist/$NAME/examples" "dist/$NAME/scripts" "dist/$NAME/docs"
cp bloodrouter "dist/$NAME/"
cp README.md LICENSE mock_upstream.py "dist/$NAME/"
cp examples/config.demo.json examples/config.9routerx.json \
   examples/bloodrouter.service "dist/$NAME/examples/"
cp scripts/demo.sh "dist/$NAME/scripts/"
cp docs/DECISIONS.md "dist/$NAME/docs/"
chmod +x "dist/$NAME/bloodrouter" "dist/$NAME/scripts/demo.sh"

tar -czf "dist/$NAME.tar.gz" -C dist "$NAME"
rm -rf "dist/$NAME"
(cd dist && sha256sum "$NAME.tar.gz" > "$NAME.tar.gz.sha256")
ls -lh dist/

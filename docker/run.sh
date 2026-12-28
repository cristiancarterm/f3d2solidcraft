#!/usr/bin/env bash
# Run a command in the test bench with the repo mounted at /repo.
#   docker/run.sh                          the test suite
#   F3D2SC_FIXTURES=../designs F3D2SC_OUT=/tmp/out \
#     docker/run.sh python -m f3d2solidcraft /fixtures/x.f3d -o /out/x.sc --report
# Designs to convert stay outside the repo: F3D2SC_FIXTURES is mounted read-only at /fixtures and
# F3D2SC_OUT, where the outputs go, at /out.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
image="${F3D2SC_IMAGE:-f3d2solidcraft-bench:sc0.75.0}"  # another tag: build it first (Dockerfile ARGs)
docker image inspect "$image" >/dev/null 2>&1 || docker build -t "$image" "$here/docker"
mounts=(-v "$here:/repo")
[ -n "${F3D2SC_FIXTURES:-}" ] && mounts+=(-v "$(cd "$F3D2SC_FIXTURES" && pwd):/fixtures:ro")
[ -n "${F3D2SC_OUT:-}" ] && mkdir -p "$F3D2SC_OUT" && mounts+=(-v "$(cd "$F3D2SC_OUT" && pwd):/out")
[ $# -eq 0 ] && set -- python -m pytest -q -p no:cacheprovider --ignore=tests/app
exec docker run --rm -i "${mounts[@]}" -e HOME=/tmp/home "$image" "$@"

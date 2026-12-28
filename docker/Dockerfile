# Test bench: the converter against a pinned SolidCraft CLI and cadmpeg, Linux aarch64.
# The repo is mounted at /repo at run time (see docker/run.sh); nothing of it is baked in.
FROM python:3.13-slim-bookworm

ARG SOLIDCRAFT_VERSION=0.75.0
ARG SOLIDCRAFT_SHA256=801548e43775e52b1fb2e6aa6a3ce4597ca495ec4f7366acdca17da820e0b28d
# cadmpeg 0.6.11 is the version the converter reads (scripts/fetch_cadmpeg.py, CI). 0.7 writes IR 11,
# which the reader refuses; that bench is built with
#   --build-arg CADMPEG_VERSION=0.7.18
#   --build-arg CADMPEG_SHA256=af57b2b1d11ffc42adacc41e41b9c5de12e0b94943681c0ceb1cc419dbe5f8d8
ARG CADMPEG_VERSION=0.6.11
ARG CADMPEG_SHA256=37d647c6df6cadc114c02f5de67d815b1046751c609db64551d29de43efcc724

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl xz-utils \
    && rm -rf /var/lib/apt/lists/*

# Checked against the release's SHA256SUMS.txt (SolidCraft) and .sha256 (cadmpeg).
RUN set -eux; \
    mkdir -p /opt/solidcraft /opt/cadmpeg /tmp/dl; cd /tmp/dl; \
    curl -fsSL -o sc.tar.gz "https://github.com/tangency-labs/solidcraft/releases/download/v${SOLIDCRAFT_VERSION}/solidcraft-cli-${SOLIDCRAFT_VERSION}-linux-aarch64.tar.gz"; \
    echo "${SOLIDCRAFT_SHA256}  sc.tar.gz" | sha256sum -c -; \
    tar -xzf sc.tar.gz -C /opt/solidcraft; \
    curl -fsSL -o cm.tar.xz "https://github.com/cadmpeg/cadmpeg/releases/download/v${CADMPEG_VERSION}/cadmpeg-aarch64-unknown-linux-gnu.tar.xz"; \
    echo "${CADMPEG_SHA256}  cm.tar.xz" | sha256sum -c -; \
    tar -xJf cm.tar.xz -C /opt/cadmpeg; \
    cd /; rm -rf /tmp/dl; \
    ln -s "$(find /opt/solidcraft -type f -name solidcraft-cli | head -1)" /usr/local/bin/solidcraft-cli; \
    ln -s "$(find /opt/cadmpeg -type f -name cadmpeg | head -1)" /usr/local/bin/cadmpeg; \
    solidcraft-cli --version; cadmpeg --version

RUN pip install --no-cache-dir "zstandard>=0.22" "pytest>=8" "ruff>=0.5"

# The console script an install would put beside the interpreter (tests/test_cli.py runs it); the
# package itself is the mounted repo, on PYTHONPATH.
RUN printf '#!/usr/local/bin/python\nimport sys\nfrom f3d2solidcraft.cli import main\nsys.exit(main())\n' \
        > /usr/local/bin/f3d2solidcraft \
    && chmod +x /usr/local/bin/f3d2solidcraft

RUN useradd --create-home --uid 1000 bench
USER bench
ENV PYTHONPATH=/repo/src PYTHONDONTWRITEBYTECODE=1
WORKDIR /repo

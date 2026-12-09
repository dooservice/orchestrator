FROM ubuntu:24.04@sha256:fe81560990fae86dc4743202b2cb4d3df98d0bcf949173cecef15ce1127ef852

LABEL org.opencontainers.image.source="https://github.com/dooservice/orchestrator" \
      org.opencontainers.image.description="The control plane of Dooservice" \
      org.opencontainers.image.licenses="AGPL-3.0-or-later"

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl ca-certificates tzdata \
    && rm -rf /var/lib/apt/lists/*

COPY dist/dooservice-orchestrator /opt/dooservice-orchestrator
RUN ln -s /opt/dooservice-orchestrator/dooservice-orchestrator /usr/local/bin/dooservice-orchestrator

ENV DOOSERVICE_CONFIG=/data/config.toml

# Not root. A deployment runs it as the owner of its data directory (`user:` in compose).
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin orchestrator
USER 10001

EXPOSE 3000

CMD ["dooservice-orchestrator"]

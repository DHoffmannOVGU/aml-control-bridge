# Browser version of AML Workbench, for hosting behind a website.
# Build from the repository root, so the image gets the extensions and amlbridge (core and
# control pack) from this repo:
#   docker build -f editors/theia-app/Dockerfile -t aml-workbench .
FROM node:22-bookworm AS build
RUN apt-get update && apt-get install -y --no-install-recommends libx11-dev libxkbfile-dev libsecret-1-dev python3 make g++ && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY examples examples
COPY editors/aml-workbench editors/aml-workbench
COPY editors/aml-control editors/aml-control
COPY editors/theia-app editors/theia-app
WORKDIR /src/editors/theia-app
RUN npm ci --no-audit --no-fund \
 && npm run plugins \
 && npm run build:browser \
 && npm prune --omit=dev

FROM node:22-bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-venv git libsecret-1-0 && rm -rf /var/lib/apt/lists/*
# amlbridge core and control pack for checking and generation inside the hosted editor
COPY pyproject.toml README.md LICENSE /opt/amlbridge/
COPY src /opt/amlbridge/src
COPY packs /opt/amlbridge/packs
RUN python3 -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir /opt/amlbridge /opt/amlbridge/packs/control
ENV PATH="/opt/venv/bin:${PATH}"
COPY --from=build /src/editors/theia-app /app
RUN useradd -m aml && mkdir -p /workspace && chown aml /workspace
USER aml
EXPOSE 3000
ENV THEIA_DEFAULT_PLUGINS=local-dir:/app/plugins
WORKDIR /app/applications/browser
CMD ["node", "lib/backend/main.js", "/workspace", "--hostname=0.0.0.0", "--port=3000"]

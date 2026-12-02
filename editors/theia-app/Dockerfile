# Browser version of AML Workbench, for hosting behind a website.
# Build context: this folder, with the AML Workbench .vsix copied to ./aml-workbench.vsix
#   and the amlbridge source copied to ./amlbridge (from the amlbridge bundle).
FROM node:22-bookworm AS build
RUN apt-get update && apt-get install -y --no-install-recommends libx11-dev libxkbfile-dev libsecret-1-dev python3 make g++ unzip && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY . .
RUN npm ci --no-audit --no-fund \
 && mkdir -p plugins/aml-workbench && cd plugins/aml-workbench && unzip -q ../../aml-workbench.vsix 'extension/*' && mv extension/* . && rmdir extension && cd /app \
 && npm run build:browser \
 && npm prune --omit=dev

FROM node:22-bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-venv git libsecret-1-0 && rm -rf /var/lib/apt/lists/*
# amlbridge for validation and generation inside the hosted editor
COPY amlbridge /opt/amlbridge
RUN python3 -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir /opt/amlbridge
ENV PATH="/opt/venv/bin:${PATH}"
WORKDIR /app
COPY --from=build /app /app
RUN useradd -m aml && mkdir -p /workspace && chown aml /workspace
USER aml
EXPOSE 3000
ENV THEIA_DEFAULT_PLUGINS=local-dir:/app/plugins
WORKDIR /app/applications/browser
CMD ["node", "lib/backend/main.js", "/workspace", "--hostname=0.0.0.0", "--port=3000"]

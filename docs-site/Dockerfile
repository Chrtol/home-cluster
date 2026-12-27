# Build from the repo root: docker build -f docs-site/Dockerfile .
FROM docker.io/library/node:26-alpine@sha256:5f34ae846dc28d3666d2929d94301a3cf79ca946c36f467525ee869dfb171e33 AS build
WORKDIR /repo/docs-site
ENV ASTRO_TELEMETRY_DISABLED=1 DOCS_ONLY=1
COPY docs-site/package.json docs-site/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY docs-site/ ./
COPY docs/ /repo/docs/
COPY README.md /repo/
RUN npm run build

FROM docker.io/nginxinc/nginx-unprivileged:1.31-alpine@sha256:b5047b9b76845eac124358373c6852377c52e4b05834a47647e955dd91cb8f1e
COPY docs-site/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /repo/docs-site/dist/ /usr/share/nginx/html/

FROM node:22-alpine@sha256:c610fcdfb1d5b4740dd70c284ed3cb16bb857e0f7166196e36a5501df7a3aa32 AS frontend

ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0
ARG VITE_MAP_TILE_URL
ARG VITE_MAP_ATTRIBUTION_TEXT
ARG VITE_MAP_ATTRIBUTION_URL
ENV VITE_MAP_TILE_URL=${VITE_MAP_TILE_URL}
ENV VITE_MAP_ATTRIBUTION_TEXT=${VITE_MAP_ATTRIBUTION_TEXT}
ENV VITE_MAP_ATTRIBUTION_URL=${VITE_MAP_ATTRIBUTION_URL}

WORKDIR /app

COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN corepack enable && corepack prepare pnpm@11.5.2 --activate && pnpm --version && pnpm install --frozen-lockfile

COPY . .
RUN pnpm build

FROM nginx:alpine@sha256:db35bfc6b2951e7f8a72db5db120288c127ffaeeb4a6d4b95a26fead017d5913 AS server

COPY --from=frontend /app/.vite-build /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf

# Nginx must not depend on the host's privileged-port sysctl. Its runtime
# cache and PID locations are the only writable paths needed by this image.
RUN sed -i 's#^pid[[:space:]].*#pid /tmp/nginx.pid;#' /etc/nginx/nginx.conf \
  && chown -R nginx:nginx /var/cache/nginx

USER nginx

EXPOSE 8080

CMD ["nginx", "-g", "daemon off;"]

FROM node:26-alpine@sha256:86e5f875d14818ce8131f24a3e8936c20694140045b8f03b645e60534852424e
ENV NEXT_TELEMETRY_DISABLED=1 TZ=UTC HOME=/tmp
RUN apk add --no-cache chromium font-dejavu \
    && mkdir -p /opt/bisim /data /work && chown node:node /opt/bisim /data /work
WORKDIR /opt/bisim
COPY --chown=node:node package.json package-lock.json ./
USER node
RUN npm ci --ignore-scripts --no-audit --no-fund && npm cache clean --force
COPY reader.cjs reader.test.cjs ./
RUN node --test reader.test.cjs
COPY observer.cjs start.sh ./
WORKDIR /work
ENTRYPOINT []

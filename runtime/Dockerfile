FROM node:25-alpine@sha256:bdf2cca6fe3dabd014ea60163eca3f0f7015fbd5c7ee1b0e9ccb4ced6eb02ef4
ENV NEXT_TELEMETRY_DISABLED=1 TZ=UTC HOME=/tmp
RUN apk add --no-cache chromium font-dejavu py3-flask \
    && python3 -I -B -c "import flask, sqlite3" \
    && mkdir -p /opt/bisim /data /work && chown node:node /opt/bisim /data /work
WORKDIR /opt/bisim
COPY --chown=node:node package.json package-lock.json ./
USER node
RUN npm ci --ignore-scripts --no-audit --no-fund && npm cache clean --force
COPY reader.cjs reader.test.cjs ./
RUN node --test reader.test.cjs
COPY observer.cjs reproduction.cjs start.sh ./
WORKDIR /work
ENTRYPOINT []

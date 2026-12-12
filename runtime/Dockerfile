FROM node:24-alpine@sha256:0b019592717d952c939500c73f855a8441f7b6d0b9ad4b4cdcaf086c7de477c4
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

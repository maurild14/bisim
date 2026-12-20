# Offline dependency for the public fast-isnumeric comparison. Use an empty build context.
FROM node:24-slim@sha256:115c0283a4266dd3efe6c0cd3841738842d8fd66fb8b4fd2eebbaee2ff7d27b8
WORKDIR /opt/deps
RUN npm pack is-string-blank@1.0.1 --ignore-scripts --silent && node -e "if (require('crypto').createHash('sha512').update(require('fs').readFileSync('is-string-blank-1.0.1.tgz')).digest('base64') !== '9H+ZBCVs3L9OYqv8nuUAzpcT9OTgMD1yAWrG7ihlnibdkbtB850heAmYWxHuXc4CHy4lKeK69tN+ny1K7gBIrw==') process.exit(1)" && npm install --offline --ignore-scripts --no-audit --no-fund ./is-string-blank-1.0.1.tgz
ENV NODE_PATH=/opt/deps/node_modules

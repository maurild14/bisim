#!/bin/sh
set -eu
# The coordinator unpacks the selected source into the private tmpfs first.
while [ ! -f /tmp/ready ]; do sleep 0.1; done
case "${1:-app}" in
  flask) exec python3 -I -B checkout.py ;;
  pages|app) ;;
  *) exit 1 ;;
esac
ln -s /opt/bisim/node_modules node_modules
cp /opt/bisim/package.json .
printf '%s\n' 'export default { devIndicators: false, poweredByHeader: false };' > next.config.mjs
exec node node_modules/next/dist/bin/next dev --webpack --hostname 127.0.0.1 --port 3000

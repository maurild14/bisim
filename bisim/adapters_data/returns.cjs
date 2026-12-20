"use strict";

// File-based example. Reject mismatched batches before applying any events.
const fs = require("node:fs");

function read(fd) {
  const buffer = Buffer.alloc(1025);
  let size = 0;
  while (size < buffer.length) {
    const n = fs.readSync(fd, buffer, size, buffer.length - size);
    if (!n) return buffer.subarray(0, size);
    size += n;
  }
  throw new Error();
}

function main() {
  const raw = read(0);
  const { id, deadline_ms, case: scenario } = JSON.parse(raw);
  const request = {
    cancel: "terminate",
    capabilities: ["reset", "invoke", "observe"],
    case: scenario,
    deadline_ms,
    id,
    operation: "library.return",
    returns: ["north/17", "north/17"],
    schema: "adapter/v2",
  };
  if (
    !raw.equals(Buffer.from(JSON.stringify(request) + "\n")) ||
    typeof id !== "string" || !/^[0-9a-f]{32}$/.test(id) ||
    !["control", "changed", "missing", "reset-failed"].includes(scenario) ||
    !Number.isSafeInteger(deadline_ms) || deadline_ms <= Date.now()
  ) throw new Error();

  const reply = {
    schema: "reply/v2", id, operation: request.operation,
    capabilities: request.capabilities, reset: null, facts: [],
  };
  if (scenario !== "reset-failed") {
    const fd = fs.openSync("returns.txt", "r");
    let batch;
    try {
      batch = read(fd);
    } finally {
      fs.closeSync(fd);
    }
    if (!batch.equals(Buffer.from(request.returns.join("\n") + "\n"))) throw new Error();
    const loans = new Map([["north/17", true], ["south/17", true]]);
    reply.reset = id;
    let available = 0;
    for (const key of batch.toString().trimEnd().split("\n")) {
      if (loans.get(key)) available++;
      if (scenario !== "changed") loans.set(key, false);
    }
    if (scenario !== "missing") {
      reply.facts.push({ rule: "available", type: "integer", value: available });
    }
  }
  process.stdout.write(JSON.stringify(reply) + "\n");
}

try {
  main();
} catch {
  process.exitCode = 1;
}

import { createReadStream } from "node:fs";
import { createServer, request } from "node:http";

const api = new URL(process.env.API_URL ?? "http://localhost:8080");
const files = { "/": ["index.html", "text/html"], "/app.js": ["app.js", "text/javascript"] };

createServer((req, res) => {
  if (req.url.startsWith("/api/")) {
    const { host, ...headers } = req.headers;
    const call = request(new URL(req.url, api), { method: req.method, headers }, (reply) => {
      res.writeHead(reply.statusCode, reply.headers);
      reply.pipe(res);
    });
    call.on("error", () => res.writeHead(502).end());
    return req.pipe(call);
  }
  const file = files[req.url];
  if (!file) return res.writeHead(404).end();
  res.writeHead(200, { "content-type": file[1] });
  createReadStream(new URL(`public/${file[0]}`, import.meta.url)).pipe(res);
}).listen(Number(process.env.PORT ?? 3000), "0.0.0.0");

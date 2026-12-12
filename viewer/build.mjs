import { build } from "esbuild";
import { mkdir, writeFile } from "node:fs/promises";

const outdir = "../bisim/web";
await mkdir(outdir, { recursive: true });
await build({
  entryPoints: ["src/viewer.tsx", "src/styles.css"],
  outdir,
  bundle: true,
  minify: true,
  define: { "process.env.NODE_ENV": '"production"' },
  loader: { ".woff2": "dataurl" },
  target: "es2022",
  legalComments: "inline",
});
await writeFile(
  outdir + "/index.html",
  `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="dark"><title>Bisim</title>
<link rel="stylesheet" href="styles.css"><script defer src="viewer.js"></script></head>
<body><div id="root"></div></body></html>`,
);

import { build } from "esbuild";
import { mkdir, readFile, readdir, writeFile } from "node:fs/promises";

const hosted = process.argv.includes("--hosted");
const outdir = hosted ? "dist" : "../bisim/web";
await mkdir(outdir, { recursive: true });
const fontNotices = await Promise.all(
  ["geist", "geist-mono"].map((font) =>
    readFile("node_modules/@fontsource-variable/" + font + "/LICENSE", "utf8"),
  ),
);
const { metafile } = await build({
  metafile: true,
  entryPoints: ["src/viewer.tsx", "src/styles.css"],
  outdir,
  bundle: true,
  minify: true,
  define: {
    "process.env.NODE_ENV": '"production"',
    __HOSTED__: JSON.stringify(hosted),
    __FONT_LICENSES__: JSON.stringify(fontNotices.join("\n")),
  },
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

// Ship notices for the libraries that contributed bytes to the offline viewer.
const notices = [
  ...fontNotices,
  await readFile("LICENSE.shadcn", "utf8"),
  await readFile("LICENSE.arc", "utf8"),
];
const packages = new Set();
for (const output of Object.values(metafile.outputs)) {
  for (const [file, info] of Object.entries(output.inputs)) {
    const directory = file.match(
      /^(.*node_modules\/(?:@[^/]+\/)?[^/]+)\//,
    )?.[1];
    if (directory && info.bytesInOutput) packages.add(directory);
  }
}
for (const path of [...packages].sort()) {
  const license = (await readdir(path)).find((name) =>
    /^license(\.(md|txt))?$/i.test(name),
  );
  if (!license) throw new Error("Missing license for " + path);
  const { name, version } = JSON.parse(
    await readFile(path + "/package.json", "utf8"),
  );
  notices.push(
    name +
      " " +
      version +
      "\n" +
      (await readFile(path + "/" + license, "utf8")),
  );
}
await writeFile(outdir + "/notices.txt", notices.join("\n\n"));

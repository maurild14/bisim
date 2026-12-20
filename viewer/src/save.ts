import {
  type Run,
  title,
  money,
  sides,
  repairLabel,
  migrationLabel,
} from "./model";

declare const __FONT_LICENSES__: string;

// Use text nodes exclusively. The exported document has no controls, script,
// connection to the local session, raw page HTML, or network dependencies.
function documentFor(run: Run, command: string | null) {
  const doc = document.implementation.createHTMLDocument(
    "Bisim · Checkout report",
  );
  doc.documentElement.lang = "en";
  const encoding = doc.createElement("meta");
  encoding.setAttribute("charset", "utf-8");
  doc.head.prepend(encoding);
  const policy = doc.createElement("meta");
  policy.httpEquiv = "Content-Security-Policy";
  policy.content =
    "default-src 'none'; style-src 'unsafe-inline'; font-src data:; base-uri 'none'; form-action 'none'";
  doc.head.append(policy);
  const viewport = doc.createElement("meta");
  viewport.name = "viewport";
  viewport.content = "width=device-width,initial-scale=1";
  doc.head.append(viewport);
  const style = doc.createElement("style");
  const sheet = [...document.styleSheets].find((s) =>
    s.href?.endsWith("/styles.css"),
  );
  const fonts = sheet
    ? [...sheet.cssRules]
        .filter((r) => r.type === CSSRule.FONT_FACE_RULE)
        .map((r) => r.cssText)
        .join("")
    : "";
  style.textContent =
    fonts +
    "body{background:black;color:white;font:16px/1.6 Geist,sans-serif;max-width:720px;margin:8vh auto;padding:0 20px;overflow-wrap:anywhere}h1,h2{letter-spacing:-.04em}code{font:13px/1.7 GeistMono,monospace;color:#ccc}section{border-top:1px solid #333;margin-top:32px}strong{font-size:24px}summary{cursor:pointer}";
  doc.head.append(style);
  function line(tag: string, value: string, parent: HTMLElement = doc.body) {
    const el = doc.createElement(tag);
    el.textContent = value;
    parent.append(el);
    return el;
  }
  if (run.repair) line("strong", repairLabel);
  if (run.plan.mode === "migration") line("strong", migrationLabel);
  line("h1", "Bisim · " + title(run.result?.verdict ?? run.state));
  line("p", run.id + " · " + title(run.stage));
  if (run.repair && run.parent_id) line("p", "Original run · " + run.parent_id);
  line(
    "code",
    run.plan.engine + " · " + run.plan.contract + " · No exceptions",
  );
  for (const s of sides) {
    const source = run.plan[s];
    if (source)
      line(
        "p",
        title(s) +
          " · " +
          source.revision +
          " · " +
          title(source.router) +
          " · " +
          (source.reader ?? "No reader"),
      );
  }
  const coverage = run.result?.coverage;
  line(
    "p",
    "Omitted: " +
      (coverage?.omitted.join(", ") || "none") +
      " · Unfinished: " +
      (coverage?.unfinished.join(", ") || "none"),
  );
  for (const item of run.result?.cases ?? []) {
    const section = line("section", "");
    section.id = item.flow;
    line(
      "h2",
      title(item.flow) + " · " + title(item.verdict ?? "pending_review"),
      section,
    );
    const diff = item.first_difference;
    if (diff)
      line(
        "strong",
        diff.step +
          " · " +
          title(diff.field) +
          " · " +
          [diff.expected, diff.actual]
            .map((n) =>
              typeof n === "number" &&
              ["review", "amount", "confirmation"].includes(diff.field)
                ? money(n)
                : n === false
                  ? "Mismatch"
                  : String(n),
            )
            .join(" → "),
        section,
      );
    line(
      "p",
      item.coverage.complete
        ? "Complete"
        : "Incomplete · " + title(item.reason),
      section,
    );
    for (const s of ["reference", "repeat", "candidate"] as const) {
      const e = item.evidence[s];
      line(
        "p",
        title(s) +
          " · Confirmed " +
          money(e?.confirmation) +
          " · " +
          (e?.orders
            ? e.orders.length +
              " order(s) " +
              e.orders.map((o) => money(o.amount)).join(", ")
            : "Total unverified"),
        section,
      );
    }
  }
  if (command) {
    line("h2", "Reproduce");
    line("code", command);
  }
  const details = line("details", "");
  line("summary", "Sanitized record", details);
  line("code", JSON.stringify(run), details);
  const licenses = line("details", "");
  line("summary", "Font licenses", licenses);
  line("pre", __FONT_LICENSES__, licenses).style.whiteSpace = "pre-wrap";
  return "<!doctype html>" + doc.documentElement.outerHTML;
}
export function save(
  run: Run,
  format: "json" | "html",
  command: string | null,
) {
  const content =
    format === "json"
      ? JSON.stringify({ schema_version: 1, ...run }, null, 2)
      : documentFor(run, command);
  const url = URL.createObjectURL(
    new Blob([content], {
      type: format === "json" ? "application/json" : "text/html;charset=utf-8",
    }),
  );
  const a = document.createElement("a");
  a.download = "bisim-" + run.id + "." + format;
  a.href = url;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 15000);
}

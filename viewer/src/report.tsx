import { useState, type ReactNode } from "react";
import { ChevronRight, Download, RotateCcw } from "lucide-react";
import { api, go, useAction, type Summary } from "./api";
import {
  labels,
  steps,
  title,
  sides,
  money,
  repairLabel,
  shortRevision,
  type Case,
  type Run,
  type Evidence,
  type Side,
} from "./model";
import { Button, More, Selector } from "./ui";
import { Alert, Modal, Busy } from "./parts";
import { Compare } from "./compare";
import { Repair } from "./repair";
import { save } from "./save";

const tabs = ["Order", "Trace", "Rule"] as const;
type Row = [string, (e: Evidence | null, s: Side) => ReactNode];
const orderFields: Row[] = [
  ["Reviewed", (e) => money(e?.review)],
  ["Confirmed", (e) => money(e?.confirmation)],
  ["Orders", (e) => e?.orders?.length ?? "Unverified"],
  [
    "Stored",
    (e) => (e?.orders?.length === 1 ? money(e.orders[0].amount) : "Unverified"),
  ],
  [
    "Item",
    (e) => {
      const first = e?.orders?.length === 1 && e.orders[0];
      return first
        ? first.sku && first.quantity
          ? first.quantity + " × " + first.sku
          : "Unverified"
        : "—";
    },
  ],
];
function EvidenceTable({ item, rows }: { item: Case; rows: Row[] }) {
  return (
    <table data-slot="table">
      <thead>
        <tr>
          <th scope="col">Observation</th>
          <th scope="col">Reference</th>
          <th scope="col">Candidate</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(([label, format]) => (
          <tr key={label}>
            <th scope="row">{label}</th>
            {sides.map((s) => (
              <td key={s}>
                <span
                  className={
                    s === "candidate" &&
                    (
                      {
                        amount: "Stored",
                        count: "Orders",
                        review: "Reviewed",
                        confirmation: "Confirmed",
                      } as Record<string, string>
                    )[item.first_difference?.field ?? ""] === label
                      ? "marked"
                      : ""
                  }
                >
                  {format(item.evidence[s], s)}
                </span>
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
function EvidenceView({
  run,
  item,
  step,
  close,
}: {
  run: Run;
  item: Case;
  step: number;
  close: () => void;
}) {
  const [tab, set] = useState<(typeof tabs)[number]>(
    step < 4 ? "Trace" : "Order",
  );
  const diff = item.first_difference;
  const trace: Row[] = steps.map((id, i) => [
    i + 1 + " · " + labels[i],
    (e) => {
      const t = e?.trace?.find((f) => f.step === id);
      if (!t) return "Unavailable";
      return (
        <span className={step === i ? "marked" : ""}>
          {t.elapsed_ms.toLocaleString("en-US")} ms
        </span>
      );
    },
  ]);
  trace.push(
    [
      "Request",
      (e) => {
        const req = e?.trace?.[step]?.network;
        return req ? (
          <>
            <code>
              {req.method} · {req.status}
            </code>
            <br />
            Create order
          </>
        ) : (
          "—"
        );
      },
    ],
    ["Displayed", (e) => money(e?.trace?.[step]?.total)],
  );
  return (
    <Modal
      title={labels[step]}
      description={
        title(item.flow) + " · " + title(item.verdict ?? "pending_review")
      }
      close={close}
      style="wide"
    >
      <Selector
        label="Evidence"
        value={tab}
        options={tabs}
        change={set}
        panel={(v) => {
          if (v === "Order")
            return (
              <>
                <EvidenceTable item={item} rows={orderFields} />
                <p className="notice">
                  {item.screenshots_match === null
                    ? "Screen comparison unavailable"
                    : item.screenshots_match
                      ? "Confirmation screens match"
                      : "Confirmation screens differ"}
                </p>
              </>
            );
          if (v === "Trace") return <EvidenceTable item={item} rows={trace} />;
          return (
            <div className="changes">
              <div>
                <code>{run.plan.contract}</code>
                <p>
                  One {item.flow} order · SKU-01 × 1 ·{" "}
                  {money(item.flow === "wholesale" ? 9000 : 10000)} USD
                </p>
              </div>
              <div>
                First difference
                <p>
                  {diff ? diff.step + " · " + diff.field : title(item.reason)}
                </p>
              </div>
              {sides.map((s) => (
                <div key={s}>
                  {title(s)} ·{" "}
                  {run.plan[s]?.reader ? "SQLite" : "Reader unavailable"}
                  <p>
                    <code>{run.plan[s]?.revision}</code>
                  </p>
                </div>
              ))}
              <div>
                Repeated reference
                <p>
                  {money(item.evidence.repeat?.confirmation)} ·{" "}
                  {item.evidence.repeat?.orders?.length ?? "Unverified"} orders
                </p>
              </div>
            </div>
          );
        }}
      />
    </Modal>
  );
}
function RunReport({
  run,
  show,
  download,
  repeat,
  busy,
}: {
  run: Run;
  show: (flow: string) => void;
  download: (format: "html" | "json") => void;
  repeat: () => void;
  busy: boolean;
}) {
  const { result, plan } = run;
  const cases = result?.cases ?? [];
  const pending = result?.coverage?.unfinished ?? [];
  const summary =
    run.stage === "interrupted"
      ? "Interrupted"
      : run.state !== "finished"
        ? title(run.state)
        : title(result?.verdict ?? "pending_review");
  return (
    <main className="form report">
      <h1>Run report</h1>
      {run.repair && <p>{repairLabel}</p>}
      <p>
        {summary} · <code>{run.id.slice(0, 8)}</code>
      </p>
      <div className="rows">
        {cases.map((c) => (
          <button key={c.flow} className="spread" onClick={() => show(c.flow)}>
            <span>{title(c.flow)}</span>
            <span>
              {c.first_difference?.step && c.first_difference.step + " · "}
              {title(c.verdict ?? "pending_review")}
              <ChevronRight />
            </span>
          </button>
        ))}
        {pending.map((f) => (
          <div className="spread" key={f}>
            {title(f)}
            <span>Unfinished</span>
          </div>
        ))}
        {result?.coverage?.omitted.map((f) => (
          <div className="spread dim" key={f}>
            {title(f)}
            <span>Omitted</span>
          </div>
        ))}
        {!cases.length && !pending.length && (
          <div className="spread">
            No completed cases<span>{title(result?.reason ?? run.stage)}</span>
          </div>
        )}
      </div>
      <div className="changes">
        {sides.map(
          (s) =>
            plan[s] && (
              <div key={s} className="spread">
                <span>{title(s)}</span>
                <code>
                  {shortRevision(plan[s], 10)} · {title(plan[s]!.router)} ·{" "}
                  {plan[s]?.reader ? "SQLite" : "No reader"}
                </code>
              </div>
            ),
        )}
        <details>
          <summary>
            {command(run) ? "Reproduce" : "Verification details"}
          </summary>
          {command(run) && <code>{command(run)}</code>}
          <p>
            Engine {plan.engine} · {plan.contract} · No exceptions
          </p>
          {run.parent_id && (
            <Button
              variant="muted"
              onClick={() => go("report/" + run.parent_id)}
            >
              Parent {run.parent_id.slice(0, 8)}
            </Button>
          )}
        </details>
      </div>
      <div className="actions">
        {plan.mode === "migration" && (
          <Button variant="outline" onClick={() => go("migration/" + run.id)}>
            Migration review
          </Button>
        )}
        {run.id !== "example" && !run.repair && plan.mode === "compare" && (
          <Button
            variant={cases.length ? "outline" : "default"}
            disabled={busy}
            onClick={repeat}
          >
            <RotateCcw />
            Run again
          </Button>
        )}
        {result && (
          <>
            <Button disabled={busy} onClick={() => download("html")}>
              <Busy active={busy} />
              <Download />
              Export report
            </Button>
            <More items={[["Export JSON", () => download("json")]]} />
          </>
        )}
      </div>
    </main>
  );
}
export function command({ plan, repair }: Run) {
  if (repair || plan.mode === "migration") return null;
  const args = ["bisim", plan.mode, "--reference", plan.reference.revision];
  if (plan.candidate) {
    args.push(
      "--target",
      plan.candidate.router === "flask" ? "flask" : "same-folder",
    );
    args.push(
      ...(plan.candidate.revision.startsWith("worktree:")
        ? ["--worktree"]
        : ["--candidate", plan.candidate.revision]),
    );
  }
  for (const f of plan.flows) args.push("--flow", f);
  for (const s of sides)
    if (plan[s] && !plan[s].reader) args.push("--without-reader", s);
  return args.join(" ");
}
export function Result({
  run,
  flow,
  report,
}: {
  run: Run;
  flow?: string;
  report: boolean;
}) {
  const [step, inspect] = useState<number>();
  const [repair, showRepair] = useState(false);
  const { error, busy, perform } = useAction();
  const [request] = useState(() => crypto.randomUUID());
  const demo = run.id === "example";
  const cases = run.result?.cases ?? [];
  const item = flow
    ? cases.find((c) => c.flow === flow)
    : (cases.find((c) => c.first_difference) ?? cases[0]);
  const repeat = () =>
    perform(async () => {
      const next = await api<Summary>("repeat", { id: run.id, request });
      go("run/" + next.id);
    });
  const download = (format: "html" | "json") =>
    perform(async () => {
      const verified = demo
        ? run
        : (await api<{ run: Run }>("export", { id: run.id })).run;
      save(verified, format, command(verified));
    });
  const menu: [string, () => void][] = [
    ["Run report", () => go("report/" + run.id)],
    ["Export report", () => download("html")],
    ["Export JSON", () => download("json")],
  ];
  const original = !demo && !run.repair && run.plan.mode === "compare";
  if (original) menu.push(["Run again", repeat]);
  if (demo) menu.push(["Back to Bisim", () => go("home")]);
  if (flow && !item)
    return (
      <main className="form">
        <h1>Case unavailable</h1>
        <div className="actions">
          <Button onClick={() => go("report/" + run.id)}>Run report</Button>
        </div>
      </main>
    );
  const incomplete =
    run.state !== "finished" || !!run.result?.coverage?.unfinished.length;
  if (
    original &&
    run.plan.candidate?.router === "app" &&
    !incomplete &&
    item?.verdict === "regression" &&
    item.first_difference
  )
    menu.push(["Supervised repair", () => showRepair(true)]);
  return (
    <div className="result">
      {report ||
      !item ||
      (!flow && (incomplete || run.plan.mode === "capture")) ? (
        <RunReport
          run={run}
          show={(f) => go(demo ? "example" : "run/" + run.id + "/" + f)}
          download={download}
          repeat={repeat}
          busy={busy}
        />
      ) : (
        <>
          {incomplete && (
            <p className="notice">Incomplete run · {title(run.stage)}</p>
          )}
          <Compare
            key={item.flow}
            item={item}
            run={run}
            evidence={inspect}
            items={menu}
          />
          {repair && (
            <Repair
              key={"repair-" + item.flow}
              run={run}
              item={item}
              close={() => showRepair(false)}
            />
          )}
          {step != null && (
            <EvidenceView
              item={item}
              step={step}
              run={run}
              close={() => inspect(undefined)}
            />
          )}
        </>
      )}
      <Alert text={error} />
    </div>
  );
}

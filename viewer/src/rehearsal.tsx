import { useEffect, useState } from "react";
import { ArrowLeft, ArrowRight, Boxes, LockKeyhole } from "lucide-react";
import { api, go, useAction } from "./api";
import { Alert, Busy } from "./parts";
import { Button } from "./ui";
import { Mark } from "./identity";
import { DiscoveryDetails, type FlowRecord } from "./discovery";
import { DataResult, type DataRecord } from "./data";

type Component = {
  id: string;
  ecosystem: string;
  status: string;
  other_dependencies: number;
  evidence: string[];
  versions: string[];
  runtime_versions?: string[];
  dependencies: string[];
  stores: string[];
  workers: string[];
  tests: string[];
  entrypoints: string[];
};
type Side = {
  kind: string;
  fingerprint: string;
  components: Component[];
  edges: { from: string; to: string; evidence: string }[];
  lifecycle: Record<string, string>;
  questions: string[];
  warnings: string[];
};
type Inventory = { schema: "project/v2"; source: Side; target: Side | null };
type Plan = {
  schema: "plan/v2";
  channel: string;
  case: string;
  write: boolean;
  pins: Record<string, { adapter: string; digest: string }>;
  operation: { id: string; required: { rule: string; expected: number }[] };
};
type Run = {
  schema: "run/v2";
  plan: Plan;
  evidence: { side: string; facts: { rule: string; value: number }[] }[];
  decision: {
    verdict: "pass" | "regression" | "inconclusive";
    first_difference: {
      rule: string;
      expected: number;
      observed: number;
    } | null;
  };
};
type RecordData = (Inventory | Plan | Run) & { id: string };

const label = (word: string) => word.replaceAll("_", " ");
function Components({ name, side }: { name: string; side: Side }) {
  return (
    <section className="lab-side">
      <h2>
        {name}{" "}
        <small>
          {side.kind} · {side.components.length} detected or unresolved
        </small>
      </h2>
      {!side.components.length && <p>No supported markers found.</p>}
      {side.components.map((c) => (
        <details key={c.id}>
          <summary>
            <code>{c.id}</code> {c.ecosystem} <small>{c.status}</small>
          </summary>
          <dl>
            {Object.entries({
              Evidence: c.evidence,
              Version: c.versions,
              Runtime: c.runtime_versions,
              Dependencies: c.dependencies,
              Stores: c.stores,
              Workers: c.workers,
              Tests: c.tests,
              Entry: c.entrypoints,
            }).map(([key, values]) =>
              values?.length ? (
                <div key={key}>
                  <dt>{key}</dt>
                  <dd>{values.join(" · ")}</dd>
                </div>
              ) : null,
            )}
          </dl>
          {c.other_dependencies > 0 && (
            <p>{c.other_dependencies} unclassified dependencies</p>
          )}
        </details>
      ))}
      {side.edges.map((edge, i) => (
        <p key={i}>
          {edge.from} → {edge.to} · {edge.evidence}
        </p>
      ))}
      {side.warnings.map((w) => (
        <p key={w}>{label(w)}</p>
      ))}
      <p>Confirm {side.questions.map(label).join(", ")}.</p>
      <details>
        <summary>Proposed lifecycle</summary>
        <dl>
          {Object.entries(side.lifecycle).map(([key, value]) => (
            <div key={key}>
              <dt>{key}</dt>
              <dd>{label(value)}</dd>
            </div>
          ))}
        </dl>
        <code>{side.fingerprint}</code>
      </details>
    </section>
  );
}

function Result({ data }: { data: Plan | Run }) {
  const run = data.schema === "run/v2" ? data : null;
  const plan = data.schema === "run/v2" ? data.plan : data;
  const diff = run?.decision.first_difference;
  const gap = run?.decision.verdict === "inconclusive";
  const command = plan.channel === "command";
  return (
    <>
      <p className="lab-meta">
        {plan.operation.id} · {command ? "Python → Node.js" : plan.channel} ·
        Synthetic example
      </p>
      <h1>
        {!run
          ? "Review the plan"
          : diff
            ? "One extra copy released"
            : gap
              ? "Evidence incomplete"
              : "Results match"}
      </h1>
      <p>
        {diff
          ? "Returning the same loan twice released two copies instead of one."
          : gap
            ? command
              ? "The target returned no observation. Repeat with a working reader."
              : "Both responses match. An independent reader must verify the stored count before this operation can pass."
            : command
              ? "Returning the same loan twice should release exactly one copy."
              : plan.write
                ? "One test return per isolated tenant."
                : "Check available copies at the north branch."}
      </p>
      <table aria-label="Required observations">
        <thead>
          <tr>
            <th>Check</th>
            <th>Expected</th>
            {run && (
              <>
                <th>Source</th>
                <th>Repeat</th>
                <th>Target</th>
              </>
            )}
          </tr>
        </thead>
        <tbody>
          {plan.operation.required.map((rule) => (
            <tr key={rule.rule}>
              <th>{rule.rule}</th>
              <td>{rule.expected}</td>
              {run?.evidence.map((e) => {
                const v = e.facts.find((f) => f.rule === rule.rule)?.value;
                return (
                  <td
                    key={e.side}
                    className={v !== rule.expected ? "lab-mark" : ""}
                  >
                    {v ?? "Missing"}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <details>
        <summary>Release fingerprints</summary>
        {Object.entries(plan.pins).map(([key, pin]) => (
          <p key={key}>
            {key} · {pin.adapter}
            <br />
            <code>{pin.digest}</code>
          </p>
        ))}
      </details>
    </>
  );
}

export function Rehearsal({ readOnly = false }: { readOnly?: boolean }) {
  const [data, set] = useState<RecordData | FlowRecord | DataRecord>();
  const [selection, choose] = useState("http");
  const [failure, fail] = useState("");
  const { perform, error, busy } = useAction();
  useEffect(() => {
    let current = true;
    api<RecordData | FlowRecord | DataRecord>(
      readOnly ? "record" : "rehearsal",
    ).then(
      (d) => {
        if (current) set(d);
      },
      (e) => {
        if (current) fail(e.message);
      },
    );
    return () => {
      current = false;
    };
  }, [readOnly]);
  return (
    <>
      {readOnly && (
        <header>
          <span className="brand">
            <Mark /> Bisim
          </span>
        </header>
      )}
      <main className="lab">
        {!readOnly && (
          <Button variant="ghost" onClick={() => go("project")}>
            <ArrowLeft /> Compare revisions
          </Button>
        )}
        {data?.schema === "data/v1" ? (
          <DataResult record={data} />
        ) : data && "next_action" in data && data.schema.startsWith("flow-") ? (
          <DiscoveryDetails record={data as FlowRecord} />
        ) : data?.schema === "project/v2" ? (
          <>
            <p className="lab-meta">
              <LockKeyhole /> Passive inspection
            </p>
            <h1>Project inventory</h1>
            <p>
              Project code stays disabled. Review the detected components and
              unresolved dependencies.
            </p>
            <div className="lab-grid">
              <Components name="Source" side={data.source} />
              {data.target && <Components name="Target" side={data.target} />}
            </div>
          </>
        ) : data?.schema === "run/v2" || data?.schema === "plan/v2" ? (
          <Result data={data} />
        ) : (
          !failure && <p role="status">Opening record</p>
        )}
        {data && data.schema !== "data/v1" && (
          <details>
            <summary>Record ID</summary>
            <code>{data.id}</code>
          </details>
        )}
        <Alert text={failure || error} />
        {!readOnly && (
          <>
            <div className="lab-controls">
              <label>
                Independent library example
                <select
                  value={selection}
                  disabled={busy}
                  onChange={(e) => choose(e.target.value)}
                >
                  <option value="http">HTTP · Persistence gap</option>
                  <option value="control">CLI · Equivalent return</option>
                  <option value="changed">CLI · Duplicate release</option>
                  <option value="missing">CLI · Missing result</option>
                </select>
              </label>
              <Button
                disabled={busy}
                onClick={() =>
                  perform(async () =>
                    set(
                      await api<RecordData>("rehearsal", { case: selection }),
                    ),
                  )
                }
              >
                <Busy active={busy} /> Run example <ArrowRight />
              </Button>
            </div>
            {selection !== "http" && (
              <p>
                Install the Python and Node examples using{" "}
                <code>bisim project adapter install NAME --confirm</code> first.
              </p>
            )}
            {data?.schema === "run/v2" && (
              <Button
                variant="ghost"
                disabled={busy}
                onClick={() =>
                  perform(async () => set(await api<RecordData>("rehearsal")))
                }
              >
                <Boxes /> Inspect current project
              </Button>
            )}
          </>
        )}
      </main>
    </>
  );
}

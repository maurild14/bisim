import { useEffect, useRef, useState } from "react";
import { ArrowLeft, ArrowRight, Download, ShieldCheck } from "lucide-react";
import { api, go } from "./api";
import { Alert, Busy, PrivateCommand } from "./parts";
import { Button } from "./ui";

const headings = {
  open: "Submit a transfer",
  submitted: "Review the transfer",
  verifying: "Rehearsing the transfer",
  failed: "Hold · Change required",
  blocked: "Hold · Rehearsal blocked",
  review: "Review the rehearsal",
  accepted: "Rehearsal accepted",
  revoked: "Access revoked",
  expired: "Task expired",
};
const options = {
  target: { sqlite: "SQLite", postgres: "PostgreSQL 17" },
  mode: { combined: "Data and application", data: "Data only" },
  interrupt: {
    none: "No interruption",
    before: "Before commit",
    after: "After commit",
  },
  recovery: {
    reverse: "Reverse replay",
    forward: "Forward recovery",
    unavailable: "No recovery available",
    gap: "Missing log records",
  },
};
const labels = {
  target: "Destination",
  mode: "Scope",
  interrupt: "Interrupt the import",
  recovery: "After new writes",
};
type Settings = {
  [K in keyof typeof options]: keyof (typeof options)[K];
} & { pause_ms: number; recovery_ms: number };
const defaults: Settings = {
  target: "sqlite",
  mode: "combined",
  interrupt: "after",
  recovery: "reverse",
  pause_ms: 60000,
  recovery_ms: 60000,
};
type Plan = Settings & {
  max_attempts: number;
  seconds: number;
  inventory: { object: string; disposition: string }[];
  loss: number;
  operator: string;
};
type Scope = { plan: Plan; context: object };
type Result = {
  verdict: string;
  recommendation: "go" | "hold";
  reason: string;
  differences: {
    rule: string;
    key: string;
    expected: string;
    observed: string;
    stage: string;
  }[];
  gaps: string[];
  reconciled: number;
  total: number;
  checks: { case: string; passed: boolean }[];
  recovery: {
    branch: string;
    method: string;
    passed: boolean;
    elapsed_ms: number;
    required?: number;
    available?: number;
  }[];
  chunks: number;
  resumed: boolean;
  pause_ms: number;
};
type Attempt = {
  receipt: string;
  digest: string;
  bundle: object;
  result: Result | null;
};
type Task = Scope & {
  id: string;
  state: keyof typeof headings;
  reason: string;
  attempts: Attempt[];
  command: string;
  remaining_seconds: number;
};
type Preview = Scope & { preview: string };
const label = (value: string) => value.replaceAll("_", " ");
const request = <T,>(action: string, fields: object = {}) =>
  api<T>("transfer", { action, ...fields });

function RecordView({ name, data }: { name: string; data: object }) {
  return (
    <pre tabIndex={0} aria-label={name}>
      {JSON.stringify(data, null, 2)}
    </pre>
  );
}

function ScopeDetails({ plan, context }: Scope) {
  return (
    <div className="data-checks">
      <details>
        <summary>Scope and object inventory</summary>
        <table aria-label="Object inventory">
          <tbody>
            {plan.inventory.map(({ object, disposition }) => (
              <tr key={object}>
                <th scope="row">{label(object)}</th>
                <td>{label(disposition)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <RecordView name="Transfer plan" data={plan} />
      </details>
      <details>
        <summary>Author context</summary>
        <RecordView name="Author preview" data={context} />
      </details>
    </div>
  );
}

function Evidence({ result, plan }: { result: Result; plan: Plan }) {
  const first = result.differences[0];
  const after = result.recovery.find((row) => row.branch === "after");
  return (
    <>
      {first && (
        <section className="lab-side" aria-label="First difference">
          <h2>
            {first.rule === "borrower_unchanged"
              ? "Borrower changed"
              : label(first.rule)}{" "}
            · {first.key}
          </h2>
          <p>First difference at {label(first.stage)}</p>
          <div className="lab-grid">
            <div>
              Expected<pre>{first.expected}</pre>
            </div>
            <div>
              Observed<pre className="lab-mark">{first.observed}</pre>
            </div>
          </div>
        </section>
      )}
      {result.gaps.length > 0 && (
        <section className="lab-side">
          <h2>What blocks approval</h2>
          {result.gaps.map((gap) => (
            <p key={gap}>
              {gap === "log_gap"
                ? "The recovery log is incomplete."
                : gap === "post_load_checks_withheld"
                  ? "Fix the transfer before testing new writes."
                  : label(gap)}
            </p>
          ))}
        </section>
      )}
      <section className="lab-side">
        <h2>
          {result.reconciled} of {result.total} loans reconciled
        </h2>
        <p>
          {result.chunks} chunks · {result.resumed && "Resumed · "}Write pause{" "}
          {result.pause_ms} of {plan.pause_ms} ms
        </p>
        {result.checks.length > 0 && (
          <p>
            Compared two source runs, an independent target fixture and a copy
            of the migrated data.
          </p>
        )}
        {result.checks.length > 0 && (
          <table aria-label="Required checks">
            <tbody>
              {result.checks.map((check) => (
                <tr key={check.case}>
                  <th scope="row">{label(check.case)}</th>
                  <td>{check.passed ? "Pass" : "Hold"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {plan.mode === "data" && (
          <p>Application behavior remains unverified.</p>
        )}
        <h2>
          Recovery <small>Limit {plan.recovery_ms} ms</small>
        </h2>
        {result.recovery.length === 0 ? (
          <p>Recovery unverified.</p>
        ) : (
          <table aria-label="Recovery results">
            <tbody>
              {result.recovery.map((row) => (
                <tr key={row.branch}>
                  <th scope="row">
                    {label(row.branch)} writes · {label(row.method)}
                  </th>
                  <td>{row.elapsed_ms} ms</td>
                  <td>
                    {row.passed && row.elapsed_ms <= plan.recovery_ms
                      ? "Pass"
                      : "Hold"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {after?.required !== undefined && (
          <p>
            Recovery log covers {after.available} of {after.required} required
            writes.
          </p>
        )}
        <details>
          <summary>Full evidence</summary>
          <RecordView name="Rehearsal result" data={result} />
        </details>
      </section>
    </>
  );
}

function Handoff({
  task,
  disabled,
  submit,
}: {
  task: Task;
  disabled: boolean;
  submit: (kind: string) => void;
}) {
  const [kind, choose] = useState(task.attempts.length ? "correct" : "swap");
  return (
    <>
      <fieldset className="data-controls" disabled={disabled}>
        <label>
          Local example
          <select value={kind} onChange={(e) => choose(e.target.value)}>
            <option value="swap">Swap the branches</option>
            <option value="correct">Preserve each branch</option>
            {task.plan.mode === "combined" && (
              <>
                <option value="branch">Single-branch return</option>
                <option value="repeat">Duplicate return</option>
                <option value="dependency">Broken availability</option>
              </>
            )}
          </select>
        </label>
        <Button onClick={() => submit(kind)}>
          Submit example <ArrowRight />
        </Button>
      </fieldset>
      <details>
        <summary>Private CLI or MCP handoff</summary>
        <p>
          Use this command to read the task. Replace <code>read</code> with{" "}
          <code>submit</code> and pipe in one JSON bundle. For MCP use{" "}
          <code>bisim transfer mcp TOKEN</code> with the same token. Share it
          only with a trusted author.
        </p>
        <PrivateCommand command={task.command} busy={disabled} />
      </details>
    </>
  );
}

function saveKit(data: object) {
  const link = document.createElement("a");
  link.download = "bisim-transfer.json";
  link.href = URL.createObjectURL(
    new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }),
  );
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

export function Transfer() {
  const [settings, configure] = useState(defaults);
  const [draft, preview] = useState<Preview>();
  const [task, update] = useState<Task | null>();
  const [pending, wait] = useState("");
  const [error, fail] = useState("");
  const [stale, warn] = useState("");
  const version = useRef(0);
  const heading = useRef<HTMLHeadingElement>(null);
  const plan = draft?.plan ?? task?.plan;
  const id = task?.id;
  const latest = task?.attempts.at(-1);
  const state = task?.state;
  const step = pending === "run" ? "verifying" : state;
  const closed = state && ["accepted", "revoked", "expired"].includes(state);
  const busy = !!pending;
  const disabled = busy || !!stale;
  const ready =
    latest?.result?.verdict === "pass" && latest.result.recommendation === "go";

  useEffect(() => {
    heading.current?.focus();
  }, [step, draft, task === null]);

  // Observe author submissions without replacing a reviewed task with another tab's grant.
  useEffect(() => {
    if (task === null || closed || busy) return;
    let current = true,
      timer: number;
    const previous = version.current;
    async function refresh() {
      try {
        const next = await request<Task | null>("status", { id });
        if (!current || previous !== version.current) return;
        update(next);
        warn("");
      } catch {
        if (!current || previous !== version.current) return;
        warn("Status unavailable. Retrying the connection.");
      }
      timer = window.setTimeout(refresh, 2000);
    }
    refresh();
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [id, busy, closed, task === null]);

  async function act(action: string, fields: object = {}) {
    const current = ++version.current;
    wait(action);
    fail("");
    try {
      if (action === "preview") {
        preview(await request<Preview>(action, settings));
      } else if (action === "export") {
        const kit = await request<{ digest: string }>(action, {
          id,
          receipt: latest?.receipt,
        });
        if (kit.digest !== latest?.digest)
          throw new Error("The approved transfer changed.");
        saveKit(kit);
      } else {
        const next = await request<Task>(action, { id, ...fields });
        // Revocation supersedes any in-flight rehearsal.
        if (version.current !== current) return;
        update(next);
        preview(undefined);
        warn("");
      }
    } catch (e) {
      if (version.current === current) fail((e as Error).message);
    } finally {
      if (version.current === current) wait("");
    }
  }

  return (
    <main className="lab data-lab application transfer">
      <Button variant="ghost" onClick={() => go("project")}>
        <ArrowLeft /> Compare revisions
      </Button>
      <div className="lab-meta">
        <ShieldCheck /> Library · Offline · Synthetic data only
      </div>
      <h1 tabIndex={-1} ref={heading}>
        {step
          ? headings[step]
          : task === undefined
            ? "Opening transfer"
            : draft
              ? "Review the plan"
              : "Rehearse a transfer"}
      </h1>
      {task === null && !draft && (
        <>
          <p>
            Two branches share the same copy numbers. Move the loans from SQLite
            and check who borrowed each copy, even after an interrupted import.
          </p>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              act("preview");
            }}
          >
            <fieldset className="data-rules" disabled={busy}>
              {(Object.keys(options) as (keyof typeof options)[]).map(
                (field) => (
                  <label key={field}>
                    {labels[field]}
                    <select
                      value={settings[field]}
                      onChange={(e) =>
                        configure({ ...settings, [field]: e.target.value })
                      }
                    >
                      {Object.entries(options[field]).map(([key, text]) => (
                        <option key={key} value={key}>
                          {text}
                        </option>
                      ))}
                    </select>
                  </label>
                ),
              )}
              {(["pause_ms", "recovery_ms"] as const).map((field) => (
                <label key={field}>
                  {field === "pause_ms"
                    ? "Max write pause (ms)"
                    : "Max recovery time (ms)"}
                  <input
                    type="number"
                    required
                    min={1}
                    max={300000}
                    defaultValue={settings[field]}
                    onChange={(e) =>
                      configure({
                        ...settings,
                        [field]: e.target.valueAsNumber,
                      })
                    }
                  />
                </label>
              ))}
            </fieldset>
            <div className="actions">
              <Button disabled={busy}>
                Preview plan <ArrowRight />
              </Button>
            </div>
          </form>
        </>
      )}
      {plan && (
        <p>
          SQLite → {options.target[plan.target]} · {options.mode[plan.mode]} ·{" "}
          {options.interrupt[plan.interrupt]} ·{" "}
          {options.recovery[plan.recovery]}
          {task && !closed && " · " + task.remaining_seconds + " seconds left"}
        </p>
      )}
      {(plan ?? settings).target === "postgres" && (
        <p>
          Running and rechecking the proposal starts disposable PostgreSQL 17
          containers in local Docker. Use a trusted engine.
        </p>
      )}
      {draft && (
        <>
          <section className="lab-side">
            <h2>Recovery limits</h2>
            <dl>
              <div>
                <dt>Write pause</dt>
                <dd>{draft.plan.pause_ms} ms</dd>
              </div>
              <div>
                <dt>Recovery</dt>
                <dd>{draft.plan.recovery_ms} ms</dd>
              </div>
              <div>
                <dt>Allowed loss</dt>
                <dd>{draft.plan.loss} required operations</dd>
              </div>
              <div>
                <dt>Operator</dt>
                <dd>{label(draft.plan.operator)}</dd>
              </div>
            </dl>
            <ScopeDetails {...draft} />
          </section>
          <p>
            Allow the author to read this context and submit one transfer
            bundle. Each run and retry needs separate approval. Limit of{" "}
            {draft.plan.max_attempts} attempts in {draft.plan.seconds} seconds.
          </p>
          <div className="actions">
            <Button
              variant="ghost"
              disabled={busy}
              onClick={() => {
                preview(undefined);
                fail("");
              }}
            >
              Back
            </Button>
            <Button
              disabled={busy}
              onClick={() => act("approve", { preview: draft.preview })}
            >
              Approve task
            </Button>
          </div>
        </>
      )}
      {task && (
        <>
          {step === "open" && (
            <Handoff
              task={task}
              disabled={disabled}
              submit={(kind) => act("sample", { kind })}
            />
          )}
          {step === "verifying" && (
            <p role="status">
              Checking the transfer and recovery on disposable copies.
            </p>
          )}
          {step === "blocked" && task.reason === "recheck_failed" && (
            <p role="status">
              The transfer failed its final check. The evidence below is from
              the earlier run.
            </p>
          )}
          {step === "blocked" && task.reason === "repeated_proposal" && (
            <p role="status">
              The author submitted a previously tested transfer.
            </p>
          )}
          {step === "submitted" && task.reason === "interrupted" && (
            <p role="status">
              The last run stopped. Review the bundle before starting again on a
              fresh copy.
            </p>
          )}
          {latest &&
            step &&
            !["open", "verifying", "expired", "revoked"].includes(step) && (
              <>
                {latest.result && (
                  <Evidence result={latest.result} plan={task.plan} />
                )}
                <details open={step === "submitted"}>
                  <summary>
                    Proposed bundle · {latest.digest.slice(0, 12)}
                  </summary>
                  <code>{latest.digest}</code>
                  <RecordView name="Submitted bundle" data={latest.bundle} />
                </details>
              </>
            )}
          <div>
            <ScopeDetails {...task} />
            {task.attempts.length > 0 && (
              <details>
                <summary>Attempt history ({task.attempts.length})</summary>
                {task.attempts.map(({ receipt, digest, bundle, result }, i) => (
                  <details key={receipt}>
                    <summary>
                      Attempt {i + 1} · {result?.verdict ?? "Unverified"}
                    </summary>
                    <RecordView
                      name={"Attempt " + (i + 1)}
                      data={{ digest, bundle, result }}
                    />
                  </details>
                ))}
              </details>
            )}
          </div>
          {step === "submitted" && (
            <p>
              Approve this exact bundle for a local rehearsal. Only disposable
              copies can change.
            </p>
          )}
          {step === "failed" && (
            <p>
              Review the author context before allowing a correction. The next
              transfer starts from a fresh copy.
            </p>
          )}
          {step === "review" && (
            <p>
              Acceptance rechecks this exact transfer. It grants no production
              access.
            </p>
          )}
          {step === "accepted" && (
            <p>
              Go for this rehearsal only. Repeat the final checks before any
              deployment decision.
            </p>
          )}
          <div className="actions">
            {!closed && (
              <Button
                variant="ghost"
                disabled={busy && pending !== "run"}
                onClick={() => act("revoke")}
              >
                Revoke access
              </Button>
            )}
            {step === "submitted" && (
              <Button
                disabled={disabled}
                onClick={() => act("run", { receipt: latest?.receipt })}
              >
                Run rehearsal
              </Button>
            )}
            {step === "failed" && (
              <Button
                disabled={disabled}
                onClick={() => act("retry", { receipt: latest?.receipt })}
              >
                Approve retry
              </Button>
            )}
            {step === "review" && (
              <Button
                disabled={disabled || !ready}
                onClick={() => act("accept", { receipt: latest?.receipt })}
              >
                Accept rehearsal
              </Button>
            )}
            {closed && (
              <Button
                variant={step === "accepted" ? "outline" : "default"}
                disabled={busy}
                onClick={() => {
                  update(null);
                  fail("");
                  warn("");
                }}
              >
                New transfer
              </Button>
            )}
            {step === "accepted" && (
              <Button
                disabled={disabled || !ready}
                onClick={() => act("export")}
              >
                <Download /> Save transfer kit
              </Button>
            )}
          </div>
        </>
      )}
      {(pending === "accept" || pending === "export") && (
        <p role="status">Rechecking the reviewed transfer.</p>
      )}
      <Busy active={busy || step === "verifying"} />
      <Alert text={error || stale} />
    </main>
  );
}

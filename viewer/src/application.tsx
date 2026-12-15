import { useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Copy,
  Download,
  ShieldCheck,
} from "lucide-react";
import { api, go, useAction } from "./api";
import { Alert, Busy } from "./parts";
import { Button } from "./ui";
import { savePatch } from "./repair";

const clients = {
  cli: "Local CLI",
  codex: "Codex",
  claude: "Claude Code",
  mcp: "MCP client",
};
type Client = keyof typeof clients;
const headings = {
  open: "Task approved",
  verifying: "Checking the proposal",
  failed: "Change required",
  blocked: "Verification blocked",
  review: "Review the proposal",
  accepted: "Proposal accepted",
  rejected: "Proposal rejected",
  revoked: "Access revoked",
  expired: "Task expired",
};
const cases: Record<string, string> = {
  baseline: "Return a copy",
  availability: "Read availability",
  retry: "Repeat the return",
  role_denied: "Deny a member",
  holdout: "Hidden branch check",
};
const rules: Record<string, string> = {
  committed: "Committed releases",
  changed: "Rows changed",
  availability: "Available copies",
};
type Value = number | Record<string, number>;
function value(data: Value) {
  return typeof data === "number"
    ? data
    : Object.entries(data)
        .map(([branch, count]) => branch + " " + count)
        .join(" · ");
}
type Plan = {
  target: "blank" | "partial";
  base: string;
  files: string[];
  cases: string[];
  max_attempts: number;
  seconds: number;
  spec: { max_bytes: number; deletes: string[] };
  tasks: { id: string; requires: string[]; components: string[] }[];
};
type Scope = { plan: Plan; context: object };
type Preview = Scope & { preview: string };
type Attempt = {
  digest: string;
  receipt: string;
  tree: Record<string, string>;
  bytes: number;
  verification_ms: number | null;
  result: {
    verdict: string;
    complete: boolean;
    differences: {
      case: string;
      rule: string;
      step: number;
      expected: Value;
      observed: Value;
      files: string[];
    }[];
    observations: { case: string; complete: boolean }[];
  } | null;
};
type Task = Scope & {
  id: string;
  state: keyof typeof headings;
  reason: string;
  client: Client;
  command: string;
  can_launch: boolean;
  attempts: Attempt[];
  active_seconds: number | null;
  elapsed_seconds: number;
  remaining_seconds: number;
  cost: number | null;
};
const label = (id: string) => id.replaceAll("_", " ");
const request = <T,>(action: string, fields: object = {}) =>
  api<T>("application", { action, ...fields });

// This profile has only ASCII tokens and integers. Round-tripping rejects
// duplicate keys and alternate encodings before any preview request.
function importPlan(raw: string, template: Plan["spec"]) {
  try {
    if (raw.length > 8192) throw new Error();
    const input = JSON.parse(raw);
    if (JSON.stringify(input) !== raw.replace(/\s/g, "")) throw new Error();
    if (input.schema_version === 2) delete input.schema_version;
    const { target, files, deletes, max_attempts, seconds, max_bytes } = input;
    const allowed = ["return.sql", "availability.sql"];
    const bounded = (n: number, max: number) =>
      Number.isInteger(n) && n >= 1 && n <= max;
    if (
      !["blank", "partial"].includes(target) ||
      !Array.isArray(files) ||
      !bounded(files.length, 2) ||
      new Set(files).size !== files.length ||
      !files.every((name) => allowed.includes(name)) ||
      !Array.isArray(deletes) ||
      (deletes.length > 0 &&
        (deletes.length !== 1 ||
          deletes[0] !== "return.sql" ||
          target !== "partial" ||
          !files.includes("return.sql"))) ||
      !bounded(max_attempts, 10) ||
      !bounded(seconds, 3600) ||
      !bounded(max_bytes, 2048)
    )
      throw new Error();
    const spec = {
      ...template,
      target,
      files,
      deletes,
      max_attempts,
      seconds,
      max_bytes,
    };
    if (
      Object.keys(input).length !== Object.keys(spec).length ||
      Object.entries(spec).some(
        ([key, value]) => JSON.stringify(input[key]) !== JSON.stringify(value),
      )
    )
      throw new Error();
    return spec;
  } catch {
    throw new Error(
      "Invalid library plan. Use the JSON template and only edit the target, files, deletes or limits.",
    );
  }
}

// Count only foreground interactions in this view. No keys, targets or timestamps leave it.
function useActivity() {
  const seconds = useRef(0);
  useEffect(() => {
    let last = performance.now();
    function record() {
      const now = performance.now();
      if (last && document.hasFocus() && !document.hidden)
        seconds.current += Math.min(30, (now - last) / 1000);
      last = now;
    }
    function pause() {
      last = 0;
    }
    const events = ["pointerdown", "keydown", "wheel"];
    events.forEach((event) => document.addEventListener(event, record, true));
    window.addEventListener("blur", pause);
    return () => {
      events.forEach((event) =>
        document.removeEventListener(event, record, true),
      );
      window.removeEventListener("blur", pause);
    };
  }, []);
  return seconds;
}

function ScopeDetails({
  plan,
  context,
  disclose = false,
}: Scope & { disclose?: boolean }) {
  return (
    <div>
      <details>
        <summary>Plan and dependencies</summary>
        <dl>
          {plan.tasks.map((task) => (
            <div key={task.id}>
              <dt>{label(task.id)}</dt>
              <dd>
                {task.components.map(label).join(", ")}
                {task.requires.length > 0 &&
                  " · after " + task.requires.join(", ")}
              </dd>
            </div>
          ))}
        </dl>
        <pre tabIndex={0}>{JSON.stringify(plan, null, 2)}</pre>
      </details>
      <details open={disclose}>
        <summary>Author context</summary>
        <pre aria-label="Author preview" tabIndex={0}>
          {JSON.stringify(context, null, 2)}
        </pre>
      </details>
    </div>
  );
}

function Proposal({ attempt, plan }: { attempt: Attempt; plan: Plan }) {
  const { result, digest, tree } = attempt;
  const first = result?.differences[0];
  return (
    <>
      {first && (
        <section className="lab-side">
          <h2>
            {cases[first.case]} · Step {first.step}
          </h2>
          <p>{rules[first.rule]}</p>
          <div className="lab-grid">
            <div>
              Expected<pre>{value(first.expected)}</pre>
            </div>
            <div>
              Observed
              <pre className="lab-mark">{value(first.observed)}</pre>
            </div>
          </div>
          <p>
            Inspect <code>{first.files.join(", ")}</code> first.
          </p>
        </section>
      )}
      {result && (
        <table aria-label="Required checks">
          <tbody>
            {plan.cases.map((name) => {
              const checked = result.observations.find((o) => o.case === name);
              const failed = result.differences.some((d) => d.case === name);
              return (
                <tr key={name}>
                  <th scope="row">{cases[name]}</th>
                  <td>
                    {failed
                      ? "Regression"
                      : !checked?.complete
                        ? "Missing evidence"
                        : "Pass"}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {result && !result.complete && (
        <p>Incomplete coverage blocks acceptance.</p>
      )}
      <section className="lab-side">
        <h2>
          Proposed files <small>{attempt.bytes} bytes submitted</small>
        </h2>
        {Object.entries(tree).map(([path, content]) => (
          <div key={path}>
            <code>{path}</code>
            <pre tabIndex={0} aria-label={path}>
              {content}
            </pre>
          </div>
        ))}
        <details>
          <summary>Tree digest and evidence</summary>
          <code>{digest}</code>
          <pre tabIndex={0}>{JSON.stringify(result, null, 2)}</pre>
        </details>
      </section>
    </>
  );
}

function PrivateCommand({ command, busy }: { command: string; busy: boolean }) {
  const [copied, setCopied] = useState("");
  async function copy() {
    try {
      await navigator.clipboard.writeText(command);
      setCopied("Command copied");
    } catch {
      setCopied("Select the command below and copy it.");
    }
  }
  return (
    <>
      <Button variant="outline" disabled={busy} onClick={copy}>
        <Copy /> Copy command
      </Button>
      <span role="status">{copied}</span>
      {copied && copied !== "Command copied" && (
        <pre tabIndex={0}>{command}</pre>
      )}
    </>
  );
}

function Handoff({
  task,
  busy,
  act,
}: {
  task: Task;
  busy: boolean;
  act: (action: string, fields?: object) => void;
}) {
  const [kind, choose] = useState(task.attempts.length ? "correct" : "branch");
  const { client, command } = task;
  return (
    <>
      {client === "cli" && (
        <fieldset className="data-controls" disabled={busy}>
          <label>
            Local example
            <select value={kind} onChange={(e) => choose(e.target.value)}>
              <option value="branch">Single branch only</option>
              <option value="dependency">Broken availability</option>
              <option value="repeat">Duplicate return</option>
              <option value="correct">Branch-aware return</option>
            </select>
          </label>
          <Button onClick={() => act("sample", { kind })}>
            Check example <ArrowRight />
          </Button>
        </fieldset>
      )}
      {task.can_launch && (client === "claude" || client === "codex") && (
        <Button disabled={busy} onClick={() => act("launch")}>
          Start {clients[client]} session
        </Button>
      )}
      <details open={client !== "cli"}>
        <summary>Private {clients[client]} command</summary>
        <p>
          {client === "mcp"
            ? "Connect this server to a trusted MCP client."
            : "Read the task with this command. Replace read with submit and pipe in the JSON bundle."}{" "}
          Keep the token private.
        </p>
        <PrivateCommand key={command} command={command} busy={busy} />
      </details>
    </>
  );
}

export function Application() {
  const [task, update] = useState<Task | null>();
  const [draft, preview] = useState<Preview>();
  const [target, setTarget] = useState("blank");
  const [client, select] = useState<Client>("cli");
  const [editing, edit] = useState(false);
  const [stale, warn] = useState("");
  const { busy, error, perform, clear } = useAction();
  const activity = useActivity();
  const heading = useRef<HTMLHeadingElement>(null);
  const id = task?.id,
    state = task?.state;
  const latest = task?.attempts.at(-1);
  const receipt = latest?.receipt;
  const plan = draft?.plan ?? task?.plan;
  useEffect(() => {
    heading.current?.focus();
  }, [state, draft, editing, task === null]);
  useEffect(() => {
    if (
      busy ||
      task === null ||
      (state && !["open", "verifying", "failed"].includes(state))
    )
      return;
    let current = true,
      timer: number;
    async function refresh() {
      try {
        const next = await request<Task | null>("status", id ? { id } : {});
        if (!current) return;
        update(next);
        warn("");
      } catch (e) {
        if (!current) return;
        warn((e as Error).message);
      }
      timer = window.setTimeout(refresh, 2000);
    }
    if (!id) refresh();
    else timer = window.setTimeout(refresh, 2000);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [id, state, busy, task === null]);
  function act(action: string, fields: object = {}) {
    perform(async () => {
      const measured = ["approve", "retry", "accept"].includes(action);
      const active_seconds = measured
        ? Math.min(3600, Math.floor(activity.current))
        : undefined;
      const next = await request<Task>(action, {
        id,
        active_seconds,
        ...fields,
      });
      if (measured) activity.current = 0;
      warn("");
      update(next);
      preview(undefined);
    });
  }
  function review(spec?: object | string) {
    perform(async () => {
      const next = await request<Preview>(
        "preview",
        spec !== undefined
          ? {
              client,
              spec:
                typeof spec === "string"
                  ? importPlan(spec, draft!.plan.spec)
                  : spec,
            }
          : { target, client },
      );
      preview(next);
      setTarget(next.plan.target);
      edit(false);
    });
  }
  function download() {
    perform(async () => {
      const result = await request<{ digest: string; patch: string }>(
        "export",
        { id, receipt },
      );
      if (result.digest !== latest?.digest)
        throw new Error("The accepted tree has changed.");
      savePatch(result.patch);
    });
  }
  const closed =
    state && ["accepted", "rejected", "expired", "revoked"].includes(state);
  const ready = latest?.result?.verdict === "pass" && latest.result.complete;
  return (
    <main className="lab data-lab application">
      <Button variant="ghost" onClick={() => go("project")}>
        <ArrowLeft /> Compare revisions
      </Button>
      <div className="lab-meta">
        <ShieldCheck /> Library · SQLite · Synthetic
      </div>
      <h1 tabIndex={-1} ref={heading}>
        {state
          ? headings[state]
          : task === undefined
            ? "Opening task"
            : editing
              ? "Edit plan"
              : draft
                ? "Review the plan"
                : "Migrate library returns"}
      </h1>
      {task === null && !draft && (
        <>
          <p>
            Return a copy once, even on retry. Check what each branch can lend
            after the change.
          </p>
          <fieldset className="data-rules" disabled={busy}>
            <label>
              Target
              <select
                value={target}
                onChange={(e) => setTarget(e.target.value)}
              >
                <option value="blank">Empty project</option>
                <option value="partial">Partial rewrite</option>
              </select>
            </label>
            <label>
              Author
              <select
                value={client}
                onChange={(e) => select(e.target.value as Client)}
              >
                {Object.entries(clients).map(([key, name]) => (
                  <option key={key} value={key}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
          </fieldset>
          <p>
            {client === "cli"
              ? "Try a local example or submit your own SQL. No account needed."
              : "Only use a trusted client. A signed-in session may send context to its provider and read other project files."}
          </p>
          <Button disabled={busy} onClick={() => review()}>
            Preview task <ArrowRight />
          </Button>
        </>
      )}
      {draft && editing && (
        <>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              const fields = new FormData(event.currentTarget);
              const settings = Object.fromEntries(
                Array.from(fields, ([key, value]) => [key, Number(value)]),
              );
              review({ ...draft.plan.spec, ...settings });
            }}
          >
            <fieldset className="data-rules" disabled={busy}>
              <label>
                Attempts
                <input
                  type="number"
                  required
                  name="max_attempts"
                  min="1"
                  max="10"
                  defaultValue={draft.plan.max_attempts}
                />
              </label>
              <label>
                Seconds
                <input
                  type="number"
                  required
                  name="seconds"
                  min="1"
                  max="3600"
                  defaultValue={draft.plan.seconds}
                />
              </label>
              <label>
                Change budget in bytes
                <input
                  type="number"
                  required
                  name="max_bytes"
                  min="1"
                  max="2048"
                  defaultValue={draft.plan.spec.max_bytes}
                />
              </label>
            </fieldset>
            <div className="actions">
              <Button
                type="button"
                variant="ghost"
                disabled={busy}
                onClick={() => {
                  edit(false);
                  clear();
                }}
              >
                Cancel
              </Button>
              <Button disabled={busy}>Preview changes</Button>
            </div>
          </form>
          <details>
            <summary>Import a CLI plan instead</summary>
            <form
              onSubmit={(event) => {
                event.preventDefault();
                review(
                  String(new FormData(event.currentTarget).get("template")),
                );
              }}
            >
              <label>
                Paste the edited output of bisim application template --json
                <textarea
                  name="template"
                  rows={7}
                  required
                  disabled={busy}
                  spellCheck={false}
                  autoComplete="off"
                />
              </label>
              <div className="actions">
                <Button disabled={busy}>Preview imported plan</Button>
              </div>
            </form>
          </details>
        </>
      )}
      {plan && !editing && (
        <p>
          {plan.target === "blank" ? "Empty project" : "Partial rewrite"} ·{" "}
          {clients[task?.client ?? client]} ·{" "}
          {task ? task.attempts.length + " of " : "Up to "}
          {plan.max_attempts} attempts ·{" "}
          {task && ["open", "failed", "verifying"].includes(task.state)
            ? task.remaining_seconds + " seconds left"
            : plan.seconds + " seconds"}
        </p>
      )}
      {draft && !editing && (
        <>
          <section className="lab-side">
            <h2>Return a copy and check availability</h2>
            <p>
              Allow changes to <code>{draft.plan.files.join(", ")}</code> up to{" "}
              {draft.plan.spec.max_bytes} bytes. Keep the source and readers
              fixed.
            </p>
            <p>{draft.plan.cases.map((name) => cases[name]).join(" · ")}</p>
            {draft.plan.spec.deletes.length > 0 && (
              <p className="lab-mark">
                This grant permits deleting return.sql. Both files must exist to
                pass.
              </p>
            )}
            <ScopeDetails {...draft} disclose={client !== "cli"} />
          </section>
          <p>
            Approval lets {clients[client]} read the author context and submit
            one proposal. Only a reviewer can accept the tested files.
          </p>
          <div className="actions">
            <Button
              variant="ghost"
              disabled={busy}
              onClick={() => {
                preview(undefined);
                clear();
              }}
            >
              Back
            </Button>
            <Button
              variant="outline"
              disabled={busy}
              onClick={() => edit(true)}
            >
              Edit plan
            </Button>
            <Button
              disabled={busy}
              onClick={() => act("approve", { preview: draft.preview })}
            >
              {draft.plan.spec.deletes.length
                ? "Approve task and deletion"
                : "Approve task"}
            </Button>
          </div>
        </>
      )}
      {task && (
        <>
          {state === "open" && (
            <Handoff task={task} busy={busy || !!stale} act={act} />
          )}
          {state === "verifying" && (
            <p role="status">
              Checking the frozen tree against both reference runs.
            </p>
          )}
          {["blocked", "expired", "failed", "revoked", "rejected"].includes(
            task.state,
          ) && <p role="status">{label(task.reason)}</p>}
          {latest && state !== "open" && state !== "verifying" && (
            <Proposal plan={task.plan} attempt={latest} />
          )}
          <div>
            <ScopeDetails
              {...task}
              disclose={state === "failed" && task.client !== "cli"}
            />
            <details>
              <summary>Attempt history and usage</summary>
              <p>
                {task.elapsed_seconds} seconds elapsed ·{" "}
                {task.active_seconds ?? "Unknown"} estimated active seconds ·
                Cost {task.cost ?? "unknown"}
              </p>
              {task.attempts.map((entry, index) => (
                <details key={entry.receipt}>
                  <summary>
                    Attempt {index + 1} ·{" "}
                    {entry.result?.verdict ?? "Unverified"}
                    {entry.verification_ms !== null &&
                      " · " + entry.verification_ms + " ms"}
                  </summary>
                  <Proposal attempt={entry} plan={task.plan} />
                </details>
              ))}
            </details>
          </div>
          {state === "failed" && (
            <p>
              Review the updated author context before allowing another
              proposal. The failed case runs first.
            </p>
          )}
          {state === "review" && (
            <p>
              Accept only the files shown above. Your working copy stays
              unchanged.
            </p>
          )}
          {state === "accepted" && (
            <details>
              <summary>Verify the integrated tree</summary>
              <p>
                From a disposable copy of the approved base, run
                <code> git -c core.autocrlf=false apply ../bisim.patch</code>.
                From the original project, run the private check command with
                CANDIDATE replaced by the folder containing the two SQL files.
              </p>
              <PrivateCommand
                command={`bisim application check ${task.id} --tree CANDIDATE --json`}
                busy={busy}
              />
            </details>
          )}
          <fieldset className="actions" disabled={busy}>
            {!closed &&
              (state === "review" ||
              state === "failed" ||
              state === "blocked" ? (
                <Button
                  variant="ghost"
                  onClick={() => act("reject", { receipt })}
                >
                  Reject proposal
                </Button>
              ) : (
                <Button variant="ghost" onClick={() => act("revoke")}>
                  Revoke access
                </Button>
              ))}
            {state === "failed" && (
              <Button
                disabled={!!stale}
                onClick={() => act("retry", { receipt })}
              >
                Approve retry
              </Button>
            )}
            {state === "review" && (
              <Button
                disabled={!ready}
                onClick={() => act("accept", { receipt })}
              >
                Accept proposal
              </Button>
            )}
            {closed && (
              <Button
                variant={state === "accepted" ? "outline" : "default"}
                onClick={() => {
                  update(null);
                  clear();
                  activity.current = 0;
                }}
              >
                New task
              </Button>
            )}
            {state === "accepted" && (
              <Button disabled={!ready} onClick={download}>
                <Download /> Save patch
              </Button>
            )}
          </fieldset>
        </>
      )}
      <Busy active={busy} />
      <Alert text={error || stale} />
    </main>
  );
}

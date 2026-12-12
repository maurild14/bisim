import { useEffect, useState } from "react";
import {
  ArrowRight,
  ChevronDown,
  ChevronRight,
  CircleCheck,
  Copy,
  Download,
  FolderOpen,
  GitBranch,
  ShieldCheck,
  TriangleAlert,
} from "lucide-react";
import { api, go, useAction, type Pins } from "./api";
import {
  flows,
  money,
  sides,
  title,
  shortRevision,
  type Case,
  type Flow,
  type Run,
  type Source,
  type Side,
} from "./model";
import { Alert, Busy, Modal } from "./parts";
import { Revisions } from "./project";
import { Button, Selector } from "./ui";
import { ProgressView } from "./progress";
import { savePatch } from "./repair";

const targets = {
  flask: "Python · Flask",
  app: "JavaScript · Next.js",
} as const;
type Target = keyof typeof targets;
type Scope = Record<Side, Source> & {
  target: Target;
  flow: Flow;
  dependencies: Flow[];
  file: string | null;
};
type Plan = Scope & {
  id: string;
  state: "ready" | "checking" | "review" | "accepted" | "rejected";
  run_id: string | null;
  diff: string | null;
  can_accept: boolean;
};
type Preview = Scope & { proof: string };

function Setup({
  project,
  open,
}: {
  project?: string;
  open: (plan: Plan) => void;
}) {
  const [target, setTarget] = useState<Target>("flask");
  const [flow, setFlow] = useState<Flow>("wholesale");
  const [refs, setRefs] = useState<Pins>({
    reference: "4968138",
    candidate: "224eceb",
  });
  const [missing, omit] = useState<Side[]>([]);
  const [preview, show] = useState<Preview>();
  const [problem, fail] = useState("");
  const [review, confirm] = useState(false);
  const { error, busy, perform, clear } = useAction();
  useEffect(() => {
    let current = true;
    show(undefined);
    fail("");
    clear();
    const timer = setTimeout(() => {
      api<Preview>("migrationpreview", { ...refs, flow, target, missing }).then(
        (data) => {
          if (current) show(data);
        },
        (e) => {
          if (current) fail(e.message);
        },
      );
    }, 250);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [refs, flow, target, missing]);
  const dependency = flows.find((f) => f !== flow)!;
  function approve() {
    if (!preview) return;
    perform(async () => {
      open(
        await api<Plan>("migrationapprove", {
          target,
          flow,
          missing,
          proof: preview.proof,
          reference: preview.reference.revision,
          candidate: preview.candidate.revision,
        }),
      );
    });
  }
  return (
    <main className="form project migration">
      <h1>Plan migration</h1>
      <div className="folder">
        <FolderOpen />
        <span>{project || "Current project"}</span>
      </div>
      <fieldset disabled={busy}>
        <legend>Target language and framework</legend>
        <Selector
          label="Target language and framework"
          value={targets[target]}
          options={Object.values(targets)}
          change={(name) => {
            const target = name === targets.flask ? "flask" : "app";
            setTarget(target);
            setRefs({
              ...refs,
              candidate: target === "flask" ? "224eceb" : "9944233",
            });
          }}
        />
        <Revisions {...{ refs, setRefs, missing, omit, preview }} />
        <div className="scope">
          <label>
            Flow
            <span className="file-choice">
              <select
                aria-label="Flow"
                value={flow}
                onChange={(e) => setFlow(e.target.value as Flow)}
              >
                {flows.map((f) => (
                  <option key={f} value={f}>
                    {title(f)} checkout
                  </option>
                ))}
              </select>
              <ChevronDown />
            </span>
          </label>
          <div>
            Required check
            <span>
              <GitBranch />
              {title(dependency)} checkout
            </span>
          </div>
        </div>
      </fieldset>
      <p className="hint" role="status">
        {missing.length
          ? "Missing order reader. Results cannot be accepted."
          : "Both flows must save one order at the agreed price."}
      </p>
      <Alert text={problem} />
      <div className="actions">
        <Button variant="ghost" onClick={() => go("project")}>
          Back
        </Button>
        <Button disabled={!preview || busy} onClick={() => confirm(true)}>
          Review plan <ArrowRight />
        </Button>
      </div>
      {preview && review && (
        <Modal
          title="Review plan"
          style="migration"
          description={title(flow) + " checkout · " + targets[target]}
          close={() => {
            if (!busy) {
              confirm(false);
              clear();
            }
          }}
        >
          <div className="scope">
            {sides.map((s) => (
              <div key={s}>
                {title(s)}
                <code>
                  {shortRevision(preview[s], 10)} ·{" "}
                  {preview[s].reader ? "SQLite" : "Reader off"}
                </code>
              </div>
            ))}
            <div>
              Required check
              <span>{title(preview.dependencies[0])} checkout</span>
            </div>
            <div>
              Candidate file<code>{preview.file ?? "Read only"}</code>
            </div>
          </div>
          <p className="rule">
            <ShieldCheck />
            One order per flow · $90 wholesale · $100 retail
          </p>
          <p className="hint">
            {missing.length
              ? "Diagnostic only. A missing reader blocks acceptance."
              : preview.file
                ? "An agent can propose one edit to this file. Your working copy stays unchanged."
                : "Only the pinned candidate can be checked."}
          </p>
          <Alert text={error} />
          <div className="actions">
            <Button
              variant="ghost"
              disabled={busy}
              onClick={() => {
                confirm(false);
                clear();
              }}
            >
              Back
            </Button>
            <Button disabled={busy} onClick={approve}>
              <Busy active={busy} />
              Approve plan
            </Button>
          </div>
        </Modal>
      )}
    </main>
  );
}

function outcome(item?: Case) {
  if (!item) return "No result";
  const orders = item.evidence.candidate?.orders;
  if (!orders) return "Unverified";
  if (orders.length !== 1) return orders.length + " orders";
  return money(orders[0].amount);
}

function problem(run: Run) {
  const failed = run.result?.cases?.find((item) => item.first_difference);
  const change = failed?.first_difference;
  if (!failed || !change) {
    const missing = sides.filter((s) => !run.plan[s]?.reader);
    if (missing.length === 2)
      return "Both order readers are off. Stored totals are unverified.";
    if (missing.length)
      return title(missing[0]) + " reader off. Stored totals are unverified.";
    if (run.state === "cancelled")
      return "Cancelled. Reject the incomplete results to start a fresh plan.";
    return "Both flows need complete, passing evidence.";
  }
  const flow = title(failed.flow);
  if (
    change.field === "amount" &&
    typeof change.expected === "number" &&
    typeof change.actual === "number"
  ) {
    return (
      flow +
      " saved " +
      money(change.actual) +
      " instead of " +
      money(change.expected) +
      "."
    );
  }
  if (change.field === "count")
    return flow + " saved " + change.actual + " orders. One was required.";
  return (
    flow +
    " changed at " +
    change.step +
    ". Open the flow to inspect the difference."
  );
}

function Proposal({ diff, file }: { diff: string; file: string }) {
  const [full, setFull] = useState(false);
  // The first two lines of the verifier-generated diff name the old and new files.
  const edits = diff
    .split("\n")
    .slice(2)
    .filter((line) => /^[+-]/.test(line));
  return (
    <section className="proposal">
      <div>
        <code>{file.split("/").at(-1)}</code>
        <Button
          variant="muted"
          aria-expanded={full}
          onClick={() => setFull(!full)}
        >
          {full ? "Changes only" : "Full patch"}
          <ChevronDown />
        </Button>
      </div>
      <pre tabIndex={0} aria-label="Proposed change">
        {full
          ? diff
          : edits.map((line, i) => (
              <span key={i} className={line[0] === "+" ? "added" : "removed"}>
                {line}
              </span>
            ))}
      </pre>
    </section>
  );
}

function Decision({
  plan,
  update,
  reset,
}: {
  plan: Plan;
  update: (p: Plan) => void;
  reset: () => void;
}) {
  const [run, setRun] = useState<Run>();
  const [stale, disconnect] = useState("");
  const [copied, notify] = useState("");
  const [showTask, reveal] = useState(false);
  const { busy, error, perform } = useAction();
  const { state, id, run_id, diff } = plan;
  const closed = state === "accepted" || state === "rejected";
  useEffect(() => {
    if (busy) return;
    let live = true,
      after = 0,
      timer: number;
    async function poll() {
      try {
        const next = await api<Plan>("migrationstatus", { id });
        if (!live) return;
        // Status remains actionable even if a damaged report is withheld.
        update(next);
        const reading = next.run_id
          ? await api<{ run: Run; events: { sequence: number }[] }>("read", {
              id: next.run_id,
              after,
            })
          : null;
        if (!live) return;
        after = reading?.events.at(-1)?.sequence ?? after;
        disconnect("");
        setRun(reading?.run);
        if (next.state === "accepted" || next.state === "rejected") return;
      } catch (e) {
        if (!live) return;
        disconnect((e as Error).message);
      }
      timer = window.setTimeout(
        poll,
        state === "checking" ? 900 : state === "ready" ? 1800 : 6000,
      );
    }
    poll();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [id, state, busy]);
  function performAction(action: "run" | "accept" | "reject") {
    perform(async () => {
      const body = action === "run" ? { id } : { id, run_id };
      update(await api<Plan>("migration" + action, body));
    });
  }
  const task =
    "Read the approved " +
    plan.flow +
    " checkout task with bisim migration " +
    id +
    " --json. " +
    "Propose one change to " +
    plan.file +
    " only. Preserve the required " +
    plan.dependencies.join(" and ") +
    " checkout. " +
    "Pipe the complete UTF-8 replacement with its final newline to bisim migration " +
    id +
    " --submit --json. " +
    "Do not edit the project, approve results or commit.";
  async function copy() {
    try {
      await navigator.clipboard.writeText(task);
      notify("Task copied");
    } catch {
      reveal(true);
      notify("Select and copy the task below.");
    }
  }
  const scope = (
    <p className="subhead">
      {title(plan.flow)} checkout · {targets[plan.target]}
    </p>
  );
  if (state === "ready")
    return (
      <main className="form migration">
        <h1>Plan approved</h1>
        {scope}
        <div className="scope">
          <div>
            Reference<code>{shortRevision(plan.reference, 10)}</code>
          </div>
          <div>
            Candidate<code>{shortRevision(plan.candidate, 10)}</code>
          </div>
          <div>
            Required check<span>{title(plan.dependencies[0])} checkout</span>
          </div>
          {plan.file && (
            <div>
              Editable file<code>{plan.file}</code>
            </div>
          )}
        </div>
        {plan.file ? (
          <p className="hint">
            Paste the task in your project chat. Submitting one edit starts both
            checks. You can also check the candidate as it is.
          </p>
        ) : (
          <p className="hint">
            {sides.some((s) => !plan[s].reader)
              ? "Diagnostic only. A missing reader blocks acceptance."
              : "This file is unavailable for agent edits."}
          </p>
        )}
        <div className="actions">
          {plan.file && (
            <Button variant="outline" disabled={busy || !!stale} onClick={copy}>
              <Copy />
              Copy task
            </Button>
          )}
          <Button
            disabled={busy || !!stale}
            onClick={() => performAction("run")}
          >
            <Busy active={busy} />
            Check candidate
          </Button>
        </div>
        {copied && (
          <p role="status" className="hint">
            {copied}
          </p>
        )}
        {showTask && <code className="manual-task">{task}</code>}
        <Alert text={stale || error} />
        <Button
          variant="muted"
          className="plan-link"
          disabled={busy}
          onClick={() => performAction("reject")}
        >
          Discard plan
        </Button>
      </main>
    );
  if (state === "checking" && run?.id === run_id)
    return <ProgressView run={run} stale={!!stale} />;
  if (run_id && !run && !stale) return <p role="status">Opening checks</p>;
  const complete =
    run &&
    run.id === run_id &&
    run.state === "finished" &&
    run.result?.verdict === "pass" &&
    run.result.coverage?.complete;
  const eligible = !!complete && plan.can_accept;
  const heading =
    state === "accepted"
      ? "Results accepted"
      : state === "rejected"
        ? "Plan closed"
        : state === "checking"
          ? "Checking migration"
          : "Review results";
  return (
    <main className="form migration decision">
      <h1>{heading}</h1>
      {scope}
      {run && (
        <div className="results">
          {[plan.flow, ...plan.dependencies].map((f) => {
            const item = run.result?.cases?.find((c) => c.flow === f);
            const passed = item?.verdict === "pass";
            return (
              <button
                key={f}
                disabled={!item}
                onClick={() => go("run/" + run.id + "/" + f)}
              >
                <span>
                  {title(f)}
                  <small>
                    {f === plan.flow ? "Selected flow" : "Required check"}
                  </small>
                </span>
                <strong>{outcome(item)}</strong>
                <span>
                  {passed ? <CircleCheck /> : <TriangleAlert />}
                  {title(item?.verdict ?? run.stage)}
                </span>
                <ChevronRight />
              </button>
            );
          })}
        </div>
      )}
      {diff && plan.file && <Proposal diff={diff} file={plan.file} />}
      {state === "review" && (
        <p className="hint" role="status">
          {eligible
            ? "Accepting records your decision. Your files stay unchanged."
            : run
              ? problem(run)
              : "Evidence unavailable."}
        </p>
      )}
      {state === "accepted" && (
        <p className="hint">
          Both flows passed.{" "}
          {diff
            ? "Save the reviewed patch to apply it separately."
            : "Your decision has been recorded."}
        </p>
      )}
      <Alert text={stale || error} />
      <div className="actions">
        {state === "review" && (
          <>
            <Button
              variant={eligible ? "ghost" : "outline"}
              disabled={busy}
              onClick={() => performAction("reject")}
            >
              Reject results
            </Button>
            <Button
              disabled={!!stale || busy || !eligible}
              onClick={() => performAction("accept")}
            >
              Accept results
            </Button>
          </>
        )}
        {closed && (
          <>
            {diff && state === "accepted" && (
              <Button
                variant="outline"
                disabled={!!stale}
                onClick={() => savePatch(diff)}
              >
                <Download />
                Save patch
              </Button>
            )}
            <Button onClick={reset}>
              New plan <ArrowRight />
            </Button>
          </>
        )}
      </div>
      {run_id && (
        <Button
          className="plan-link"
          variant="muted"
          onClick={() => go("report/" + run_id)}
        >
          Run report
        </Button>
      )}
    </main>
  );
}

export function Migration({
  link,
  project,
}: {
  link?: string;
  project?: string;
}) {
  const [plan, setPlan] = useState<Plan | null>();
  const [error, fail] = useState("");
  useEffect(() => {
    // Link to the persistent run. The task identifier stays out of the URL.
    if (!link && plan?.run_id) location.replace("#migration/" + plan.run_id);
  }, [link, plan?.run_id]);
  useEffect(() => {
    let live = true;
    api<Plan | null>("migrationstatus", link ? { run_id: link } : {}).then(
      (data) => {
        if (live)
          setPlan(
            !link && data && ["accepted", "rejected"].includes(data.state)
              ? null
              : data,
          );
      },
      (e) => {
        if (live) fail(e.message);
      },
    );
    return () => {
      live = false;
    };
  }, [link]);
  if (error)
    return (
      <main className="form">
        <h1>Plan unavailable</h1>
        <Alert text={error} />
        <Button variant="ghost" onClick={() => go("project")}>
          Back to project
        </Button>
      </main>
    );
  if (plan === undefined) return <p role="status">Opening migration</p>;
  if (!plan) return <Setup project={project} open={setPlan} />;
  return (
    <Decision
      plan={plan}
      update={setPlan}
      reset={() => (link ? go("migration") : setPlan(null))}
    />
  );
}

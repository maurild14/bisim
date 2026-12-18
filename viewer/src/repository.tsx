import { useEffect, useState } from "react";
import { ArrowRight, History, Plus, RefreshCw } from "lucide-react";
import { api, go, hosted, useAction } from "./api";
import { AutoOpen } from "./autoOpen";
import { AutoJob } from "./autoJob";
import { auto, name, type Recent } from "./auto";
import { Button, IconButton } from "./ui";
import { Alert, Busy, Choice, Modal } from "./parts";
import { Mark } from "./identity";
import { OpenWorkspace } from "./repoOpen";
import { observedDraft } from "./repoCases";
import {
  type EditorKind,
  RepoEditor,
  pretty,
  RecordDetails,
} from "./repoEditor";

type Inventory = {
  revision: string;
  file_count: number;
  omitted_count: number;
  notices: string[];
  gaps: string[];
  components: {
    id: string;
    kind: string;
    root: string;
    entrypoint: string | null;
    evidence: string[];
    dependencies: string[];
    hints: string[];
  }[];
  files?: { path: string; role: string; mode: string; size: number }[];
  omitted?: unknown[];
};
type Finding = {
  actor: string;
  entity: string;
  location: string;
  step: string;
  case: string;
  operation: string;
  rule: string;
  side: string;
  at: string;
  expected: unknown;
  observed: unknown;
};
type Report = {
  schema: string;
  id: string;
  state: string;
  workspace?: string;
  mode: string;
  pins: Record<string, string | null>;
  inventory: Record<string, Inventory>;
  target: { language: string; data: string };
  discoveries: {
    id: string;
    label: string;
    status: string;
    basis: string;
    source: unknown[];
    target: unknown[];
  }[];
  history: string[];
  last?: string;
  accepted?: string;
  fix?: string;
  review_diff?: string;
  case?: string;
  deadline?: number;
  attempts: unknown[];
  worker?: unknown;
  capture?: unknown;
  progress?: { operation: string; completed: number; total: number };
  receipt?: string;
  profile?: unknown;
  execution?: { isolation: string; model?: string | null };
  draft_scope?: Record<string, unknown>;
  plan?: {
    operations: {
      id: string;
      criticality: string;
      requires: string[];
      cases: { id: string; steps: { id: string }[] }[];
    }[];
    selected: string[];
    exclusions: Record<string, string>;
    client: string;
    minutes: number;
    attempts: number;
    max_starts: number;
    share_context: boolean;
    tasks: unknown[];
  };
  baseline?: { verdict: string };
  task?: {
    id: string;
    remaining: number;
    unit: string;
    client: string;
    state: string;
    files: string[];
    deletes: string[];
  };
  digest?: string;
  reason: string;
  next: string;
  blocking?: string;
  verdict?: string;
  coverage: {
    selected: string[];
    unverified: string[];
    exclusions?: Record<string, string>;
    complete: boolean;
    gaps?: {
      operation: string;
      case: string;
      at: string;
      rule: string;
      reason: string;
    }[];
  };
  first_difference?: Finding;
  reduction?: unknown;
  checks?: {
    operation: string;
    case: string;
    at: string;
    rule: string;
    matched: boolean;
  }[];
  violations?: Finding[];
  project_verified?: boolean;
  transfer?: { verdict: string };
  transfer_digest?: string;
  recovery_target?: string;
  recovery_available?: boolean;
  automation?: { learn: boolean; gap?: string; detected: unknown };
  parent?: string;
  delivery?: { id: string; run: string };
};
const words = (value?: string) => value?.replaceAll("_", " ") || "";
const heading = (value: string) =>
  value.charAt(0).toUpperCase() + words(value).slice(1);
const locationFor = (id: string, run?: string) =>
  "repo/" + id + (run ? "/" + run : "");
async function request(
  action: string,
  id: string,
  options: Record<string, unknown> = {},
) {
  const result = await api<Report>("repo", { action, id, ...options });
  if (result.schema === "repo/v1" && !result.id)
    throw new Error(heading(result.reason) + " · " + result.next);
  return result;
}

function FilePage({
  side,
  workspace,
  first,
}: {
  side: string;
  workspace: string;
  first: Inventory;
}) {
  const [page, setPage] = useState(0);
  const [item, setItem] = useState(first);
  const { busy, error, perform } = useAction();
  const browse = (p: number) =>
    perform(async () => {
      const result = await request("inspect", workspace, {
        side,
        page: String(p),
      });
      setItem(result.inventory[side]);
      setPage(p);
    });
  const pages = Math.max(
    1,
    Math.ceil(Math.max(item.file_count, item.omitted_count) / 100),
  );
  return (
    <div>
      <h3>{heading(side)} files</h3>
      {pages > 1 && (
        <nav
          aria-label={heading(side) + " inventory pages"}
          className="repo-actions"
        >
          <Button
            variant="ghost"
            disabled={!page || busy}
            onClick={() => browse(page - 1)}
          >
            Previous
          </Button>
          <span aria-live="polite">
            Page {page + 1} of {pages}
          </span>
          <Button
            variant="ghost"
            disabled={page + 1 >= pages || busy}
            onClick={() => browse(page + 1)}
          >
            Next
          </Button>
        </nav>
      )}
      <Alert text={error} />
      {item.files?.map((f) => (
        <p key={f.path}>
          <code>{f.path}</code> · {f.role} · {f.mode} · {f.size} B
        </p>
      ))}
      <RecordDetails
        label={"Omissions · " + item.omitted_count}
        value={item.omitted}
      />
    </div>
  );
}

function InventoryView({ ws }: { ws: Report }) {
  const [view, setView] = useState<Report>();
  const { busy, error, perform } = useAction();
  const items = Object.entries(ws.inventory);
  return (
    <section>
      <div className="repo-columns">
        {items.map(([name, item]) => (
          <article key={name}>
            <div className="repo-line">
              <h2>{heading(name)}</h2>
              <span className="dim">{item.file_count} files</span>
            </div>
            <code title={item.revision}>{item.revision.slice(0, 12)}</code>
            {item.gaps.map((gap) => (
              <p className="repo-gap" key={gap}>
                {heading(gap)}
              </p>
            ))}
            {item.components.map(
              ({ id, kind, root, entrypoint, ...evidence }) => (
                <details key={id}>
                  <summary>
                    {heading(kind)} · <code>{entrypoint || root}</code>
                  </summary>
                  <code>{id}</code>
                  {Object.entries(evidence).map(([title, values]) => (
                    <p key={title}>
                      {heading(title)} ·{" "}
                      {(Array.isArray(values)
                        ? values.join(", ")
                        : String(values)) || "None detected"}
                    </p>
                  ))}
                </details>
              ),
            )}
            <RecordDetails
              label="Revision and notices"
              value={{
                revision: item.revision,
                tree: ws.pins[name],
                notices: item.notices,
              }}
            />
          </article>
        ))}
        {!ws.inventory.target && (
          <article>
            <h2>Empty destination</h2>
            <pre tabIndex={0}>{pretty(ws.target)}</pre>
          </article>
        )}
      </div>
      <div className="repo-actions">
        <Button
          variant="outline"
          disabled={busy}
          onClick={() =>
            view
              ? setView(undefined)
              : perform(async () =>
                  setView(await request("inspect", ws.id, { page: "0" })),
                )
          }
        >
          {view ? "Hide files" : "Browse files"}
        </Button>
      </div>
      <Alert text={error} />
      {view && (
        <div className="repo-columns">
          {Object.entries(view.inventory).map(([side, item]) => (
            <FilePage key={side} side={side} workspace={ws.id} first={item} />
          ))}
        </div>
      )}
    </section>
  );
}

type Command = (action: string, options?: Record<string, unknown>) => void;
function Results({ ws, run, act }: { ws: Report; run: Report; act: Command }) {
  const f = run.first_difference;
  const accepted =
    ws.state === "accepted" &&
    ws.accepted === run.digest &&
    run.verdict === "pass";
  const binding =
    f && run.state !== "stale"
      ? ws.plan?.operations
          .find((op) => op.id === f.operation)
          ?.cases.find((c) => c.id === f.case)
          ?.steps.find((s) => s.id === f.step)
      : undefined;
  const unchanged = run.checks?.filter((c) => c.matched && c.case === f?.case);
  const cases =
    run.state === "stale"
      ? []
      : ws.plan?.operations
          .filter((o) => run.coverage.selected?.includes(o.id))
          .flatMap((o) => o.cases.map((c) => c.id)) || [];
  const selected = run.coverage.selected || [];
  const unverified = run.coverage.unverified || [];
  const excluded = Object.entries(run.coverage.exclusions || {});
  const total = new Set([
    ...selected,
    ...unverified,
    ...excluded.map(([id]) => id),
  ]).size;
  const [which, setCase] = useState(f?.case || cases[0] || "");
  return (
    <section>
      <h1>
        {run.state === "stale"
          ? "Stale evidence"
          : run.case && run.verdict === "pass"
            ? "Replay matched"
            : run.verdict === "pass"
              ? "Selected checks passed"
              : heading(run.verdict || run.state)}
      </h1>
      <p className="dim" role="status">
        {run.state !== "stale" &&
        !run.case &&
        run.coverage.complete &&
        run.verdict === "pass" &&
        run.project_verified
          ? "Declared project verified"
          : "Project verification incomplete"}{" "}
        · {selected.length} of {total} selected · {unverified.length} unverified
        · {excluded.length} excluded
      </p>
      {run.case && (
        <p className="repo-gap">
          Diagnostic replay · {run.case} · Full suite required
          {run.parent && (
            <Button
              variant="ghost"
              onClick={() => go(locationFor(ws.id, run.parent))}
            >
              Parent run
            </Button>
          )}
        </p>
      )}
      {unverified.length > 0 && (
        <p>
          Unverified · {unverified.slice(0, 4).join(", ")}
          {unverified.length > 4 ? "…" : ""}
        </p>
      )}
      {excluded.length > 0 && (
        <p>
          Excluded ·{" "}
          {excluded
            .slice(0, 4)
            .map(([id, reason]) => id + " (" + reason + ")")
            .join(", ")}
          {excluded.length > 4 ? "…" : ""}
        </p>
      )}
      {f && (
        <div className="repo-finding">
          <h2>
            {f.operation} · {f.at}
          </h2>
          <p>
            {f.case} · {f.rule} · {f.actor} · {f.entity} · {f.side}
          </p>
          <p>
            Observed at {f.step} <code>{f.location}</code> · Cause unknown
          </p>
          <div className="repo-columns">
            <div>
              Expected<pre tabIndex={0}>{pretty(f.expected)}</pre>
            </div>
            <div>
              Observed<pre tabIndex={0}>{pretty(f.observed)}</pre>
            </div>
          </div>
          {!!unchanged?.length && (
            <p>Also matched · {unchanged.map((c) => c.rule).join(", ")}</p>
          )}
          <RecordDetails label="Source and target actions" value={binding} />
        </div>
      )}
      {run.coverage.gaps?.map((g, i) => (
        <p key={i} className="repo-gap">
          {[g.operation, g.case, g.at, g.rule, words(g.reason)]
            .filter(Boolean)
            .join(" · ")}
        </p>
      ))}
      <p>{run.next}</p>
      <RecordDetails label="Coverage and exclusions" value={run.coverage} />
      <RecordDetails label="Private evidence" value={run} />
      <RecordDetails label="Verified shorter sequence" value={run.reduction} />
      {ws.review_diff && ws.last === run.id && (
        <details>
          <summary>Review changes</summary>
          <pre tabIndex={0}>{ws.review_diff}</pre>
        </details>
      )}
      {cases.length > 0 && (
        <label>
          Case
          <select value={which} onChange={(e) => setCase(e.target.value)}>
            {cases.map((id) => (
              <option key={id}>{id}</option>
            ))}
          </select>
        </label>
      )}
      <div className="repo-actions">
        {which && run.state !== "stale" && (
          <Button
            variant={run.verdict === "pass" ? "outline" : "default"}
            onClick={() => act("replay", { case: which })}
          >
            Replay case
          </Button>
        )}
        {which &&
          run.verdict === "regression" &&
          run.violations?.some((v) => v.case === which) && (
            <Button
              variant="outline"
              onClick={() => act("fix", { case: which })}
            >
              Plan a fix
            </Button>
          )}
        {run.verdict === "pass" &&
          run.coverage.complete &&
          ws.state === "review" &&
          !accepted &&
          !run.case &&
          ws.last === run.id && (
            <Button onClick={() => act("accept", { digest: run.digest })}>
              Accept result
            </Button>
          )}
        {accepted && ws.delivery?.run === run.id ? (
          <Button onClick={() => act("verify")}>Verify delivery</Button>
        ) : (
          accepted && (
            <Button onClick={() => act("export")}>Export delivery</Button>
          )
        )}
        <Button
          variant="outline"
          onClick={() => act("export", { report_only: true })}
        >
          Save redacted report
        </Button>
        <Button variant="ghost" onClick={() => act("ci")}>
          CI report
        </Button>
        <Button variant="ghost" onClick={() => go(locationFor(ws.id))}>
          Back to scope
        </Button>
      </div>
    </section>
  );
}

const confirmations: Record<string, [string, string]> = {
  recovery: [
    "Export recovery kit",
    "Write a private copy of the accepted synthetic data to a new folder.",
  ],
  capture: [
    "Capture source",
    "Run the source profile twice on fresh copies using only the reviewed cases.",
  ],
  approve: [
    "Approve scope",
    "Authorize the exact digest, allowed changes and budgets below. Changes require a new review.",
  ],
  run: [
    "Run scope",
    "Start the approved work on disposable copies. You can cancel the workspace to revoke the grant.",
  ],
  resume: [
    "Resume work",
    "Continue the current queue within the existing grant.",
  ],
  cancel: [
    "Confirm cancellation",
    "Revoke this workspace and prevent any active worker from publishing a decision.",
  ],
  replay: ["Replay case", "Repeat this case on fresh generations."],
  verify: ["Verify delivery", "Rebuild and test the exact exported tree."],
  accept: [
    "Accept result",
    "Accept only the tested candidate and the scope shown below.",
  ],
};
function Workspace({ id, runId }: { id: string; runId?: string }) {
  const [ws, setWs] = useState<Report>();
  const [run, setRun] = useState<Report>();
  const [diagnostic, setDiagnostic] = useState<{
    title: string;
    next: string;
    detail: unknown;
    proposal?: ReturnType<typeof observedDraft>;
    digest?: string;
  }>();
  const [editor, setEditor] = useState<{
    kind: EditorKind;
    initial: unknown;
  }>();
  const [pending, setPending] = useState<{
    action: string;
    options: Record<string, unknown>;
  }>();
  const [disconnected, setDisconnected] = useState(false);
  const [operation, setOperation] = useState("");
  const [author, setAuthor] = useState("cli");
  const [allowAuthor, setAllowAuthor] = useState(false);
  const { busy, error, perform, clear } = useAction();
  const cancel = useAction();
  useEffect(() => {
    let mounted = true,
      timer: number;
    const load = async () => {
      try {
        const [info, result] = await Promise.all([
          request("status", id),
          runId ? request("show", runId) : undefined,
        ]);
        if (!mounted) return;
        if (result && result.workspace !== info.id)
          throw new Error("Run belongs to another workspace.");
        setWs((old) => (old?.state === "cancelled" ? old : info));
        setRun(result);
        setDisconnected(false);
        const working =
          info.state === "running" || info.task?.state === "authorized" || busy;
        if (info.state !== "cancelled")
          timer = window.setTimeout(load, working ? 1500 : 15000);
      } catch {
        if (!mounted) return;
        setDisconnected(true);
        timer = window.setTimeout(load, 5000);
      }
    };
    if (!editor && !pending) void load();
    return () => {
      mounted = false;
      clearTimeout(timer);
    };
  }, [id, runId, busy, editor, pending]);
  if (!ws)
    return (
      <main className="repo" role="status">
        {disconnected
          ? "Workspace unavailable. Check the ID or reopen with bisim repo view."
          : "Opening workspace"}
      </main>
    );
  const closed = ws.state === "cancelled";
  const active = ws.state === "running" || busy;
  const execute = async (
    action: string,
    options: Record<string, unknown> = {},
  ) => {
    setOperation(action);
    setDiagnostic(undefined);
    const result = await request(
      action,
      action === "verify"
        ? ws.delivery!.id
        : action === "cancel"
          ? id
          : run?.id || id,
      options,
    );
    if (
      result.schema === "decision/v3" &&
      action !== "ci" &&
      action !== "export"
    ) {
      go(locationFor(result.workspace || ws.id, result.id));
      setRun(result);
    } else if (
      ["doctor", "ci", "export", "verify", "recovery"].includes(action) ||
      (action === "auto" && result.blocking)
    ) {
      setDiagnostic({
        title:
          action === "recovery"
            ? result.state === "cancelled"
              ? "Export cancelled"
              : "Recovery kit saved"
            : action === "ci"
              ? "CI report"
              : action === "export"
                ? result.state === "cancelled"
                  ? "Export cancelled"
                  : options.report_only
                    ? "Report saved"
                    : "Delivery exported"
                : heading(result.reason || result.state),
        next: result.next,
        detail: result.worker ?? result,
      });
    } else if (result.inventory) {
      setWs((old) => (old?.state === "cancelled" ? old : result));
      if (result.capture && result.verdict !== "pass") {
        const proposal =
          !result.automation &&
          !result.history.length &&
          !result.attempts.length &&
          !result.fix
            ? observedDraft(result.plan, result.capture)
            : undefined;
        setDiagnostic({
          title: "Source checks incomplete",
          next: proposal
            ? "Both source runs agreed. Review the suggested values, import your changes and capture again."
            : result.next,
          detail: result.capture,
          proposal,
          digest: result.digest,
        });
      }
      if (run) go(locationFor(result.id));
    } else
      setDiagnostic({
        title: heading(result.reason || result.state),
        next: result.next,
        detail: result,
      });
  };
  const act: Command = (action, options = {}) => {
    if (confirmations[action]) {
      setPending({ action, options });
      return;
    }
    void perform(() => execute(action, options));
  };
  const edit = (kind: EditorKind) =>
    perform(async () => {
      const initial =
        kind === "profile"
          ? (await request("profile", id)).profile
          : kind === "plan"
            ? ws.plan || {
                ...ws.draft_scope,
                schema: "scope/v1",
                selected: [],
                operations: [],
                tasks: [],
              }
            : kind === "discover"
              ? { schema: "recordings/v1", source: [], target: [] }
              : undefined;
      setEditor({ kind, initial });
    });
  const client = ws.plan?.client || "cli";
  const primary = (info: Report): [string, () => void] => {
    const runOptions =
      ["codex", "claude"].includes(client) && info.automation
        ? { client, until: "review" }
        : { client };
    if (info.task && info.state !== "draft")
      return ["Resume work", () => act("resume", runOptions)];
    if (info.state === "ready")
      return ["Run approved scope", () => act("run", runOptions)];
    if (
      !info.discoveries.length &&
      !info.profile &&
      !info.plan &&
      info.reason === "inspected"
    )
      return ["Discover behavior", () => act("discover")];
    if (!info.profile) return ["Edit profile", () => edit("profile")];
    if (!info.plan || (info.fix && !info.plan.tasks.length))
      return ["Edit scope", () => edit("plan")];
    if (info.baseline?.verdict !== "pass")
      return ["Capture source", () => act("capture")];
    return ["Approve scope", () => act("approve", { digest: info.digest })];
  };
  const next = primary(ws);
  const move = ws.target.data === "move";
  const offerTransfer =
    ws.target.data === "only" || (move && ws.state === "draft" && !ws.task);
  const transferFirst = offerTransfer && !ws.transfer;
  const latest = ws.last || ws.history.at(-1);
  const readOnly = closed || disconnected;
  const canEdit = !active && !readOnly && !run;
  return (
    <main className="repo">
      <div className="repo-line">
        <code>
          {heading(ws.mode)} · {ws.id.slice(0, 12)}
        </code>
        <IconButton
          label="Refresh status"
          disabled={busy}
          onClick={() => perform(() => execute(run ? "show" : "status"))}
        >
          <RefreshCw />
        </IconButton>
      </div>
      {disconnected && (
        <p role="alert">
          Disconnected · Showing the last known state. Reopen with bisim repo
          view.
        </p>
      )}
      <Alert text={error || cancel.error} />
      {diagnostic && !editor && (
        <section role="status" className="repo-gap">
          <h2>{diagnostic.title}</h2>
          <p>{diagnostic.next}</p>
          {diagnostic.proposal &&
            diagnostic.digest === ws.digest &&
            ws.state === "draft" &&
            canEdit && (
              <>
                <pre tabIndex={0}>{pretty(diagnostic.proposal.changes)}</pre>
                <Button
                  variant="outline"
                  onClick={() => {
                    setEditor({
                      kind: "plan",
                      initial: diagnostic.proposal?.plan,
                    });
                    setDiagnostic(undefined);
                  }}
                >
                  Review observed expectations
                </Button>
              </>
            )}
          <RecordDetails label="Diagnostic details" value={diagnostic.detail} />
        </section>
      )}
      {run ? (
        <fieldset disabled={readOnly || active}>
          <Results ws={ws} run={run} act={act} />
        </fieldset>
      ) : (
        <>
          <h1>
            {closed
              ? "Cancelled"
              : active
                ? "Working"
                : ws.state === "ready"
                  ? "Scope approved"
                  : "Review scope"}
          </h1>
          <p role="status" className="dim">
            {busy ? heading(operation || "working") : heading(ws.reason)} ·{" "}
            {ws.next} <Busy active={active} />
          </p>
          {ws.blocking && <p className="repo-gap">{heading(ws.blocking)}</p>}
          {ws.automation && (
            <>
              <p className="dim">
                {ws.automation.learn
                  ? "Generated inputs · Capture the source to learn stable expectations."
                  : "Expectations derived from two source runs. Review the selected behavior before approval."}
              </p>
              <RecordDetails
                label="Detected technologies and dependencies"
                value={ws.automation.detected}
              />
            </>
          )}
          {canEdit &&
            !editor &&
            ws.state === "draft" &&
            !ws.plan &&
            (ws.target.data === "retain" ||
              (move && ws.transfer?.verdict === "pass")) && (
              <section>
                {ws.mode === "migrate" && (
                  <label>
                    Implementation by
                    <select
                      value={author}
                      onChange={(e) => {
                        setAuthor(e.target.value);
                        setAllowAuthor(false);
                      }}
                    >
                      <option value="cli">Manual CLI</option>
                      <option value="mcp">MCP</option>
                      <option value="codex">Codex CLI</option>
                      <option value="claude">Claude Code</option>
                    </select>
                  </label>
                )}
                {["codex", "claude"].includes(author) && (
                  <Choice checked={allowAuthor} change={setAllowAuthor}>
                    Include approved task details and synthetic examples in the
                    provider request. Allow up to three paid starts after
                    approval.
                  </Choice>
                )}
                <Button
                  disabled={
                    ["codex", "claude"].includes(author) && !allowAuthor
                  }
                  onClick={() =>
                    act("auto", { client: author, share_context: allowAuthor })
                  }
                >
                  Generate checks
                </Button>
                <p className="dim">
                  Prepare commands and synthetic cases without running code.
                </p>
              </section>
            )}
          {ws.task && !closed && ws.state !== "draft" && (
            <div className="repo-gap">
              <h2>
                {ws.task.client} · {ws.task.state}
              </h2>
              <p>
                {ws.task.unit} ·{" "}
                {ws.task.remaining - Number(ws.task.state !== "authorized")}{" "}
                attempts left · Usage and cost unknown
              </p>
              <code>{ws.task.files.join(", ")}</code>
              {ws.task.deletes.length > 0 && (
                <p>May remove · {ws.task.deletes.join(", ")}</p>
              )}
              {ws.task.state === "authorized" && (
                <details>
                  <summary>Private handoff</summary>
                  <p>
                    Set BISIM_REPO_TASK in the authorized client's private
                    environment to this task ID. Keep it out of reports and
                    command arguments.
                  </p>
                  <code>{ws.task.id}</code>
                  <pre tabIndex={0}>
                    {ws.task.client === "mcp"
                      ? "bisim repo mcp"
                      : "bisim repo task read --json\nbisim repo task submit --json < proposal.json"}
                  </pre>
                </details>
              )}
              {ws.review_diff && (
                <details>
                  <summary>Review changes</summary>
                  <pre tabIndex={0}>{ws.review_diff}</pre>
                </details>
              )}
            </div>
          )}
          {ws.progress && (
            <p role="status">
              {ws.progress.operation} · {ws.progress.completed} of{" "}
              {ws.progress.total} cases
            </p>
          )}
          {ws.deadline && (
            <p className="dim">
              Grant ends {new Date(ws.deadline * 1000).toLocaleTimeString()}
            </p>
          )}
          {ws.attempts.length > 0 && (
            <RecordDetails
              label="Review attempts and changes"
              value={ws.attempts}
            />
          )}
          {ws.transfer && (
            <>
              <h2>Transfer · {words(ws.transfer.verdict)}</h2>
              <p>Application behavior unverified</p>
              {move && (
                <p className="dim">
                  A combined check needs a successful PostgreSQL rehearsal and
                  an application profile with independent observations.
                </p>
              )}
              <RecordDetails
                label="Recovery and reconciliation"
                value={ws.transfer}
              />
              {canEdit &&
                ws.target.data === "only" &&
                ws.transfer_digest &&
                ws.state === "review" && (
                  <Button
                    onClick={() =>
                      act("accept", { digest: ws.transfer_digest })
                    }
                  >
                    Accept transfer
                  </Button>
                )}
              {ws.recovery_target && (
                <p>
                  Recovery kit · {ws.recovery_target} ·{" "}
                  {ws.recovery_available ? "Available" : "Acceptance required"}
                </p>
              )}
              {canEdit && ws.recovery_available && (
                <Button onClick={() => act("recovery")}>
                  Export recovery kit
                </Button>
              )}
            </>
          )}
          {!editor && canEdit && (
            <div className="repo-actions">
              {latest && ["review", "accepted"].includes(ws.state) ? (
                <Button onClick={() => go(locationFor(id, latest))}>
                  View result
                </Button>
              ) : (
                ws.target.data !== "only" &&
                ws.task?.state !== "authorized" &&
                ws.state !== "rejected" && (
                  <Button
                    variant={transferFirst ? "outline" : "default"}
                    onClick={next[1]}
                  >
                    {next[0]}
                    <ArrowRight />
                  </Button>
                )
              )}
              {offerTransfer && (
                <Button
                  variant={transferFirst ? "default" : "outline"}
                  onClick={() => edit("transfer")}
                >
                  Rehearse transfer
                </Button>
              )}
              <Button variant="outline" onClick={() => act("doctor")}>
                Check worker
              </Button>
              {ws.delivery?.id && (
                <Button variant="outline" onClick={() => act("verify")}>
                  Verify delivery
                </Button>
              )}
            </div>
          )}
          {editor && (
            <RepoEditor
              {...editor}
              id={id}
              guide={{
                author: ws.mode === "migrate" || !!ws.fix,
                hints: ws.discoveries,
                language: ws.target.language,
                tasks: ws.draft_scope?.tasks,
                components: ws.inventory.source.components,
                model: ws.execution?.model,
              }}
              close={() => setEditor(undefined)}
              submit={execute}
            />
          )}
          <InventoryView ws={ws} />
          <section>
            <h2>Behavior</h2>
            <p className="dim">
              {ws.coverage.selected?.length || 0} selected ·{" "}
              {ws.coverage.unverified?.length || 0} unverified
            </p>
            {ws.discoveries.map((d) => (
              <details key={d.id}>
                <summary>
                  {d.label} · {heading(d.status)}
                </summary>
                <p>{words(d.basis)}</p>
                <pre tabIndex={0}>
                  {pretty({ id: d.id, source: d.source, target: d.target })}
                </pre>
              </details>
            ))}
            {ws.plan?.operations.map((op) => (
              <details key={op.id}>
                <summary>
                  {op.id} · {op.criticality} · {op.cases.length} cases ·{" "}
                  {ws.plan?.selected.includes(op.id)
                    ? "Selected"
                    : "Unverified"}
                </summary>
                {!!op.requires.length && (
                  <p>Depends on {op.requires.join(", ")}</p>
                )}
                <pre tabIndex={0}>{pretty(op.cases)}</pre>
              </details>
            ))}
            {canEdit && !editor && (
              <div className="repo-actions">
                {ws.discoveries.length > 0 && (
                  <Button variant="ghost" onClick={() => act("discover")}>
                    Rediscover
                  </Button>
                )}
                {next[0] !== "Edit profile" && (
                  <Button variant="outline" onClick={() => edit("profile")}>
                    Edit profile
                  </Button>
                )}
                {next[0] !== "Edit scope" && (
                  <Button variant="outline" onClick={() => edit("plan")}>
                    Edit scope
                  </Button>
                )}
                <Button variant="ghost" onClick={() => edit("discover")}>
                  Record sequence
                </Button>
              </div>
            )}
            <RecordDetails
              label="Build steps, seeds and readers"
              value={ws.profile}
            />
            <RecordDetails
              label="Operations, obligations and permissions"
              value={ws.plan}
            />
            <RecordDetails label="Source baseline" value={ws.baseline} />
            <RecordDetails
              label="Suggested tasks for review"
              value={ws.draft_scope}
            />
            {ws.digest && <code>{ws.digest}</code>}
          </section>
          {ws.history.length > 0 && (
            <section>
              <h2>Runs</h2>
              {ws.history.map((key) => (
                <Button
                  key={key}
                  variant="ghost"
                  onClick={() => go(locationFor(id, key))}
                >
                  {key.slice(0, 12)}
                  <ArrowRight />
                </Button>
              ))}
            </section>
          )}
        </>
      )}
      {!readOnly && (
        <Button variant="ghost" onClick={() => act("cancel")}>
          Cancel workspace
        </Button>
      )}
      {pending && (
        <Modal
          title={confirmations[pending.action][0]}
          description={confirmations[pending.action][1]}
          close={() => setPending(undefined)}
          style="repo-dialog"
        >
          {pending.action !== "cancel" && (
            <>
              <code>
                {pending.options.case
                  ? String(pending.options.case)
                  : String(
                      pending.options.digest ||
                        run?.digest ||
                        ws.digest ||
                        ws.transfer_digest ||
                        "",
                    )}
              </code>
              <p>{ws.plan?.selected.join(", ")}</p>
              {pending.action === "approve" && (
                <Choice
                  checked={pending.options.run === true}
                  change={(run) =>
                    setPending({
                      ...pending,
                      options: { ...pending.options, run },
                    })
                  }
                >
                  Run immediately after approval and continue authorized repairs
                  until review
                </Choice>
              )}
              {pending.action === "replay" && (
                <Choice
                  checked={pending.options.reduce === true}
                  change={(reduce) =>
                    setPending({
                      ...pending,
                      options: { ...pending.options, reduce },
                    })
                  }
                >
                  Test a shorter failing sequence with up to four extra trials
                </Choice>
              )}
              {ws.plan && (
                <p>
                  {client} · {ws.plan.minutes} min · {ws.plan.attempts}{" "}
                  submissions per task · {ws.plan.max_starts} paid starts · Cost
                  unknown
                </p>
              )}
              {ws.plan?.share_context && (
                <p className="repo-gap">
                  {client === "codex" && ws.execution?.model && (
                    <>Codex model · {ws.execution.model}. </>
                  )}
                  The provider may receive approved instructions, file names,
                  hashes, operation IDs, limits and feedback. Review the task
                  context for sensitive data.
                </p>
              )}
              {ws.execution && (
                <p>Worker isolation · {ws.execution.isolation}</p>
              )}
              <RecordDetails
                label="Approved task context"
                value={ws.plan?.tasks}
              />
              <RecordDetails label="Execution profile" value={ws.profile} />
              <RecordDetails label="Private scope" value={ws.plan} />
            </>
          )}
          <div className="repo-actions">
            <Button variant="outline" onClick={() => setPending(undefined)}>
              Back
            </Button>
            <Button
              onClick={() => {
                clear();
                setPending(undefined);
                void (pending.action === "cancel" ? cancel.perform : perform)(
                  () =>
                    execute(pending.action, {
                      ...pending.options,
                      confirm: pending.action !== "cancel",
                    }),
                );
              }}
            >
              {confirmations[pending.action][0]}
            </Button>
          </div>
        </Modal>
      )}
    </main>
  );
}

export function Repository({
  route,
  logout,
}: {
  route: string;
  logout?: () => void;
}) {
  const [, id, run] = route.split("/");
  const [recent, setRecent] = useState<string[]>([]);
  const [jobs, setJobs] = useState<Recent[]>([]);
  const [history, show] = useState(false);
  const list = useAction();
  function openHistory() {
    show(true);
    void list.perform(async () =>
      setJobs((await auto<{ jobs: Recent[] }>("recent")).jobs),
    );
  }
  useEffect(() => {
    if (hosted) return;
    let live = true;
    api<{ ids: string[]; initial?: string; run?: string }>("repo", {
      action: "recent",
    })
      .then((result) => {
        if (!live) return;
        setRecent(result.ids);
        if (!id && result.initial) go(locationFor(result.initial, result.run));
      })
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [id]);
  return (
    <>
      <header className="repo-header">
        <button className="brand" onClick={() => go("repo/new")}>
          <Mark />
          Bisim
        </button>
        <nav>
          {logout ? (
            <Button variant="muted" onClick={logout}>
              Sign out
            </Button>
          ) : (
            <Button variant="muted" onClick={() => go("example")}>
              Examples
            </Button>
          )}
          <IconButton label="Recent workspaces" onClick={openHistory}>
            <History />
          </IconButton>
          <IconButton label="New workspace" onClick={() => go("repo/new")}>
            <Plus />
          </IconButton>
        </nav>
      </header>
      {id === "job" && run ? (
        <AutoJob id={run} />
      ) : !hosted && id === "guided" ? (
        <OpenWorkspace />
      ) : !hosted && id && id !== "new" ? (
        <Workspace id={id} runId={run} />
      ) : (
        <AutoOpen />
      )}
      {history && (
        <Modal
          title="Recent workspaces"
          description="Open a saved job or workspace."
          close={() => show(false)}
        >
          <Alert text={list.error} />
          <Busy active={list.busy} />
          {!recent.length && !list.busy && !list.error && !jobs.length && (
            <p>No saved workspaces</p>
          )}
          {jobs.map((job) => (
            <Button
              key={job.id}
              variant="ghost"
              onClick={() => {
                show(false);
                go("repo/job/" + job.id);
              }}
            >
              {job.id.slice(0, 8)} · {name(job.mode)}{" "}
              {job.language && name(job.language)} · {name(job.state)}
            </Button>
          ))}
          {recent.map((key) => (
            <Button
              key={key}
              variant="ghost"
              onClick={() => {
                show(false);
                go(locationFor(key));
              }}
            >
              {key.slice(0, 12)}
              <ArrowRight />
            </Button>
          ))}
        </Modal>
      )}
    </>
  );
}

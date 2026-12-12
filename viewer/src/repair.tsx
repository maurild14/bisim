import { useEffect, useState } from "react";
import {
  ChevronDown,
  CircleCheck,
  CircleDashed,
  Copy,
  Download,
  ExternalLink,
  Square,
} from "lucide-react";
import { api, go, Offline, useAction } from "./api";
import { money, shortRevision, title, type Case, type Run } from "./model";
import { Modal, Busy, Alert } from "./parts";
import { Button, Selector } from "./ui";

const names = { codex: "Codex", claude: "Claude Code" } as const;
type Provider = keyof typeof names;
type Attempt = {
  launch?: boolean;
  launched?: boolean;
  prompt?: string | null;
  id: string;
  provider: Provider;
  file: string;
  state:
    | "proposing"
    | "checking"
    | "suite"
    | "failed"
    | "verified"
    | "stopped"
    | "discarded"
    | "applied"
    | "conflict";
  reason: string | null;
  fingerprint: string | null;
  diff: string | null;
  check: string | null;
  suite: string | null;
};
type State = {
  enabled: boolean;
  providers: Provider[];
  files: string[];
  attempts: Attempt[];
  blocked: string | null;
};
type Preview = {
  proof: string;
  launch_proof: string;
  source: string;
  failure: {
    flow: string;
    step: string;
    rule: string;
    expected: unknown;
    actual: unknown;
  };
  remaining_seconds: number;
};
type Scope = { id: string; flow: string };

function Authorize({
  run,
  state,
  scope,
  update,
}: {
  run: Run;
  state: State;
  scope: Scope;
  update: (state: State) => void;
}) {
  const [provider, choose] = useState(state.providers[0]);
  const [file, setFile] = useState(state.files[0]);
  const [preview, review] = useState<Preview>();
  const [problem, fail] = useState("");
  const { perform, busy, error } = useAction();
  const { id, flow } = scope;
  useEffect(() => {
    review(undefined);
    fail("");
    let current = true;
    const timer = window.setTimeout(() => {
      api<Preview>("repairpreview", {
        id,
        flow,
        provider,
        file,
      }).then(
        (value) => {
          if (current) review(value);
        },
        (e) => {
          if (current) fail(e.message);
        },
      );
    }, 200);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [id, flow, provider, file]);
  function start(launch: boolean) {
    perform(async () => {
      if (!preview) return;
      update(
        await api<State>("repairstart", {
          id,
          flow,
          file,
          provider,
          launch,
          proof: launch ? preview.launch_proof : preview.proof,
        }),
      );
    });
  }
  const candidate = run.plan.candidate!.revision;
  return (
    <fieldset disabled={busy}>
      {state.providers.length > 1 ? (
        <Selector
          label="Provider"
          value={names[provider]}
          options={state.providers.map((p) => names[p])}
          change={(name) =>
            choose(state.providers.find((p) => names[p] === name)!)
          }
        />
      ) : (
        <p>{names[provider]}</p>
      )}
      <div className="scope">
        <div>
          Revisions
          <code>
            {shortRevision(run.plan.reference)} →{" "}
            {shortRevision(run.plan.candidate)}
          </code>
        </div>
        <label>
          Editable file
          <span className="file-choice">
            <select value={file} onChange={(e) => setFile(e.target.value)}>
              {state.files.map((f) => (
                <option key={f}>{f}</option>
              ))}
            </select>
            <ChevronDown />
          </span>
        </label>
        <details>
          <summary>
            Session details
            <ChevronDown />
          </summary>
          <p>
            Attempt {state.attempts.length + 1} of 3 ·{" "}
            {preview
              ? Math.ceil(preview.remaining_seconds / 60) + " min left"
              : "15 min total"}{" "}
            · Your plan applies
          </p>
          <p className="hint">
            {names[provider]} receives the failure and selected file. The
            signed-in CLI can read other files in this project.
          </p>
          {preview && (
            <>
              <pre>{JSON.stringify(preview.failure, null, 2)}</pre>
              <pre tabIndex={0} role="region" aria-label="Shared source">
                {preview.source}
              </pre>
              <p>
                Reference <code>{run.plan.reference.revision}</code>
              </p>
              <p>
                Candidate <code>{candidate}</code>
              </p>
            </>
          )}
        </details>
      </div>
      <p className="hint">
        {candidate.startsWith("worktree:")
          ? "Uses a private copy of pending edits"
          : "Opens in this project"}{" "}
        · Review before apply
      </p>
      <Button className="full" disabled={!preview} onClick={() => start(true)}>
        <Busy active={busy} />
        Start {names[provider]} session
      </Button>
      <Button variant="muted" disabled={!preview} onClick={() => start(false)}>
        Use existing chat
      </Button>
      <Alert text={problem || error} />
    </fieldset>
  );
}

const stages = {
  checking: "Rechecking failure",
  suite: "Running required suite",
  failed: "Verification failed",
  verified: "Ready for review",
  stopped: "Stopped",
  discarded: "Discarded",
  applied: "Applied locally",
  conflict: "Working copy changed",
};
const active = (a?: Attempt) =>
  !!a && ["proposing", "checking", "suite"].includes(a.state);

export function savePatch(text: string) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
  link.download = "bisim.patch";
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

function Patch({ attempt }: { attempt: Attempt }) {
  const path = "examples/store/" + attempt.file;
  const header = "--- a/" + path + "\n+++ b/" + path + "\n";
  const diff = attempt.diff!.startsWith(header)
    ? attempt.diff!.slice(header.length)
    : attempt.diff!;
  return (
    <div className="patch">
      <div>
        <code>{attempt.file}</code>
      </div>
      <pre tabIndex={0} role="region" aria-label="Proposed changes">
        {diff
          .replace(/\n$/, "")
          .split("\n")
          .map((text, i) => (
            <span
              key={i}
              className={
                text.startsWith("@@")
                  ? "dim"
                  : text.startsWith("+")
                    ? "added"
                    : text.startsWith("-")
                      ? "removed"
                      : ""
              }
            >
              {text + "\n"}
            </span>
          ))}
      </pre>
    </div>
  );
}

function SessionTask({
  attempt,
  stale,
  stop,
  busy,
}: {
  attempt: Attempt;
  stale: boolean;
  stop: () => void;
  busy: boolean;
}) {
  const { provider, prompt, launch, launched, reason } = attempt;
  const opening = launch && !launched && !reason;
  const [message, notify] = useState("");
  const [fallback, showTask] = useState(false);
  async function copy() {
    if (!prompt) return;
    try {
      await navigator.clipboard.writeText(prompt);
      notify("Task copied");
    } catch {
      notify("Select and copy the task above.");
    }
  }
  return (
    <>
      <div className="live" role="status">
        {opening ? "Opening" : "Waiting for"} {names[provider]}
      </div>
      {reason && (
        <p role="status" className="notice">
          {reason}
        </p>
      )}
      {opening || !prompt ? (
        <div className="actions">
          <Button disabled={busy} onClick={stop}>
            <Square />
            Stop attempt
          </Button>
        </div>
      ) : launched && !fallback ? (
        <>
          <p className="hint">Continue in the new terminal for this project.</p>
          <div className="actions">
            <Button variant="ghost" onClick={() => showTask(true)}>
              Show task
            </Button>
            <Button disabled={busy} onClick={stop}>
              <Square />
              Stop attempt
            </Button>
          </div>
        </>
      ) : (
        <>
          <p className="hint">
            Paste this task into a signed-in {names[provider]} chat for this
            project.
          </p>
          {prompt && (
            <pre
              className="task"
              tabIndex={0}
              role="region"
              aria-label="Repair task"
            >
              {prompt}
            </pre>
          )}
          <div className="actions">
            <Button variant="ghost" disabled={busy} onClick={stop}>
              <Square />
              Stop attempt
            </Button>
            <Button disabled={!prompt || busy || stale} onClick={copy}>
              <Copy />
              Copy task
            </Button>
          </div>
        </>
      )}
      <p className="hint">
        Stopping blocks submissions and checks. You control the terminal.
      </p>
      {message && (
        <p role="status" className="hint">
          {message}
        </p>
      )}
    </>
  );
}

function AttemptView({
  attempt,
  scope,
  state,
  update,
  another,
  close,
  stale,
}: {
  attempt: Attempt;
  scope: Scope;
  state: State;
  update: (s: State) => void;
  another: () => void;
  close: () => void;
  stale: boolean;
}) {
  const { busy, error, perform } = useAction();
  const [confirm, setConfirm] = useState<"apply" | "discard">();
  const running = active(attempt);
  const ready =
    attempt.state === "verified" &&
    !!attempt.diff &&
    !!attempt.fingerprint &&
    !active(state.attempts.at(-1)) &&
    state.enabled &&
    state.providers.includes(attempt.provider);
  const canDiscard =
    !!attempt.diff &&
    !running &&
    !["applied", "discarded"].includes(attempt.state);
  function submit(action: "apply" | "discard" | "stop") {
    perform(async () => {
      const next = await api<State>("repair" + action, {
        ...scope,
        attempt: attempt.id,
        ...(action === "apply"
          ? { reviewed: true, fingerprint: attempt.fingerprint }
          : {}),
      });
      setConfirm(undefined);
      update(next);
    });
  }
  if (attempt.state === "proposing") {
    return (
      <>
        <SessionTask
          attempt={attempt}
          stale={stale}
          stop={() => submit("stop")}
          busy={busy}
        />
        <Alert text={error} />
      </>
    );
  }
  return (
    <>
      <div role="status" className="live">
        <Busy active={running} />
        {ready && <CircleCheck />}
        {stages[attempt.state]}
      </div>
      <p className="hint">{names[attempt.provider]}</p>
      {running && (
        <p className="hint">
          Stopping blocks submissions and checks. You control the terminal.
        </p>
      )}
      {attempt.reason && <p className="notice">{attempt.reason}</p>}
      {attempt.diff ? (
        <Patch attempt={attempt} />
      ) : (
        <code className="target">{attempt.file}</code>
      )}
      <div className="checks">
        {(["check", "suite"] as const).map((k) => {
          const id = attempt[k];
          const done =
            attempt.state === "verified" ||
            attempt.state === "applied" ||
            attempt.state === "conflict" ||
            (k === "check" && (attempt.state === "suite" || !!attempt.suite));
          const pending =
            k === "check"
              ? attempt.state === "checking"
              : attempt.state === "suite";
          const text = k === "check" ? "Original case" : "Required suite";
          return (
            <div className="spread" key={k}>
              <span>
                {done ? <CircleCheck aria-label="Passed" /> : <CircleDashed />}
                {text}
              </span>
              {id ? (
                <Button
                  variant="ghost"
                  aria-label={
                    "Open " + text.toLowerCase() + " report " + id.slice(0, 8)
                  }
                  onClick={() => {
                    close();
                    go("report/" + id);
                  }}
                >
                  <code>{id.slice(0, 8)}</code>
                  <ExternalLink />
                </Button>
              ) : (
                <span>
                  {pending ? "Running" : running ? "Waiting" : "No report"}
                </span>
              )}
            </div>
          );
        })}
        {attempt.fingerprint && (
          <details>
            <summary>Patch details</summary>
            {attempt.fingerprint && <code>{attempt.fingerprint}</code>}
            {attempt.diff && attempt.state !== "conflict" && (
              <Button variant="ghost" onClick={() => savePatch(attempt.diff!)}>
                <Download />
                Save patch
              </Button>
            )}
          </details>
        )}
      </div>
      {confirm ? (
        <>
          <p role="status">
            {confirm === "apply"
              ? "Apply this patch to your working copy? No commit or merge."
              : "Discard this proposal? Your working copy stays unchanged."}
          </p>
          <div className="actions">
            <Button
              variant="ghost"
              disabled={busy}
              onClick={() => setConfirm(undefined)}
            >
              Back
            </Button>
            <Button
              disabled={busy || stale || (confirm === "apply" && !ready)}
              onClick={() => submit(confirm)}
            >
              {confirm === "apply" ? "Confirm apply" : "Confirm discard"}
            </Button>
          </div>
        </>
      ) : (
        <div className="actions">
          {running && (
            <Button disabled={busy} onClick={() => submit("stop")}>
              <Square />
              Stop attempt
            </Button>
          )}
          {canDiscard && (
            <Button
              variant="ghost"
              disabled={busy || stale}
              onClick={() => setConfirm("discard")}
            >
              Discard
            </Button>
          )}
          {ready && (
            <Button
              disabled={busy || stale}
              onClick={() => setConfirm("apply")}
            >
              Apply patch
            </Button>
          )}
          {attempt.state === "conflict" && attempt.diff && (
            <Button onClick={() => savePatch(attempt.diff!)}>
              <Download />
              Save patch
            </Button>
          )}
          {!running &&
            !ready &&
            state.enabled &&
            !state.blocked &&
            !active(state.attempts.at(-1)) && (
              <Button
                variant={attempt.state === "conflict" ? "outline" : "default"}
                disabled={busy || stale}
                onClick={another}
              >
                New attempt
              </Button>
            )}
        </div>
      )}
      {!running && !ready && (
        <p className="hint">
          {state.enabled ? state.blocked : "Repair is off."}
        </p>
      )}
      <Alert text={error} />
    </>
  );
}

export function Repair({
  run,
  item,
  close,
}: {
  run: Run;
  item: Case;
  close: () => void;
}) {
  const [state, update] = useState<State>();
  const [selected, select] = useState<string>();
  const [problem, fail] = useState("");
  const [stale, mark] = useState(false);
  const id = run.id,
    flow = item.flow;
  const scope = { id, flow };
  useEffect(() => {
    if (state && !active(state.attempts.at(-1))) return;
    let current = true,
      timer: number;
    async function poll() {
      try {
        const value = await api<State>("repairs", { id, flow });
        if (current) {
          mark(false);
          update(value);
        }
      } catch (e) {
        if (!current) return;
        if (e instanceof Offline) {
          mark(true);
          timer = window.setTimeout(poll, 1000);
        } else fail((e as Error).message);
      }
    }
    timer = window.setTimeout(poll, state ? 1000 : 0);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [id, flow, state]);
  const diff = item.first_difference!;
  function display(value: string | number | false) {
    if (diff.field === "count") return value + (value === 1 ? " order" : " orders");
    if (typeof value === "number" && ["amount", "review", "confirmation"].includes(diff.field)) {
      return money(value);
    }
    return value === false ? "Mismatch" : String(value);
  }
  const attempts = state?.attempts ?? [];
  const previous = attempts.at(-1);
  const labels = attempts.map((_, i) => "Attempt " + (i + 1));
  const showHistory = !!previous && selected !== "new";
  function receive(next: State) {
    update(next);
    select(undefined);
    mark(false);
  }
  function panel(value: string) {
    const attempt = attempts[labels.indexOf(value)];
    return state && (
      <AttemptView
        key={attempt.id}
        attempt={attempt}
        scope={scope}
        state={state}
        update={receive}
        another={() => select("new")}
        close={close}
        stale={stale}
      />
    );
  }
  return (
    <Modal
      title="Supervised repair"
      description={
        title(flow) +
        " · " +
        diff.step +
        " · " +
        display(diff.actual) +
        " → " +
        display(diff.expected)
      }
      close={close}
      style={showHistory ? "repair wide" : "repair"}
    >
      {stale && <p role="status">Disconnected · Retrying</p>}
      {problem ? (
        <Alert text={problem} />
      ) : !state ? (
        <p role="status">Checking permissions</p>
      ) : showHistory && attempts.length === 1 ? (
        panel(labels[0])
      ) : showHistory ? (
        <Selector
          label="Attempts"
          options={labels}
          value={selected ?? "Attempt " + attempts.length}
          change={select}
          panel={panel}
        />
      ) : !state.enabled ? (
        <p>
          Repair is off. Reopen with <code>bisim view --session codex</code> or{" "}
          <code>bisim view --session claude</code> to use a signed-in client.
        </p>
      ) : state.blocked ? (
        <p>{state.blocked}</p>
      ) : (
        <Authorize state={state} run={run} scope={scope} update={receive} />
      )}
      {previous && !showHistory && (
        <Button variant="ghost" onClick={() => select(undefined)}>
          Back to attempts
        </Button>
      )}
    </Modal>
  );
}

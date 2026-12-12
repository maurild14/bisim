import { useEffect, useState } from "react";
import {
  ChevronDown,
  CircleCheck,
  CircleDashed,
  Download,
  ExternalLink,
  Square,
} from "lucide-react";
import { api, go, Offline, useAction } from "./api";
import { money, title, type Case, type Run } from "./model";
import { Modal, Busy, Alert, Input } from "./parts";
import { Button, Selector } from "./ui";

const names = { codex: "Codex", claude: "Claude Code" } as const;
type Provider = keyof typeof names;
type Attempt = {
  id: string;
  provider: Provider;
  file: string;
  budget_cents: number;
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
  cost_cents: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  check: string | null;
  suite: string | null;
};
type State = {
  enabled: boolean;
  providers: Provider[];
  files: string[];
  max_cents: number;
  attempts: Attempt[];
  blocked: string | null;
};
type Preview = {
  proof: string;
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
  const [budget, setBudget] = useState((state.max_cents / 100).toFixed(2));
  const [preview, review] = useState<Preview>();
  const [problem, fail] = useState("");
  const { perform, busy, error } = useAction();
  const budget_cents = Math.round(Number(budget) * 100);
  const valid =
    /^\d+(\.\d{1,2})?$/.test(budget) &&
    budget_cents > 0 &&
    budget_cents <= state.max_cents;
  const { id, flow } = scope;
  useEffect(() => {
    review(undefined);
    fail("");
    if (!valid) return;
    let current = true;
    const timer = window.setTimeout(() => {
      api<Preview>("repairpreview", {
        id,
        flow,
        provider,
        file,
        budget_cents,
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
  }, [id, flow, provider, file, budget_cents, valid]);
  const candidate = run.plan.candidate!.revision;
  const revision = candidate.startsWith("worktree:")
    ? "Copy " + candidate.slice(9, 17)
    : candidate.slice(0, 8);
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
            {run.plan.reference.revision.slice(0, 8)} → {revision}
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
        <label>
          Budget{" "}
          <span className="ref-input">
            USD
            <Input
              inputMode="decimal"
              value={budget}
              onChange={(e) => setBudget(e.target.value)}
            />
          </span>
        </label>
        <details>
          <summary>
            {names[provider]} receives the failure and file
            <ChevronDown />
          </summary>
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
        Attempt {state.attempts.length + 1} of 3 ·{" "}
        {preview
          ? Math.ceil(preview.remaining_seconds / 60) + " min left"
          : "15 min total"}{" "}
        · Advisory budget
      </p>
      <Button
        className="full"
        disabled={!preview || !valid}
        onClick={() =>
          perform(async () => {
            if (preview)
              update(
                await api<State>("repairstart", {
                  id,
                  flow,
                  file,
                  provider,
                  budget_cents,
                  proof: preview.proof,
                }),
              );
          })
        }
      >
        <Busy active={busy} />
        Authorize attempt
      </Button>
      <p className="hint">
        {candidate.startsWith("worktree:")
          ? "Use a private copy of pending edits. "
          : ""}
        Applying changes requires your approval.
      </p>
      <Alert
        text={
          !valid
            ? "Enter $0.01 to " + money(state.max_cents) + "."
            : problem || error
        }
      />
    </fieldset>
  );
}

const stages = {
  proposing: "Requesting patch",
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

function savePatch(text: string) {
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
  const cost =
    attempt.cost_cents == null
      ? "Cost unconfirmed"
      : money(attempt.cost_cents) + " spent";
  return (
    <>
      <div role="status" className="live">
        <Busy active={running} />
        {ready && <CircleCheck />}
        {stages[attempt.state]}
      </div>
      <p className="hint">
        {names[attempt.provider]} · {cost} · {money(attempt.budget_cents)}{" "}
        budget
      </p>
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
        <details>
          <summary>Usage and fingerprint</summary>
          <p>Input tokens · {attempt.input_tokens ?? "Unconfirmed"}</p>
          <p>Output tokens · {attempt.output_tokens ?? "Unconfirmed"}</p>
          {attempt.fingerprint && <code>{attempt.fingerprint}</code>}
          {attempt.diff && attempt.state !== "conflict" && (
            <Button variant="ghost" onClick={() => savePatch(attempt.diff!)}>
              <Download />
              Save patch
            </Button>
          )}
        </details>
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
  const display = (value: string | number | false) =>
    typeof value === "number" &&
    ["amount", "review", "confirmation"].includes(diff.field)
      ? money(value)
      : String(value);
  const attempts = state?.attempts ?? [];
  const previous = attempts.at(-1);
  const labels = attempts.map((_, i) => "Attempt " + (i + 1));
  const showHistory = !!previous && selected !== "new";
  function receive(next: State) {
    update(next);
    select(undefined);
    mark(false);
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
      ) : showHistory ? (
        <Selector
          label="Attempts"
          options={labels}
          value={selected ?? "Attempt " + attempts.length}
          change={select}
          panel={(value) => {
            const attempt = attempts[labels.indexOf(value)];
            return (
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
          }}
        />
      ) : !state.enabled ? (
        <p>
          Repair is off. Reopen with{" "}
          <code>bisim view --repair codex --budget-cents 100</code> to allow
          Codex with an advisory $1.00 budget.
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

import { useEffect, useRef, useState } from "react";
import { ArrowLeft, ArrowRight, Copy } from "lucide-react";
import { api, go, useAction } from "./api";
import { Alert, Busy } from "./parts";
import { Button } from "./ui";

type Case = {
  name: string;
  kind: string;
  role: string;
  actions: string[];
  writes_required: number;
};
type Catalog = {
  roles: string[];
  actions: string[];
  cases: Case[];
  max_writes: number;
  max_steps: number;
  bindings: { from: string; action: string; to: string; effect: string }[];
};
type Rule = {
  id: string;
  state: string;
  support: string[];
  challenges: string[];
  counterexamples: string[];
};
type Observation = {
  history: {
    action: string;
    from: string;
    to: string;
    branch: string;
    effect: string;
    outcome: string;
    barriers: string[];
    facts: Record<string, number>;
  }[];
  facts: Record<string, number>;
  outcome: string;
};
type Recording = {
  role: string;
  actions: string[];
  state: string;
  reason: string;
  observations: Observation[];
};
type Evidence = Partial<Recording> & {
  writes_used?: number;
  steps?: { operation: string; checkpoint: number; required: number[] }[];
  original?: Recording;
  reduced?: Recording;
  violation?: {
    branch: string;
    expected: Record<string, number>;
    observed: Record<string, number>;
  };
  runs?: {
    steps: {
      operation: string;
      actor: number;
      branch: number;
      checkpoint: number;
      effect: string;
      observations: { slot: number; value: boolean | number }[];
    }[];
  }[];
  cases?: (Case & Recording)[];
  rules?: Rule[];
  coverage?: {
    unreplayed: string[];
    exclusions: string[];
    transitions: string[][];
    uncovered_transitions?: string[][];
  };
};
type Score = {
  critical: number;
  replayed: number;
  suggested: number;
  confirmed: number;
};
export type FlowRecord = {
  id: string;
  schema: `flow-${string}/v2`;
  next_action: string;
  state: string;
  reason: string;
  profile?: string;
  catalog?: Catalog;
  graph?: {
    documents: number;
    nodes: { id: string; kind: string }[];
    edges: {
      from: string;
      to: string;
      relation: string;
      evidence: string;
      document: number;
      position: number;
    }[];
    gaps: string[];
  };
  evidence?: Evidence;
  contract?: {
    operation: string;
    slot?: number;
    rule: string;
    controls: string[];
    uncovered_transitions: string[][];
    required_effects: string[];
    assumptions: string[];
    exclusions: string[];
  };
  mapping?: { source: string[]; target: string[]; kind: string };
  challenge?: { count: number; state: string };
  node?: string;
  critical_count?: number;
  review_seconds?: number;
  overall?: Score;
  without_demonstrations?: Score;
};

const words = (id: string) => id.replaceAll("_", " ");
const path = (steps: string[]) => steps.map(words).join(" → ");
const releases = (facts: Record<string, number>) =>
  Object.entries(facts)
    .map(([k, v]) => words(k) + " " + v)
    .join(" · ");

function ObservationList({ observations }: { observations: Observation[] }) {
  return observations.map((observation, i) => (
    <details key={i}>
      <summary>
        Reference {i + 1} · {words(observation.outcome)}
      </summary>
      <p>
        {i ? "Reordered controls and new labels" : "Original controls"} · fresh
        data
      </p>
      <ol className="flow-history">
        {observation.history.map((step, j) => (
          <li key={j}>
            <strong>
              {words(step.action)} · {step.branch}
            </strong>{" "}
            · {step.from} → {step.to}
            <p>
              {words(step.effect)} · {words(step.outcome)} ·{" "}
              {releases(step.facts)}
            </p>
            {step.barriers.length > 0 && (
              <p>Barriers · {path(step.barriers)}</p>
            )}
          </li>
        ))}
      </ol>
      <p>Final releases · {releases(observation.facts)}</p>
    </details>
  ));
}

function TransitionList({ edges }: { edges: string[][] }) {
  return (
    <ul>
      {edges.map(([actor, branch, from, action, to], i) => (
        <li key={i}>
          {actor} · {branch} · {path([from, action, to])}
        </li>
      ))}
    </ul>
  );
}

function StudyScore({ title, score }: { title: string; score: Score }) {
  return (
    <section className="lab-side">
      <h2>{title}</h2>
      <p>
        {score.replayed} of {score.critical} critical operations replayed twice
      </p>
      <p>
        {score.confirmed} of {score.suggested} suggestions confirmed
      </p>
    </section>
  );
}

export function DiscoveryDetails({ record }: { record: FlowRecord }) {
  const evidence = record.evidence;
  const contract = record.contract;
  const titles: Record<string, string> = {
    "flow-contract/v2": "Frozen return contract",
    "flow-specification/v2": "Operator-supplied retry rule",
    "flow-exploration/v2": "Review the reference",
    "flow-recording/v2": "Recorded return",
    "flow-observations/v2": "Operator-supplied replay evidence",
    "flow-reduction/v2":
      record.state === "complete"
        ? "Reduced failing sequence"
        : "Reduction stopped",
    "flow-mapping/v2": "Operation mapping",
    "flow-binding/v2": "Located operation",
    "flow-study/v2": "Discovery study",
  };
  return (
    <>
      <p className="lab-meta">
        {record.profile === "library" || record.schema === "flow-contract/v2"
          ? "Synthetic library"
          : "Project evidence"}{" "}
        · {words(record.state)}
      </p>
      <h1 tabIndex={-1}>{titles[record.schema] ?? "Discover flows"}</h1>
      {record.schema === "flow-study/v2" && (
        <>
          <p>
            {record.critical_count} critical operations
            {record.review_seconds !== undefined && (
              <> · {record.review_seconds} seconds of review</>
            )}
          </p>
          {record.overall && (
            <StudyScore title="Overall" score={record.overall} />
          )}
          {record.without_demonstrations && (
            <StudyScore
              title="Excluding demonstrations"
              score={record.without_demonstrations}
            />
          )}
        </>
      )}
      {evidence?.reason && (
        <p role="status">
          <span>{words(evidence.reason)}</span>
          {evidence.writes_used !== undefined && (
            <> · {evidence.writes_used} write attempts</>
          )}
        </p>
      )}
      {record.node && <p>Operation · {record.node}</p>}
      {record.challenge && (
        <p>
          Verifier challenge · {record.challenge.count} cases ·{" "}
          {words(record.challenge.state)}
        </p>
      )}
      {evidence?.original && evidence.reduced && (
        <section className="lab-side">
          {evidence.violation && (
            <>
              <h2>First divergence · {evidence.violation.branch} branch</h2>
              <p>Expected releases · {releases(evidence.violation.expected)}</p>
              <p>
                <span className="lab-mark">
                  Observed releases · {releases(evidence.violation.observed)}
                </span>
              </p>
            </>
          )}
          {(record.state === "complete"
            ? [evidence.original, evidence.reduced]
            : [evidence.original]
          ).map((replay, i) => (
            <div key={i}>
              <strong>
                {i ? "Reduced" : "Original"} · {replay.actions.length} steps
              </strong>
              <p>{path(replay.actions)}</p>
              <ObservationList observations={replay.observations} />
            </div>
          ))}
        </section>
      )}
      {evidence?.runs && (
        <section className="lab-side">
          <h2>Supplied histories</h2>
          {evidence.steps && (
            <details>
              <summary>Required observations</summary>
              <ol>
                {evidence.steps.map((step, i) => (
                  <li key={i}>
                    {step.operation} · checkpoint {step.checkpoint} · slots{" "}
                    {step.required.join(", ")}
                  </li>
                ))}
              </ol>
            </details>
          )}
          {evidence.runs.map((run, i) => (
            <details key={i}>
              <summary>
                Replay {i + 1} · {run.steps.length} steps
              </summary>
              <ol>
                {run.steps.map((step, j) => (
                  <li key={j}>
                    {step.operation} · {step.effect} · checkpoint{" "}
                    {step.checkpoint} · actor {step.actor} · branch{" "}
                    {step.branch}
                    <p>
                      {step.observations
                        .map((o) => "Slot " + o.slot + " = " + o.value)
                        .join(", ")}
                    </p>
                  </li>
                ))}
              </ol>
            </details>
          ))}
        </section>
      )}
      {record.graph && (
        <>
          <p>
            {record.graph.nodes.filter((n) => n.kind === "operation").length}{" "}
            operations · {record.graph.documents} documents · passive inspection
          </p>
          {record.profile === "metadata_only" && (
            <p>
              Project code stays disabled. The rehearsal uses only the bundled
              library.
            </p>
          )}
          {record.graph.gaps.length > 0 && (
            <p>Gaps · {record.graph.gaps.map(words).join(", ")}</p>
          )}
          <details>
            <summary>
              Declaration evidence · {record.graph.edges.length} edges
            </summary>
            <ul>
              {record.graph.nodes.map((node) => (
                <li key={node.id}>
                  <code>{node.id}</code> · {words(node.kind)}
                </li>
              ))}
            </ul>
            <ul>
              {record.graph.edges.map((edge, i) => (
                <li key={i}>
                  {edge.from} → {edge.to} · {words(edge.relation)} ·{" "}
                  {edge.evidence} document {edge.document}, position{" "}
                  {edge.position}
                </li>
              ))}
            </ul>
          </details>
        </>
      )}
      {record.mapping != null && (
        <section className="lab-side">
          <h2>
            {record.mapping.kind === "service"
              ? "Service mapping"
              : "Operation binding"}
          </h2>
          <p>Source · {record.mapping.source.join(", ")}</p>
          <p>Target · {path(record.mapping.target)}</p>
        </section>
      )}
      {evidence?.role && evidence.observations && (
        <section className="lab-side">
          <h2>{words(evidence.role!)} · recorded history</h2>
          <p>{path(evidence.actions!)}</p>
          <ObservationList observations={evidence.observations} />
        </section>
      )}
      {evidence?.rules && (
        <section className="lab-side">
          <h2>Rule review</h2>
          {evidence.coverage && evidence.cases && (
            <p>
              {evidence.cases.length - evidence.coverage.unreplayed.length} of{" "}
              {evidence.cases.length} cases replayed twice ·{" "}
              {evidence.coverage.transitions.length} observed transitions
            </p>
          )}
          {evidence.rules.map((rule) => (
            <div key={rule.id}>
              <strong>{words(rule.id)}</strong> · {words(rule.state)}
              <p>{rule.challenges.length} challenge cases attempted</p>
              <p>
                Supporting cases ·{" "}
                {rule.support.map(words).join(", ") || "None"}
              </p>
              <p>
                Counterexamples ·{" "}
                {rule.counterexamples.map(words).join(", ") || "None observed"}
              </p>
            </div>
          ))}
        </section>
      )}
      {evidence?.cases && (
        <section className="lab-side">
          <h2>Case histories</h2>
          {evidence.cases.map((c) => (
            <details key={c.name}>
              <summary>
                {words(c.name)} · {words(c.state)}
              </summary>
              <p>
                {words(c.role)} · {words(c.kind)}
              </p>
              <p>{path(c.actions)}</p>
              <p>{words(c.reason)}</p>
              <ObservationList observations={c.observations} />
            </details>
          ))}
        </section>
      )}
      {evidence?.coverage != null && (
        <details>
          <summary>Coverage and gaps</summary>
          <p>
            Unreplayed cases ·{" "}
            {evidence.coverage.unreplayed.map(words).join(", ") || "None"}
          </p>
          <p>Excluded · {evidence.coverage.exclusions.map(words).join(", ")}</p>
          {Object.entries({
            Observed: evidence.coverage.transitions,
            Uncovered: evidence.coverage.uncovered_transitions ?? [],
          }).map(([label, edges]) => (
            <div key={label}>
              <strong>
                {label} transitions · {edges.length}
              </strong>
              <TransitionList edges={edges} />
            </div>
          ))}
        </details>
      )}
      {contract && (
        <section className="lab-side">
          <h2>{words(contract.rule)}</h2>
          {contract.slot && <p>Observed slot · {contract.slot}</p>}
          <dl>
            {Object.entries({
              Operation: [contract.operation],
              Controls: contract.controls,
              "Required effects": contract.required_effects,
              Assumptions: contract.assumptions,
              Exclusions: contract.exclusions,
            }).map(([key, values]) => (
              <div key={key}>
                <dt>{key}</dt>
                <dd>{values.map(words).join(", ")}</dd>
              </div>
            ))}
          </dl>
          {contract.uncovered_transitions && (
            <details>
              <summary>
                Uncovered transitions · {contract.uncovered_transitions.length}
              </summary>
              <TransitionList edges={contract.uncovered_transitions} />
            </details>
          )}
        </section>
      )}
    </>
  );
}

function AuthorPreview({ contractId }: { contractId: string }) {
  const [preview, setPreview] = useState("");
  const [copyStatus, setStatus] = useState("");
  const { perform, error, busy } = useAction();
  async function load() {
    const handoff = await api<FlowRecord>("discovery", {
      operation: "handoff",
      id: contractId,
    });
    if (handoff.schema !== "flow-handoff/v2")
      throw new Error("Handoff unavailable.");
    setPreview(JSON.stringify(handoff, null, 2));
  }
  async function copy() {
    try {
      await navigator.clipboard.writeText(preview);
      setStatus("Copied");
    } catch {
      setStatus("Select the preview text to copy it manually.");
    }
  }
  return (
    <section className="lab-side">
      <h2>Author handoff</h2>
      <p>
        Only approved synthetic examples and obligations are shared. The
        verifier keeps its private challenges. Nothing is sent automatically.
      </p>
      {preview ? (
        <>
          <pre tabIndex={0} aria-label="Author preview">
            {preview}
          </pre>
          <Button onClick={copy}>
            <Copy /> Copy handoff
          </Button>
          <span role="status">{copyStatus}</span>
        </>
      ) : (
        <Button disabled={busy} onClick={() => perform(load)}>
          <Busy active={busy} /> Preview handoff
        </Button>
      )}
      <Alert text={error} />
    </section>
  );
}

type Mode = "record" | "explore" | "reduce";
type Replay = { role: string; actions: string[] };
type Demonstration = Replay & { id: string };
const runLabels: Record<Mode, string> = {
  record: "Replay recording twice",
  explore: "Explore reference cases",
  reduce: "Reproduce and reduce",
};

function GuidedActions({
  catalog,
  draft,
  change,
  disabled,
}: {
  catalog: Catalog;
  draft: Replay;
  change: (value: Replay) => void;
  disabled: boolean;
}) {
  const [action, setAction] = useState("");
  const { role, actions } = draft;
  const state = actions.reduce(
    (previous, step) =>
      catalog.bindings.find((b) => b.from === previous && b.action === step)
        ?.to ?? "",
    "list",
  );
  const denied =
    role === "member" &&
    actions.some((a) =>
      catalog.bindings.some((b) => b.action === a && b.effect === "release"),
    );
  const options = denied
    ? []
    : catalog.bindings.filter((b) => b.from === state);
  const next = options.find((b) => b.action === action) ?? options[0];
  return (
    <>
      <label>
        Test identity
        <select
          value={role}
          disabled={disabled}
          onChange={(e) => change({ role: e.target.value, actions: [] })}
        >
          {catalog.roles.map((r) => (
            <option key={r}>{r}</option>
          ))}
        </select>
      </label>
      <div aria-live="polite">
        <p>
          Ordered actions · {actions.length} of {catalog.max_steps}
        </p>
        <strong>
          {actions.length ? path(actions) : "No actions selected"}
        </strong>
        {denied && <p>Member returns stop at the permission check.</p>}
      </div>
      <div className="flow-edits">
        <label>
          Next action
          <select
            value={next?.action ?? ""}
            disabled={disabled || !next}
            onChange={(e) => setAction(e.target.value)}
          >
            {options.map((b) => (
              <option key={b.action} value={b.action}>
                {words(b.action)} ·{" "}
                {b.action === "select"
                  ? "north"
                  : b.action === "other"
                    ? "south"
                    : b.effect}
              </option>
            ))}
          </select>
        </label>
        <Button
          variant="outline"
          disabled={disabled || actions.length >= catalog.max_steps || !next}
          onClick={() => change({ role, actions: [...actions, next.action] })}
        >
          Add action
        </Button>
        <Button
          variant="ghost"
          disabled={disabled || !actions.length}
          onClick={() => change({ role, actions: actions.slice(0, -1) })}
        >
          Undo last action
        </Button>
      </div>
    </>
  );
}

function ReplayForm({
  catalog,
  busy,
  send,
  recording,
  forget,
}: {
  catalog: Catalog;
  busy: boolean;
  send: (payload: unknown) => void;
  recording?: Demonstration;
  forget: () => void;
}) {
  const [mode, setMode] = useState<Mode>(recording ? "explore" : "record");
  useEffect(() => {
    if (recording) setMode("explore");
  }, [recording]);
  const [budget, setBudget] = useState("0");
  const [priority, prioritize] = useState("");
  const initial = (name: string) =>
    catalog.cases.find((c) => c.name === name)?.actions ?? [];
  const [draft, setDraft] = useState<Replay>({
    role: recording?.role ?? "librarian",
    actions: recording?.actions ?? initial("baseline"),
  });
  const [fault, setFault] = useState<Replay>({
    role: "librarian",
    actions: [...initial("back"), "retry"],
  });
  const validBudget =
    /^\d+$/.test(budget) && Number(budget) <= catalog.max_writes;
  const chosen = mode === "reduce" ? fault : draft;
  const fullCost = catalog.cases.reduce((sum, c) => sum + c.writes_required, 0);
  const replayCost =
    chosen.role === "member"
      ? 0
      : chosen.actions.reduce(
          (sum, action) =>
            sum +
            (action === "parallel_return"
              ? 4
              : action === "return" || action === "retry"
                ? 2
                : 0),
          0,
        );
  return (
    <section className="lab-side">
      <h2>Library return rehearsal</h2>
      <p>
        Each replay starts on fresh, disposable library data. The limit covers
        all resets in this run.
      </p>
      <label>
        Rehearsal mode
        <select
          value={mode}
          disabled={busy}
          onChange={(e) => setMode(e.target.value as Mode)}
        >
          <option value="record">Record a guided return</option>
          <option value="explore">Explore all reference cases</option>
          <option value="reduce">Reduce a Back failure</option>
        </select>
      </label>
      {mode === "explore" ? (
        <>
          {recording && (
            <p>
              Included recording · {recording.role} · {path(recording.actions)}
            </p>
          )}
          <label>
            Priority after baseline
            <select
              value={priority}
              disabled={busy}
              onChange={(e) => prioritize(e.target.value)}
            >
              <option value="">Automatic</option>
              {catalog.cases
                .filter((c) => c.name !== "baseline")
                .map((c) => (
                  <option key={c.name} value={c.name}>
                    {words(c.name)}
                  </option>
                ))}
            </select>
          </label>
          <details>
            <summary>Review {catalog.cases.length} permitted cases</summary>
            <ul>
              {catalog.cases.map((c) => (
                <li key={c.name}>
                  {words(c.name)} · {c.role} · {path(c.actions)}
                </li>
              ))}
            </ul>
          </details>
        </>
      ) : (
        <>
          {mode === "reduce" && (
            <p>
              The example fault releases a copy at the wrong branch after Back.
              Bisim must observe the same failure twice before removing any
              actions.
            </p>
          )}
          <GuidedActions
            key={mode}
            catalog={catalog}
            disabled={busy}
            draft={chosen}
            change={(value) => {
              if (mode === "reduce") setFault(value);
              else {
                forget();
                setDraft(value);
              }
            }}
          />
        </>
      )}
      <label>
        Maximum synthetic writes
        <input
          type="number"
          min="0"
          max={catalog.max_writes}
          step="1"
          disabled={busy}
          value={budget}
          onChange={(e) => setBudget(e.target.value)}
          aria-describedby="write-hint"
          aria-invalid={!validBudget}
        />
      </label>
      <p id="write-hint" role="status">
        {!validBudget
          ? "Enter a whole number from 0 to " + catalog.max_writes + "."
          : mode === "explore"
            ? fullCost +
              " writes for all cases. Lower limits can leave coverage gaps."
            : mode === "reduce"
              ? replayCost +
                " writes for the original pair. Allow more for shorter trials."
              : replayCost + " writes for both replays."}
      </p>
      <Button
        disabled={
          busy || !validBudget || (mode !== "explore" && !chosen.actions.length)
        }
        onClick={() =>
          send({
            operation: mode,
            confirm: true,
            write_budget: Number(budget),
            ...(mode === "explore"
              ? {
                  recording_id: recording?.id ?? null,
                  criticality: priority ? { [priority]: 3 } : {},
                }
              : chosen),
          })
        }
      >
        <Busy active={busy} />
        {runLabels[mode]}
        <ArrowRight />
      </Button>
    </section>
  );
}

export function Discovery() {
  const [data, set] = useState<FlowRecord>();
  const [catalog, setCatalog] = useState<Catalog>();
  const [recording, setRecording] = useState<Demonstration>();
  const [failure, fail] = useState("");
  const main = useRef<HTMLElement>(null);
  const { busy, error, perform } = useAction();
  useEffect(() => {
    let current = true;
    api<FlowRecord>("discovery").then(
      (result) => {
        if (!current) return;
        set(result);
        setCatalog(result.catalog);
      },
      (e) => {
        if (current) fail(e.message);
      },
    );
    return () => {
      current = false;
    };
  }, []);
  useEffect(() => {
    if (!data) return;
    const title = main.current?.querySelector("h1");
    title?.focus({ preventScroll: true });
    title?.scrollIntoView({ block: "start" });
  }, [data]);
  const send = (payload: unknown) =>
    perform(async () => {
      const result = await api<FlowRecord>("discovery", payload);
      const evidence = result.evidence;
      if (result.schema === "flow-recording/v2") {
        setRecording(
          result.state === "complete" && evidence?.role && evidence.actions
            ? { id: result.id, role: evidence.role, actions: evidence.actions }
            : undefined,
        );
      }
      if (result.graph) setRecording(undefined);
      set(result);
    });
  const rule =
    data?.evidence?.state === "complete" &&
    data.evidence.rules?.find((r) => r.state === "supported");
  return (
    <main ref={main} className="lab flow-discovery">
      <Button variant="ghost" onClick={() => go("project")}>
        <ArrowLeft />
        Compare revisions
      </Button>
      {data ? (
        <DiscoveryDetails key={data.id} record={data} />
      ) : (
        !failure && <p role="status">Reading suggestions</p>
      )}
      <Alert text={failure || error} />
      {data?.graph && data.profile !== "metadata_only" && (
        <Button
          variant="ghost"
          disabled={busy}
          onClick={() => send({ operation: "inspect" })}
        >
          Inspect current project declarations
        </Button>
      )}
      {rule && data?.evidence && (
        <section className="lab-side">
          <h2>Freeze this scope</h2>
          <p>
            {data.evidence.coverage?.uncovered_transitions?.length} transitions
            remain outside these controls.
          </p>
          <p>
            Approve one release per loan and preserve availability at the other
            branch. Each control uses fresh synthetic data. Two additional
            verifier challenges may perform up to 12 synthetic writes.
          </p>
          {recording && (
            <p>
              Included recording · {recording.role} · {path(recording.actions)}
            </p>
          )}
          <p>
            Excluded ·{" "}
            {[...(data.evidence.coverage?.exclusions ?? []), "production_data"]
              .map(words)
              .join(", ")}
          </p>
          <Button
            disabled={busy}
            onClick={() =>
              send({
                operation: "freeze",
                id: data.id,
                rule: rule.id,
                confirm: true,
              })
            }
          >
            <Busy active={busy} />
            Approve and freeze {words(rule.id)}
          </Button>
        </section>
      )}
      {data && !data.graph && (
        <details>
          <summary>Private record ID</summary>
          <code>{data.id}</code>
        </details>
      )}
      {data?.contract && <AuthorPreview contractId={data.id} />}
      {catalog &&
        (data?.contract || rule ? (
          <Button variant="ghost" disabled={busy} onClick={() => send({})}>
            Start another rehearsal
          </Button>
        ) : (
          <ReplayForm
            catalog={catalog}
            busy={busy}
            send={send}
            recording={recording}
            forget={() => setRecording(undefined)}
          />
        ))}
    </main>
  );
}

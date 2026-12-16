import { useState } from "react";
import { Button } from "./ui";
import { Choice } from "./parts";
import { Field } from "./repoOpen";
import { Guidance, Text, lines, list, object, taskList } from "./repoGuidance";

type Channel = "cli" | "http" | "browser";
type BrowserStep = {
  action: string;
  role?: string;
  name?: string;
  value?: string;
};
type Binding = {
  channel: Channel;
  argv?: string[];
  stdin?: string;
  path?: string;
  body?: BrowserStep[];
};
type Case = {
  id: string;
  kind: string;
  actor: string;
  steps: { source: Binding; target: Binding }[];
  rules: { id: string; path: string; expected: string | number }[];
};
type Operation = { id: string; requires?: string[]; cases: Case[] };

// A draft can suggest matching source responses, never target outputs or
// values from a failed reader. Import and capture remain explicit actions.
export function observedDraft(scope: unknown, report: unknown) {
  if (
    !object(scope) ||
    !Array.isArray(scope.operations) ||
    !object(report) ||
    !Array.isArray(report.checks) ||
    !object(report.coverage) ||
    !Array.isArray(report.coverage.gaps) ||
    report.coverage.gaps.some(
      (g) => g.reason !== "unstable_or_unexpected_reference",
    )
  )
    return;
  const operations = structuredClone(scope.operations);
  const changes = [];
  for (const check of report.checks) {
    if (check.matched) continue;
    const observed = check.raw?.R1;
    if (
      check.at !== "response" ||
      check.step !== "action" ||
      check.raw?.R2 !== observed ||
      !(
        (typeof observed === "string" && observed.length <= 4096) ||
        Number.isSafeInteger(observed)
      )
    )
      return;
    const op = operations.find((o) => o.id === check.operation);
    if (!editable(op)) return;
    const rule = op.cases
      .find((c) => c.id === check.case)
      ?.rules.find((r) => r.id === check.rule && r.path === check.path);
    if (!rule || typeof rule.expected !== typeof observed) return;
    changes.push({
      operation: op.id,
      case: check.case,
      path: rule.path,
      previous: rule.expected,
      observed,
    });
    rule.expected = observed;
  }
  if (changes.length)
    return { changes, plan: { ...scope, operations, share_context: false } };
}

function example(id: string, kind: string, channel: Channel): Case {
  const binding: Binding =
    channel === "cli"
      ? { channel, argv: [], stdin: "" }
      : channel === "http"
        ? { channel, path: "/" }
        : {
            channel,
            path: "/",
            body: [{ action: "read", role: "heading", name: "" }],
          };
  const rule = (id: string, path: string, expected: number | string) => ({
    id,
    path,
    expected,
    step: "action",
    at: "response",
  });
  const data = {
    id,
    kind,
    actor: "operator",
    entity: "item",
    steps: [{ id: "action", source: binding, target: binding }],
    rules:
      channel === "cli"
        ? [
            rule("exit", "/exit", 0),
            rule("output", "/stdout", ""),
            rule("error", "/stderr", ""),
          ]
        : [
            rule("status", "/status", 200),
            rule("output", channel === "browser" ? "/body/0" : "/body", ""),
          ],
  };
  return data;
}

// Restrict structured editing to the single-action examples this editor emits.
// Multi-step imports retain their original rules, headers and reader decisions.
function editable(op: unknown): op is Operation {
  if (
    !object(op) ||
    typeof op.id !== "string" ||
    !list(op.requires ?? []) ||
    !Array.isArray(op.cases) ||
    !op.cases.length
  )
    return false;
  const type = op.cases[0]?.steps?.[0]?.source?.channel;
  if (!["cli", "http", "browser"].includes(type)) return false;
  const rules = example("", "", type).rules;
  return op.cases.every((c) => {
    if (
      !object(c) ||
      typeof c.id !== "string" ||
      typeof c.actor !== "string" ||
      typeof c.kind !== "string" ||
      !Array.isArray(c.steps) ||
      c.steps.length !== 1 ||
      c.steps[0]?.id !== "action" ||
      !Array.isArray(c.rules) ||
      c.rules.length !== rules.length
    )
      return false;
    const { source, target } = c.steps[0];
    return (
      [source, target].every(
        (b) =>
          b?.channel === type &&
          list(b.argv ?? []) &&
          typeof (b.stdin ?? "") === "string" &&
          typeof (b.path ?? "/") === "string" &&
          (type === "cli" || (b.method ?? "GET") === "GET") &&
          (type !== "browser" ||
            (Array.isArray(b.body) &&
              b.body.length > 0 &&
              b.body.every(
                (s: unknown) =>
                  object(s) &&
                  typeof s.action === "string" &&
                  ["read", "click", "fill", "back"].includes(s.action) &&
                  Object.values(s).every((val) => typeof val === "string") &&
                  !s.handle &&
                  !s.label,
              ))),
      ) &&
      c.rules.every(
        (r, i) =>
          r?.id === rules[i].id &&
          r.step === "action" &&
          r.at === "response" &&
          typeof r.path === "string" &&
          (r.normalize ?? "strict") === "strict" &&
          ((type === "http" && i === 1) || r.path === rules[i].path) &&
          typeof r.expected === typeof rules[i].expected,
      )
    );
  });
}

export function planIssue(raw: string, guide: Guidance) {
  let doc: unknown;
  try {
    doc = JSON.parse(raw);
  } catch {
    return "Check the document for invalid JSON.";
  }
  if (!object(doc) || !Array.isArray(doc.operations) || !list(doc.selected))
    return;
  if (!doc.selected.length) return "Add and select at least one operation.";
  for (const op of doc.operations) {
    if (!editable(op) || !doc.selected.includes(op.id)) continue;
    const inputs = new Set<string>();
    for (const c of op.cases) {
      const step = c.steps[0];
      const key = JSON.stringify(step.source);
      if (c.kind !== "example" && inputs.has(key))
        return "Use different source inputs for the control, counterexample and challenge.";
      if (c.kind !== "example") inputs.add(key);
      for (const binding of [step.source, step.target]) {
        if (
          binding.channel === "browser" &&
          (!binding.body?.some((a) => a.action === "read") ||
            binding.body.some(
              (a) => a.action !== "back" && (!a.name || !a.role),
            ))
        )
          return "Include a read action and complete each browser locator.";
      }
    }
  }
  const tasks = doc.tasks ?? [];
  if (!guide.author || !taskList(tasks)) return;
  if (!tasks.length) return "Add an author task for the selected operations.";
  if (
    tasks.some(
      (t) =>
        !t.files.length ||
        t.files.some((name) => !name.trim()) ||
        !t.operations.length,
    )
  )
    return "Give every author task a writable file and at least one check.";
  if (doc.selected.some((op) => !tasks.some((t) => t.operations.includes(op))))
    return "Assign every selected operation to an author task.";
  if (tasks.some((t) => (t.context?.length ?? 0) > 4096))
    return "Keep author instructions within 4096 characters per task.";
  if (
    (doc.client === "codex" || doc.client === "claude") &&
    (!doc.share_context || !doc.max_starts)
  )
    return "Review provider access and set a positive start limit.";
}

function BrowserActions({
  steps,
  update,
}: {
  steps: BrowserStep[];
  update: (steps: BrowserStep[]) => void;
}) {
  return (
    <>
      {steps.map((step, i) => {
        const patch = (after: BrowserStep) =>
          update(steps.map((s, j) => (j === i ? after : s)));
        return (
          <fieldset key={i}>
            <legend>Browser action {i + 1}</legend>
            <label>
              Action
              <select
                value={step.action}
                onChange={(e) => {
                  const action = e.target.value;
                  patch(
                    action === "back"
                      ? { action }
                      : {
                          action,
                          role: step.role ?? "",
                          name: step.name ?? "",
                          ...(action === "fill" ? { value: "" } : {}),
                        },
                  );
                }}
              >
                {["read", "click", "fill", "back"].map((a) => (
                  <option key={a}>{a}</option>
                ))}
              </select>
            </label>
            {step.action !== "back" && (
              <div className="repo-columns">
                <Field
                  label="Role"
                  text={step.role ?? ""}
                  update={(role) => patch({ ...step, role })}
                />
                <Field
                  label="Accessible name"
                  text={step.name ?? ""}
                  update={(name) => patch({ ...step, name })}
                />
              </div>
            )}
            {step.action === "fill" && (
              <Field
                label="Value"
                text={step.value ?? ""}
                update={(value) => patch({ ...step, value })}
              />
            )}
            <Button
              variant="ghost"
              disabled={steps.length < 2}
              onClick={() => update(steps.filter((_, j) => j !== i))}
            >
              Remove action
            </Button>
          </fieldset>
        );
      })}
      <Button
        variant="outline"
        disabled={steps.length >= 32}
        onClick={() =>
          update([...steps, { action: "read", role: "heading", name: "" }])
        }
      >
        Add browser action
      </Button>
    </>
  );
}

function CaseEditor({
  value,
  update,
  remove,
}: {
  value: Case;
  update: (v: Case) => void;
  remove: () => void;
}) {
  const { actor, kind, rules } = value;
  const step = value.steps[0];
  const channel = step.source.channel;
  const [same, setSame] = useState(
    JSON.stringify(step.source) === JSON.stringify(step.target),
  );
  const patch = (side: "source" | "target", binding: Partial<Binding>) => {
    const next = { ...step[side], ...binding };
    update({
      ...value,
      steps: [
        {
          ...step,
          [side]: next,
          ...(same && side === "source" ? { target: next } : {}),
        },
      ],
    });
  };
  const inputs = (side: "source" | "target") => {
    const binding = step[side];
    const label = side === "source" ? "Source" : "Target";
    return channel === "cli" ? (
      <>
        <Text
          label={label + " arguments, one per line"}
          value={binding.argv?.join("\n") ?? ""}
          onChange={(val) => patch(side, { argv: lines(val) })}
        />
        <Text
          label={label + " stdin"}
          value={binding.stdin ?? ""}
          onChange={(stdin) => patch(side, { stdin })}
        />
      </>
    ) : (
      <>
        <Field
          label={label + " path"}
          text={binding.path ?? "/"}
          update={(path) => patch(side, { path })}
        />
        {channel === "browser" && (
          <BrowserActions
            steps={binding.body!}
            update={(body) => patch(side, { body })}
          />
        )}
      </>
    );
  };
  return (
    <details>
      <summary>
        {kind === "challenge"
          ? "Held-out challenge"
          : kind === "counterexample"
            ? "Counterexample"
            : kind === "control"
              ? "Control"
              : "Example"}{" "}
        · <code>{value.id}</code>
      </summary>
      {kind === "challenge" && (
        <p className="dim">
          Keep these inputs and expected values out of author instructions.
        </p>
      )}
      <Field
        label="Actor"
        text={actor}
        update={(actor) => update({ ...value, actor })}
      />
      <Choice
        checked={same}
        change={(yes) => {
          setSame(yes);
          if (yes)
            update({ ...value, steps: [{ ...step, target: step.source }] });
        }}
      >
        Use the same input on both sides
      </Choice>
      <div className={same ? "" : "repo-columns"}>
        <div>{inputs("source")}</div>
        {!same && <div>{inputs("target")}</div>}
      </div>
      {rules.map((rule, i) => {
        const revise = (after: Partial<typeof rule>) =>
          update({
            ...value,
            rules: rules.map((r, k) => (k === i ? { ...r, ...after } : r)),
          });
        if (typeof rule.expected === "number")
          return (
            <label key={rule.id}>
              {channel === "cli" ? "Exit code" : "Response status"}
              <input
                type="number"
                value={rule.expected}
                onChange={(e) => revise({ expected: Number(e.target.value) })}
              />
            </label>
          );
        return (
          <div key={rule.id}>
            {channel === "http" && (
              <Field
                label="Response field pointer"
                text={rule.path}
                hint="/body/name"
                update={(path) => revise({ path })}
              />
            )}
            <Text
              label={
                channel === "cli"
                  ? "Expected " + rule.path.slice(1)
                  : channel === "browser"
                    ? "Expected first read"
                    : "Expected text"
              }
              value={rule.expected}
              onChange={(expected) => revise({ expected })}
            />
          </div>
        );
      })}
      {kind === "example" && (
        <Button variant="ghost" onClick={remove}>
          Remove example
        </Button>
      )}
    </details>
  );
}

export function CaseGuide({
  guide,
  scope,
  update,
}: {
  guide: Guidance;
  scope: Record<string, unknown>;
  update: (p: Record<string, unknown>) => void;
}) {
  const [channel, setChannel] = useState<Channel>("cli");
  const [name, setName] = useState("inspect");
  const [hint, setHint] = useState("");
  const ops = scope.operations;
  const selected = scope.selected;
  if (!Array.isArray(ops) || !list(selected)) return null;
  const id = hint || name;
  const available = guide.hints.filter(
    (d) =>
      d.source.length &&
      d.status !== "unsupported" &&
      !ops.some((x) => x?.id === d.id),
  );
  const used = new Set(
    ops.flatMap((o) =>
      Array.isArray(o?.cases)
        ? o.cases.map((c: unknown) => (object(c) ? c.id : null))
        : [],
    ),
  );
  function fresh(kind: string) {
    let index = 1;
    while (used.has(kind + "-" + index)) index++;
    return kind + "-" + index;
  }
  const add = () => {
    const cases = ["control", "counterexample", "challenge"].map((kind) =>
      example(fresh(kind), kind, channel),
    );
    const operation = { schema: "operation/v3", id, cases };
    const tasks = taskList(scope.tasks) ? scope.tasks : [];
    const suggestions = taskList(guide.tasks) ? guide.tasks : [];
    const owner =
      suggestions.find((t) => t.operations.includes(id)) ??
      (suggestions.length === 1 ? suggestions[0] : undefined);
    const existing =
      tasks.find((t) => t.id === owner?.id) ??
      (tasks.length === 1 && !owner ? tasks[0] : undefined);
    const updated = existing
      ? tasks.map((t) =>
          t === existing
            ? { ...t, operations: [...new Set([...t.operations, id])] }
            : t,
        )
      : owner
        ? [...tasks, { ...owner, operations: [id] }]
        : tasks;
    update({
      operations: [...ops, operation],
      selected: [...selected, id],
      ...(guide.author ? { tasks: updated } : {}),
    });
    setHint("");
    setName("");
  };
  return (
    <>
      <h3>Operation checks</h3>
      {ops.map((op, index) => {
        if (!editable(op)) return null;
        const revise = (patch: Partial<Operation>) =>
          update({
            operations: ops.map((item, i) =>
              index === i ? { ...op, ...patch } : item,
            ),
          });
        return (
          <fieldset key={index} className="repo-checks">
            <legend>
              {op.id} · {op.cases[0].steps[0].source.channel.toUpperCase()}
            </legend>
            <p className="dim">
              Use distinct synthetic inputs. Match the exact output, including
              line endings.
            </p>
            {ops.length > 1 && (
              <details>
                <summary>Prerequisites</summary>
                {ops
                  .filter((o) => o !== op && typeof o?.id === "string")
                  .map((other, i) => (
                    <Choice
                      key={i}
                      checked={op.requires?.includes(other.id) ?? false}
                      change={(yes) =>
                        revise({
                          requires: yes
                            ? [...(op.requires ?? []), other.id]
                            : (op.requires ?? []).filter((x) => x !== other.id),
                        })
                      }
                    >
                      {other.id}
                    </Choice>
                  ))}
              </details>
            )}
            {op.cases.map((c, i) => (
              <CaseEditor
                key={c.id}
                value={c}
                update={(next) =>
                  revise({
                    cases: op.cases.map((v, j) => (j === i ? next : v)),
                  })
                }
                remove={() =>
                  revise({ cases: op.cases.filter((_, j) => i !== j) })
                }
              />
            ))}
            <Button
              variant="outline"
              disabled={op.cases.length >= 256}
              onClick={() =>
                revise({
                  cases: [
                    ...op.cases,
                    example(
                      fresh("example"),
                      "example",
                      op.cases[0].steps[0].source.channel,
                    ),
                  ],
                })
              }
            >
              Add example
            </Button>
          </fieldset>
        );
      })}
      <details open={ops.length === 0}>
        <summary>New operation</summary>
        {available.length > 0 && (
          <label>
            Source behavior
            <select
              value={hint}
              onChange={(e) => {
                const selected = e.target.value;
                setHint(selected);
                if (selected.startsWith("http.")) setChannel("http");
                else if (
                  selected.startsWith("browser.") ||
                  selected.startsWith("recording.")
                )
                  setChannel("browser");
                else if (selected.startsWith("cli.")) setChannel("cli");
              }}
            >
              <option value="">Custom operation</option>
              {available.map((h) => (
                <option key={h.id} value={h.id}>
                  {h.label} · {h.status}
                </option>
              ))}
            </select>
          </label>
        )}
        <div className="repo-columns">
          {hint ? (
            <code>{hint}</code>
          ) : (
            <Field
              label="Operation ID"
              text={name}
              hint="read-item"
              update={setName}
            />
          )}
          <label>
            Interface
            <select
              value={channel}
              onChange={(e) => setChannel(e.target.value as Channel)}
            >
              <option value="cli">Command line</option>
              <option value="http">HTTP GET</option>
              <option value="browser">Browser sequence</option>
            </select>
          </label>
        </div>
        <Button
          variant="outline"
          disabled={
            !/^[a-z][a-z0-9_.-]{0,63}$/.test(id) ||
            ops.some((o) => o?.id === id) ||
            ops.length >= 128
          }
          onClick={add}
        >
          Add operation
        </Button>
      </details>
    </>
  );
}

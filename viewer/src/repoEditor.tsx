import { useState } from "react";
import { Download, Plus } from "lucide-react";
import { Choice, Alert, Busy } from "./parts";
import { Button } from "./ui";
import { Field } from "./repoOpen";
import { api, useAction } from "./api";
import {
  type Guidance,
  ProfileGuide,
  TaskGuide,
  taskList,
} from "./repoGuidance";
import { CaseGuide, planIssue } from "./repoCases";

const title = {
  profile: "Runner profile",
  plan: "Scope",
  discover: "Recordings",
  transfer: "Transfer plan",
};
export type EditorKind = keyof typeof title;
export const pretty = (value: unknown) => JSON.stringify(value, null, 2);
export function RecordDetails({
  label,
  value,
}: {
  label: string;
  value: unknown;
}) {
  return value == null ? null : (
    <details>
      <summary>{label}</summary>
      <pre tabIndex={0}>{pretty(value)}</pre>
    </details>
  );
}

type Step = Record<string, string>;
function Recording({ apply }: { apply: (draft: string) => void }) {
  const [actor, setActor] = useState("");
  const [action, setAction] = useState("click");
  const [handle, setHandle] = useState("");
  const [role, setRole] = useState("button");
  const [name, setName] = useState("");
  const [value, setValue] = useState("");
  const [steps, setSteps] = useState<Step[]>([]);
  function append() {
    const step: Step = { action };
    if (action !== "back")
      Object.assign(step, handle ? { handle } : { role, name });
    if (action === "fill") step.value = value;
    setSteps([...steps, step]);
    setHandle("");
    setName("");
    setValue("");
  }
  return (
    <details>
      <summary>Record a browser sequence</summary>
      <p className="dim">
        Describe a fresh synthetic session in order. These are imported claims
        until a worker repeats the actions.
      </p>
      <div className="repo-columns">
        <Field label="Synthetic actor" text={actor} update={setActor} />
        <label>
          Action
          <select value={action} onChange={(e) => setAction(e.target.value)}>
            {["click", "fill", "read", "back"].map((a) => (
              <option key={a}>{a}</option>
            ))}
          </select>
        </label>
        {action !== "back" && (
          <>
            <Field
              label="Test handle (optional)"
              text={handle}
              update={setHandle}
            />
            {!handle && (
              <>
                <Field label="Accessible role" text={role} update={setRole} />
                <Field label="Accessible name" text={name} update={setName} />
              </>
            )}
            {action === "fill" && (
              <Field label="Synthetic value" text={value} update={setValue} />
            )}
          </>
        )}
      </div>
      <ol>
        {steps.map((step, i) => (
          <li key={i}>{Object.values(step).join(" · ")}</li>
        ))}
      </ol>
      <div className="repo-actions">
        <Button
          variant="outline"
          disabled={
            steps.length >= 32 ||
            (action !== "back" && !handle && (!role || !name)) ||
            (action === "fill" && !value)
          }
          onClick={append}
        >
          <Plus />
          Add step
        </Button>
        <Button
          variant="ghost"
          disabled={!steps.length}
          onClick={() => setSteps(steps.slice(0, -1))}
        >
          Undo step
        </Button>
        <Button
          variant="outline"
          disabled={!actor || !steps.length}
          onClick={() =>
            apply(
              pretty({
                schema: "recordings/v1",
                source: [{ actor, reset: "fresh", steps }],
                target: [],
              }),
            )
          }
        >
          Use recording
        </Button>
      </div>
    </details>
  );
}

function Selection({
  raw,
  change,
  guide,
}: {
  raw: string;
  change: (text: string) => void;
  guide: Guidance;
}) {
  let scope;
  try {
    scope = JSON.parse(raw);
  } catch {
    return null;
  }
  if (!Array.isArray(scope?.operations) || !Array.isArray(scope?.selected))
    return null;
  const ids: string[] = scope.operations
    .map((op: { id: string } | null) => op?.id)
    .filter((id: unknown) => typeof id === "string");
  const chosen = new Set<string>(scope.selected);
  const tasks: unknown = scope.tasks;
  const native = ["codex", "claude"].includes(scope.client);
  const update = (fields: Record<string, unknown>) =>
    change(
      pretty({
        ...scope,
        ...fields,
        ...(native && ("tasks" in fields || "operations" in fields)
          ? { share_context: false }
          : {}),
      }),
    );
  return (
    <>
      <CaseGuide guide={guide} scope={scope} update={update} />
      {ids.length > 0 && (
        <details open>
          <summary>
            Selected operations · {chosen.size} of {ids.length}
          </summary>
          <Button variant="outline" onClick={() => update({ selected: ids })}>
            Select all operations
          </Button>
          {ids.map((id, i) => (
            <Choice
              key={i}
              checked={chosen.has(id)}
              change={(yes) => {
                if (yes) chosen.add(id);
                else chosen.delete(id);
                update({
                  selected: ids.filter((x) => chosen.has(x)),
                  ...(taskList(tasks) && !yes
                    ? {
                        tasks: tasks.map((task) => ({
                          ...task,
                          operations: task.operations.filter((x) => x !== id),
                        })),
                      }
                    : {}),
                });
              }}
            >
              {id}
            </Choice>
          ))}
        </details>
      )}
      <TaskGuide guide={guide} scope={scope} update={update} />
      {Array.isArray(scope.tasks) && scope.tasks.length > 0 && (
        <details open>
          <summary>Author and limits</summary>
          <div className="repo-columns">
            <label>
              Author client
              <select
                value={scope.client || "cli"}
                onChange={(event) =>
                  update({
                    client: event.target.value,
                    share_context: false,
                    max_starts: 0,
                  })
                }
              >
                <option value="cli">Manual CLI</option>
                <option value="mcp">MCP</option>
                <option value="codex">Codex CLI</option>
                <option value="claude">Claude Code</option>
              </select>
            </label>
            <label>
              Attempts per task
              <select
                value={scope.attempts ?? 3}
                onChange={(event) =>
                  update({ attempts: Number(event.target.value) })
                }
              >
                {[1, 2, 3].map((n) => (
                  <option key={n}>{n}</option>
                ))}
              </select>
            </label>
            <label>
              Total minutes
              <input
                type="number"
                min={1}
                max={120}
                value={scope.minutes ?? 30}
                onChange={(e) => update({ minutes: Number(e.target.value) })}
              />
            </label>
            {native && (
              <label>
                Maximum paid starts
                <select
                  value={scope.max_starts ?? 0}
                  onChange={(event) =>
                    update({ max_starts: Number(event.target.value) })
                  }
                >
                  {Array.from({ length: 13 }, (_, n) => (
                    <option key={n}>{n}</option>
                  ))}
                </select>
              </label>
            )}
          </div>
          {native && (
            <>
              <p>
                Allow at least one start per task.{" "}
                {scope.client === "codex" && guide.model && (
                  <>Codex model · {guide.model}. </>
                )}
                The provider may receive the approved instructions, operation
                IDs, file names, hashes, limits and feedback. Costs depend on
                your subscription and usage.
              </p>
              <Choice
                checked={scope.share_context === true}
                change={(share_context) => update({ share_context })}
              >
                Include provider access in the approval request
              </Choice>
            </>
          )}
        </details>
      )}
    </>
  );
}

export function RepoEditor({
  kind,
  id,
  initial,
  close,
  submit,
  guide,
}: {
  kind: EditorKind;
  id: string;
  initial: unknown;
  guide: Guidance;
  close: () => void;
  submit: (
    action: EditorKind,
    options: Record<string, unknown>,
  ) => Promise<void>;
}) {
  const [raw, setRaw] = useState(pretty(initial || {}));
  const [source, setSource] = useState("");
  const [proof, setProof] = useState<{ digest: string; preview: unknown }>();
  const { busy, error, perform } = useAction();
  const issue = kind === "plan" ? planIssue(raw, guide) : undefined;
  function edit(text: string) {
    setRaw(text);
    setProof(undefined);
  }
  function save() {
    const url = URL.createObjectURL(
      new Blob([raw], { type: "application/json" }),
    );
    const a = document.createElement("a");
    a.href = url;
    a.download = "bisim-" + kind + ".json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  function send() {
    void perform(async () => {
      if (kind === "transfer" && !proof) {
        const response = await api<{
          digest: string;
          preview: unknown;
          reason: string;
        }>("repo", { action: kind, id, source, document: raw });
        if (!response.preview)
          throw new Error(
            response.reason?.replaceAll("_", " ") ||
              "Check the database and transfer plan.",
          );
        setProof(response);
        return;
      }
      await submit(kind, {
        document: raw,
        ...(proof ? { source, digest: proof.digest, confirm: true } : {}),
      });
      close();
    });
  }
  return (
    <section className="repo-editor">
      <h2>{title[kind]}</h2>
      <p className="dim">
        Use synthetic inputs only. Imported changes require a new review. Keep
        exported plans private.
      </p>
      <fieldset disabled={busy}>
        {kind === "profile" && <ProfileGuide raw={raw} change={edit} />}
        {kind === "discover" && <Recording apply={edit} />}
        {kind === "plan" && <Selection raw={raw} change={edit} guide={guide} />}
        {kind === "transfer" && (
          <>
            <p>
              Choose a frozen synthetic SQLite database. Verification writes to
              disposable stores.
            </p>
            <Button
              variant="outline"
              onClick={() =>
                perform(async () => {
                  const result = await api<{ handle: string | null }>("repo", {
                    action: "database",
                  });
                  if (result.handle) {
                    setSource(result.handle);
                    setProof(undefined);
                  }
                })
              }
            >
              {source ? "Change database" : "Choose database"}
            </Button>
            {source && (
              <Button
                variant="outline"
                onClick={() =>
                  perform(async () => {
                    const result = await api<{
                      suggested_mapping?: unknown;
                      reason?: string;
                    }>("repo", { action: "transfer", id, source });
                    if (!result.suggested_mapping)
                      throw new Error(
                        result.reason?.replaceAll("_", " ") ||
                          "Review the schema and supply a mapping.",
                      );
                    edit(pretty(result.suggested_mapping));
                  })
                }
              >
                Suggest mapping
              </Button>
            )}
          </>
        )}
        <label>
          Load JSON file
          <input
            type="file"
            accept=".json"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (!file) return;
              void perform(async () => {
                if (file.size > 1024 * 1024)
                  throw new Error("Choose a file under 1 MiB.");
                edit(await file.text());
              });
            }}
          />
        </label>
        <label>
          {title[kind]} JSON
          <textarea
            rows={12}
            spellCheck={false}
            value={raw}
            onChange={(e) => edit(e.target.value)}
          />
        </label>
        {proof && (
          <>
            <h3>Transfer preview</h3>
            <pre tabIndex={0}>{pretty(proof.preview)}</pre>
            <code>{proof.digest}</code>
          </>
        )}
        {issue && (
          <p role="status" className="repo-gap">
            {issue}
          </p>
        )}
        <Alert text={error} />
        <div className="repo-actions">
          <Button
            disabled={!raw || !!issue || (kind === "transfer" && !source)}
            onClick={send}
          >
            {kind === "transfer"
              ? proof
                ? "Confirm transfer"
                : "Preview transfer"
              : kind === "discover"
                ? "Import recordings"
                : "Import " + kind}
          </Button>
          <Button variant="outline" onClick={save}>
            <Download />
            Download JSON
          </Button>
          <Button variant="ghost" onClick={close}>
            Cancel edit
          </Button>
          <Busy active={busy} />
        </div>
      </fieldset>
    </section>
  );
}

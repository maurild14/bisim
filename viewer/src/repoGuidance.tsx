import { Button } from "./ui";
import { Field } from "./repoOpen";
import { Choice } from "./parts";

export type Guidance = {
  author: boolean;
  hints: { id: string; label: string; status: string; source: unknown[] }[];
  tasks: unknown;
  language: string;
  components: {
    id: string;
    root: string;
    kind: string;
    entrypoint: string | null;
  }[];
  model?: string | null;
};

type JsonMap = Record<string, unknown>;
export function object(v: unknown): v is JsonMap {
  return v !== null && typeof v === "object" && !Array.isArray(v);
}
export function list(v: unknown): v is string[] {
  return Array.isArray(v) && v.every((x) => typeof x === "string");
}
export function lines(value: string) {
  return value === "" ? [] : value.split("\n");
}
export function Text({
  label,
  value,
  onChange,
  hint,
  rows = 2,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  hint?: string;
  rows?: number;
}) {
  return (
    <label>
      {label}
      <textarea
        rows={rows}
        spellCheck={false}
        placeholder={hint}
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
    </label>
  );
}

export function ProfileGuide({
  raw,
  change,
}: {
  raw: string;
  change: (value: string) => void;
}) {
  let profile: unknown;
  try {
    profile = JSON.parse(raw);
  } catch {
    return null;
  }
  if (
    !object(profile) ||
    profile.schema !== "runner-profile/v1" ||
    typeof profile.release !== "string"
  )
    return null;
  const doc = profile;
  const update = (patch: JsonMap) =>
    change(JSON.stringify({ ...doc, ...patch }, null, 2));
  return (
    <>
      <Field
        label="Reviewed driver SHA-256"
        text={profile.release}
        update={(release) => update({ release })}
        hint="64 hexadecimal characters"
      />
      <p className="dim">
        Use an offline image installed on your worker. Put the executable on the
        first line and each argument on its own line. Commands run without a
        shell.
      </p>
      <div className="repo-columns">
        {(["source", "target"] as const).map((side) => {
          const env = doc[side];
          if (!object(env) || typeof env.image !== "string") return null;
          const patch = (p: JsonMap) => update({ [side]: { ...env, ...p } });
          const command = (
            key: "invoke" | "start",
            label: string,
            hint: string,
          ) => {
            const values = env[key] ?? [];
            return list(values) ? (
              <Text
                label={label}
                value={values.join("\n")}
                onChange={(value) => patch({ [key]: lines(value) })}
                hint={hint}
              />
            ) : null;
          };
          const build = env.build ?? [];
          const readers = env.readers ?? [];
          return (
            <fieldset key={side}>
              <legend>{side === "source" ? "Source" : "Target"}</legend>
              <Field
                label={
                  side === "source" ? "Source image ID" : "Target image ID"
                }
                hint="sha256:…"
                text={env.image}
                update={(image) => patch({ image })}
              />
              {command(
                "invoke",
                side === "source" ? "Source invocation" : "Target invocation",
                "python3\nmain.py",
              )}
              <details open={Array.isArray(env.start) && env.start.length > 0}>
                <summary>Build and server commands</summary>
                <Field
                  label="Working directory"
                  text={typeof env.root === "string" ? env.root : "."}
                  update={(root) => patch({ root })}
                />
                {Array.isArray(build) && build.every(list) && (
                  <>
                    {build.map((step, i) => (
                      <div key={i}>
                        <Text
                          label={"Build command " + (i + 1)}
                          value={step.join("\n")}
                          onChange={(value) =>
                            patch({
                              build: build.map((item, n) =>
                                i === n ? lines(value) : item,
                              ),
                            })
                          }
                        />
                        <Button
                          variant="ghost"
                          onClick={() =>
                            patch({ build: build.filter((_, n) => n !== i) })
                          }
                        >
                          Remove command
                        </Button>
                      </div>
                    ))}
                    <Button
                      variant="outline"
                      disabled={build.length >= 16}
                      onClick={() => patch({ build: [...build, []] })}
                    >
                      Add build command
                    </Button>
                  </>
                )}
                {command(
                  "start",
                  "Server startup",
                  "./service\n--port\n{port}",
                )}
                <Field
                  label="Readiness path"
                  hint="/health"
                  text={typeof env.ready === "string" ? env.ready : ""}
                  update={(ready) => patch({ ready })}
                />
              </details>
              {Array.isArray(readers) && readers.every(object) && (
                <details open={readers.length > 0}>
                  <summary>Persistence readers</summary>
                  <p className="dim">
                    Use matching reader IDs on both sides. Include owner,
                    identity and every stored value needed to check the write.
                  </p>
                  {readers.map((reader, i) => {
                    const updateReader = (p: JsonMap) =>
                      patch({
                        readers: readers.map((r, n) =>
                          i === n ? { ...r, ...p } : r,
                        ),
                      });
                    return (
                      <fieldset key={i}>
                        <legend>
                          Reader {i + 1} · {String(reader.kind)}
                        </legend>
                        {[
                          "id",
                          "table",
                          ...(reader.kind === "sqlite" ? ["file"] : []),
                        ].map((key) => (
                          <Field
                            key={key}
                            label={
                              {
                                id: "Reader ID",
                                table: "Table",
                                file: "SQLite file",
                              }[key] || key
                            }
                            text={String(reader[key] ?? "")}
                            update={(v) => updateReader({ [key]: v })}
                          />
                        ))}
                        {["columns", "order", "identity", "booleans"].map(
                          (key) => {
                            const value = reader[key] ?? [];
                            return list(value) ? (
                              <Text
                                key={key}
                                label={key + " · one per line"}
                                value={value.join("\n")}
                                onChange={(v) =>
                                  updateReader({ [key]: lines(v) })
                                }
                              />
                            ) : null;
                          },
                        )}
                        <Button
                          variant="ghost"
                          onClick={() =>
                            patch({
                              readers: readers.filter((_, n) => i !== n),
                            })
                          }
                        >
                          Remove reader
                        </Button>
                      </fieldset>
                    );
                  })}
                  {["sqlite", ...(side === "target" ? ["postgres"] : [])].map(
                    (kind) => (
                      <Button
                        variant="outline"
                        key={kind}
                        disabled={readers.length >= 4}
                        onClick={() =>
                          patch({
                            readers: [
                              ...readers,
                              {
                                kind,
                                id: "",
                                table: "",
                                columns: [],
                                order: [],
                              },
                            ],
                          })
                        }
                      >
                        Add {kind === "sqlite" ? "SQLite" : "PostgreSQL"} reader
                      </Button>
                    ),
                  )}
                </details>
              )}
            </fieldset>
          );
        })}
      </div>
    </>
  );
}

type Task = {
  id: string;
  operations: string[];
  files: string[];
  requires?: string[];
  context?: string;
  max_bytes?: number;
  deletes?: string[];
};
export function taskList(v: unknown): v is Task[] {
  return (
    Array.isArray(v) &&
    v.every(
      (t) =>
        object(t) &&
        typeof t.id === "string" &&
        list(t.operations) &&
        list(t.files) &&
        list(t.requires ?? []) &&
        list(t.deletes ?? []) &&
        typeof (t.context ?? "") === "string",
    )
  );
}

function checks(ops: unknown[], ids: string[]) {
  const examples: string[] = [];
  for (const op of ops) {
    if (!object(op) || !ids.includes(String(op.id)) || !Array.isArray(op.cases))
      continue;
    for (const c of op.cases) {
      if (
        !object(c) ||
        !["control", "counterexample", "example"].includes(String(c.kind)) ||
        !Array.isArray(c.steps) ||
        c.steps.length !== 1 ||
        !Array.isArray(c.rules)
      )
        continue;
      const target = c.steps[0]?.target;
      if (
        !object(target) ||
        target.channel !== "cli" ||
        !list(target.argv ?? []) ||
        typeof (target.stdin ?? "") !== "string"
      )
        continue;
      const expected: JsonMap = {};
      for (const r of c.rules) {
        if (
          object(r) &&
          r.at === "response" &&
          typeof r.path === "string" &&
          ["/exit", "/stdout", "/stderr"].includes(r.path)
        )
          expected[r.path.slice(1)] = r.expected;
      }
      if (Object.keys(expected).length)
        examples.push(
          JSON.stringify({
            argv: target.argv ?? [],
            stdin: target.stdin ?? "",
            expected,
          }),
        );
    }
  }
  return examples.join("\n");
}

export function TaskGuide({
  scope,
  update,
  guide,
}: {
  scope: JsonMap;
  update: (patch: JsonMap) => void;
  guide: Guidance;
}) {
  const tasks = scope.tasks ?? [];
  if (
    !guide.author ||
    !taskList(tasks) ||
    !list(scope.selected) ||
    !Array.isArray(scope.operations)
  )
    return null;
  const ids = scope.selected;
  const ops = scope.operations;
  const components = object(scope.components) ? scope.components : {};
  const retirements = object(scope.retirement_reasons)
    ? scope.retirement_reasons
    : {};
  const append = () => {
    let i = 1;
    while (tasks.some((t) => t.id === "task-" + i)) i++;
    const task: Task = {
      id: "task-" + i,
      files: [],
      operations: ids,
      context:
        "Build an independent " +
        (guide.language || "target") +
        " implementation. Include usage notes and tests. Preserve unrelated files and notices.",
    };
    update({ tasks: [...tasks, task] });
  };
  return (
    <>
      <details>
        <summary>Review source components · {guide.components.length}</summary>
        {guide.components.map((c) => (
          <div key={c.id}>
            <label>
              {c.kind} · {c.entrypoint || c.root} · {c.id}
              <select
                value={String(components[c.id] ?? "blocked")}
                onChange={(e) => {
                  const reasons = { ...retirements };
                  if (e.target.value !== "retire") delete reasons[c.id];
                  update({
                    components: { ...components, [c.id]: e.target.value },
                    retirement_reasons: reasons,
                    inventory_reviewed: false,
                  });
                }}
              >
                {["blocked", "migrate", "retain", "replace", "retire"].map(
                  (s) => (
                    <option key={s}>{s}</option>
                  ),
                )}
              </select>
            </label>
            {components[c.id] === "retire" && (
              <Field
                label="Reason for retirement"
                text={String(retirements[c.id] ?? "")}
                update={(reason) =>
                  update({
                    retirement_reasons: { ...retirements, [c.id]: reason },
                    inventory_reviewed: false,
                  })
                }
              />
            )}
          </div>
        ))}
        <Choice
          checked={scope.inventory_reviewed === true}
          change={(inventory_reviewed) => update({ inventory_reviewed })}
        >
          I reviewed the component decisions and any retirements
        </Choice>
      </details>
      <h3>Author tasks · {tasks.length}</h3>
      <p className="dim">
        Each task needs at least one file and a selected check. The planner
        groups circular dependencies for approval. Each file belongs to one
        task.
      </p>
      {tasks.map((task, index) => {
        const patch = (data: Partial<Task>) =>
          update({
            tasks: tasks.map((t, i) =>
              i === index ? { ...task, ...data } : t,
            ),
          });
        const example = checks(ops, task.operations);
        const context = task.context ?? "";
        const enriched = context + "\nPublic CLI examples\n" + example;
        return (
          <details key={index} open={tasks.length === 1}>
            <summary>
              {task.id} · {task.files.length} files · {task.operations.length}{" "}
              checks
            </summary>
            <Text
              label="Allowed files, one per line"
              rows={3}
              value={task.files.join("\n")}
              onChange={(text) => patch({ files: lines(text) })}
            />
            {task.deletes?.length ? (
              <p className="repo-gap">May delete {task.deletes.join(", ")}</p>
            ) : null}
            <label>
              Byte limit including replaced content
              <input
                type="number"
                min={1}
                max={524288}
                value={task.max_bytes ?? 262144}
                onChange={(e) => patch({ max_bytes: Number(e.target.value) })}
              />
            </label>
            <Text
              label="Author instructions"
              value={context}
              rows={4}
              onChange={(value) => patch({ context: value })}
            />
            {example && (
              <Button
                variant="outline"
                disabled={enriched.length > 4096 || context.includes(example)}
                onClick={() => patch({ context: enriched })}
              >
                Append public CLI examples
              </Button>
            )}
            <p className="dim">
              {context.length} of 4096 characters · Only share synthetic
              instructions.
            </p>
            <fieldset>
              <legend>Checks for {task.id}</legend>
              {ids.map((id) => (
                <Choice
                  key={id}
                  checked={task.operations.includes(id)}
                  change={(yes) =>
                    patch({
                      operations: yes
                        ? [...task.operations, id]
                        : task.operations.filter((x) => x !== id),
                    })
                  }
                >
                  {id}
                </Choice>
              ))}
            </fieldset>
            {tasks.length > 1 && (
              <fieldset>
                <legend>Requires</legend>
                {tasks
                  .filter((t) => t !== task)
                  .map((other) => (
                    <Choice
                      key={other.id}
                      checked={task.requires?.includes(other.id) ?? false}
                      change={(yes) =>
                        patch({
                          requires: yes
                            ? [...(task.requires ?? []), other.id]
                            : (task.requires ?? []).filter(
                                (x) => x !== other.id,
                              ),
                        })
                      }
                    >
                      {other.id}
                    </Choice>
                  ))}
              </fieldset>
            )}
            <Button
              variant="ghost"
              onClick={() =>
                update({
                  tasks: tasks
                    .filter((t) => t !== task)
                    .map((t) => ({
                      ...t,
                      requires: t.requires?.filter((id) => id !== task.id),
                    })),
                })
              }
            >
              Remove task
            </Button>
          </details>
        );
      })}
      <Button variant="outline" disabled={tasks.length >= 64} onClick={append}>
        Add author task
      </Button>
    </>
  );
}

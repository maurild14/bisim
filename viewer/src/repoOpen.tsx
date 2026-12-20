import { useState } from "react";
import { ArrowRight, FolderOpen, GitBranch, X } from "lucide-react";
import { Button, IconButton, Selector } from "./ui";
import { Input, Modal, Busy, Alert } from "./parts";
import { api, go, useAction } from "./api";

type Source = { url: string; handle?: string; ref: string; component: string };
const empty: Source = { url: "", ref: "", component: "" };
const value = (input: Source) => input.handle || input.url.trim();
export function Field({
  label,
  text,
  update,
  hint,
  required,
  suggestions,
}: {
  label: string;
  text: string;
  update: (text: string) => void;
  hint?: string;
  required?: boolean;
  suggestions?: string[];
}) {
  return (
    <label>
      {label}
      <Input
        value={text}
        onChange={(e) => update(e.target.value)}
        placeholder={hint}
        required={required}
        list={suggestions ? "target-languages" : undefined}
      />
      {suggestions && (
        <datalist id="target-languages">
          {suggestions.map((language) => (
            <option value={language} key={language} />
          ))}
        </datalist>
      )}
    </label>
  );
}
function Pick({
  side,
  item,
  change,
  choose,
}: {
  side: "Source" | "Target";
  item: Source;
  change: (item: Source) => void;
  choose: () => void;
}) {
  const name = side.toLowerCase();
  return (
    <section className="repo-pick">
      <h2>
        <GitBranch />
        {side}
      </h2>
      {item.handle ? (
        <div className="repo-line">
          <span>Local folder selected</span>
          <IconButton
            label={"Clear " + name + " folder"}
            type="button"
            onClick={() => change(empty)}
          >
            <X />
          </IconButton>
        </div>
      ) : (
        <Field
          label={side + " GitHub URL"}
          text={item.url}
          hint="https://github.com/owner/project"
          update={(url) => change({ ...item, url })}
        />
      )}
      <Button type="button" variant="outline" onClick={choose}>
        <FolderOpen />
        Choose {name} folder
      </Button>
      <details>
        <summary>Revision and subproject</summary>
        <Field
          label={side + " revision"}
          text={item.ref}
          hint={item.handle ? "Working tree" : "Default branch"}
          update={(ref) => change({ ...item, ref })}
        />
        <Field
          label={side + " subproject"}
          text={item.component}
          hint="Repository root"
          update={(component) => change({ ...item, component })}
        />
      </details>
    </section>
  );
}

export function OpenWorkspace() {
  const [mode, setMode] = useState<"Compare" | "Migrate">("Compare");
  const [source, setSource] = useState(empty);
  const [target, setTarget] = useState(empty);
  const [partial, setPartial] = useState(false);
  const [compareTransfer, setCompareTransfer] = useState(false);
  const [settings, setSettings] = useState({
    language: "",
    framework: "",
    runtime: "",
    platform: "",
    store: "",
    data: "retain",
  });
  const [preview, setPreview] = useState(false);
  const { busy, error, perform, clear } = useAction();
  const compare = mode === "Compare";
  const dest = compare || partial ? target : empty;
  const remote = !!(source.url || dest.url);
  const pick = (item: Source, change: (item: Source) => void) =>
    perform(async () => {
      const { handle } = await api<{ handle: string | null }>("repo", {
        action: "folder",
      });
      if (handle) change({ ...item, url: "", handle, ref: "" });
    });
  const setting = (
    key: keyof typeof settings,
    label: string,
    required = false,
  ) => (
    <Field
      label={label}
      text={settings[key]}
      required={required}
      suggestions={
        key === "language"
          ? [
              "TypeScript",
              "JavaScript",
              "Python",
              "Go",
              "Rust",
              "C",
              "C++",
              "C#",
              "Java",
              "Kotlin",
              "PHP",
              "Ruby",
              "Swift",
              "Dart",
            ]
          : undefined
      }
      update={(text) => setSettings({ ...settings, [key]: text })}
    />
  );
  const open = (fetch: boolean) =>
    perform(async () => {
      const response = await api<{
        id: string | null;
        reason: string;
        next: string;
      }>("repo", {
        action: "open",
        mode: mode.toLowerCase(),
        source: value(source),
        source_ref: source.ref,
        source_component: source.component,
        target: value(dest),
        target_ref: dest.ref,
        target_component: dest.component,
        fetch,
        ...(compare
          ? compareTransfer
            ? { data: "move", store: "postgres" }
            : {}
          : settings),
      });
      if (response.id) go("repo/" + response.id);
      else if (response.reason === "fetch_required" && !fetch) setPreview(true);
      else
        throw new Error(
          response.reason.replaceAll("_", " ") + " · " + response.next,
        );
    });
  return (
    <main className="repo repo-open">
      <div className="repo-intro">
        <Selector
          options={["Compare", "Migrate"] as const}
          label="Workflow"
          value={mode}
          change={(v) => {
            clear();
            setMode(v);
          }}
        />
        <h1>{compare ? "Compare repositories" : "Plan a migration"}</h1>
        <p className="dim">
          Inspect a private copy. No project code runs during intake.
        </p>
      </div>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void open(false);
        }}
      >
        <fieldset disabled={busy}>
          <div className="repo-columns">
            <Pick
              side="Source"
              item={source}
              change={setSource}
              choose={() => pick(source, setSource)}
            />
            {compare ? (
              <Pick
                side="Target"
                item={target}
                change={setTarget}
                choose={() => pick(target, setTarget)}
              />
            ) : (
              <section className="repo-pick">
                <h2>Destination</h2>
                <label>
                  Starting point
                  <select
                    value={partial ? "partial" : "blank"}
                    onChange={(e) => setPartial(e.target.value === "partial")}
                  >
                    <option value="blank">Empty destination</option>
                    <option value="partial">Existing partial rewrite</option>
                  </select>
                </label>
                {settings.data !== "only" &&
                  setting("language", "Target language", true)}
                <details>
                  <summary>Runtime and data</summary>
                  <label>
                    Data mode
                    <select
                      value={settings.data}
                      onChange={(e) =>
                        setSettings({ ...settings, data: e.target.value })
                      }
                    >
                      <option value="retain">Retain current data store</option>
                      <option value="move">Move application and data</option>
                      <option value="only">Data only</option>
                    </select>
                  </label>
                  {setting("framework", "Framework")}
                  {setting("runtime", "Runtime")}
                  {setting("platform", "Platform")}
                  {setting("store", "Target store")}
                </details>
              </section>
            )}
          </div>
          {compare && (
            <label className="repo-check">
              <input
                type="checkbox"
                checked={compareTransfer}
                onChange={(event) => setCompareTransfer(event.target.checked)}
              />
              Check the target with seeded and migrated PostgreSQL data
            </label>
          )}
          {!compare && partial && (
            <Pick
              side="Target"
              item={target}
              change={setTarget}
              choose={() => pick(target, setTarget)}
            />
          )}
          <Button
            size="large"
            disabled={!value(source) || ((compare || partial) && !value(dest))}
          >
            {remote
              ? "Preview access"
              : compare || partial
                ? "Inspect repositories"
                : "Inspect source"}
            <ArrowRight />
          </Button>
          <Busy active={busy} />
        </fieldset>
      </form>
      {!preview && <Alert text={error} />}
      {preview && (
        <Modal
          title="Allow GitHub access?"
          description="GitHub will receive the repository names and revisions below. Bisim downloads public snapshots without credentials. Local files stay on this machine."
          close={() => setPreview(false)}
        >
          {[source, dest]
            .filter((x) => x.url)
            .map((x, i) => (
              <p key={i}>
                <code>
                  {x.url} · {x.ref || "default branch"}
                </code>
              </p>
            ))}
          <Alert text={error} />
          <div className="repo-actions">
            <Button
              variant="outline"
              disabled={busy}
              onClick={() => setPreview(false)}
            >
              Back
            </Button>
            <Button disabled={busy} onClick={() => open(true)}>
              Fetch and inspect
            </Button>
            <Busy active={busy} />
          </div>
        </Modal>
      )}
    </main>
  );
}

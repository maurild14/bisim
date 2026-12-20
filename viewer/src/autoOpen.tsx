import { useEffect, useRef, useState } from "react";
import { ArrowRight, FolderOpen, X } from "lucide-react";
import { api, go, hosted, useAction } from "./api";
import { auto, name, start, type Job } from "./auto";
import { AgentSettings, useCatalog } from "./autoSettings";
import { Input, Busy, Alert, Choice } from "./parts";
import { Button, IconButton, Selector } from "./ui";

type Source = { url: string; handle?: string };
const github =
  /^https:\/\/github\.com\/[\w.-]+\/[\w.-]+(?:\/(?:tree|commit)\/[^?#\s\\]+)?\/?$/i;
type Preview = Job["inventory"] | { error: string } | undefined;

// Passive public lookup: no code runs, nothing installs, no model is called.
// Only the latest stable URL may update the preview; older answers are dropped.
function usePreview(url: string, enabled: boolean): Preview {
  const [preview, set] = useState<Preview>();
  const latest = useRef(0);
  useEffect(() => {
    const ticket = ++latest.current;
    set(undefined);
    if (!enabled || !github.test(url)) return;
    const current = () => ticket === latest.current;
    const timer = window.setTimeout(async () => {
      try {
        let job = await start({
          mode: "inspect",
          source: url,
          language: "",
          settings: {},
          export: false,
        });
        for (let i = 0; i < 20 && current() && !job.inventory; i++) {
          if (!["queued", "running"].includes(job.state)) break;
          await new Promise((r) => setTimeout(r, 500));
          job = await auto<Job>("status", { id: job.id });
        }
        if (current())
          set(job.inventory ?? { error: job.reason || name(job.state) });
      } catch (err) {
        if (current()) set({ error: (err as Error).message });
      }
    }, 500);
    return () => window.clearTimeout(timer);
  }, [url, enabled]);
  return preview;
}

function draft(side: string): Source {
  return { url: sessionStorage.getItem("auto." + side) ?? "" };
}
function RepositoryField({
  side,
  source,
  change,
  folders,
}: {
  side: string;
  source: Source;
  change: (source: Source) => void;
  folders: boolean;
}) {
  const { perform, busy, error } = useAction();
  return (
    <div>
      {source.handle ? (
        <div className="repo-line">
          <span>{side} folder selected</span>
          <IconButton
            label={"Clear " + side.toLowerCase() + " folder"}
            type="button"
            onClick={() => change({ url: "" })}
          >
            <X />
          </IconButton>
        </div>
      ) : (
        <label>
          {side} GitHub URL
          <Input
            type="url"
            name={side}
            value={source.url}
            required
            autoComplete="off"
            placeholder="https://github.com/owner/project"
            onChange={(e) => {
              const url = e.target.value;
              e.target.setCustomValidity(
                github.test(url)
                  ? ""
                  : "Enter a public GitHub project, commit or subtree URL without credentials or query parameters.",
              );
              sessionStorage.setItem(
                "auto." + side,
                github.test(url) ? url : "",
              );
              change({ url });
            }}
          />
        </label>
      )}
      {!hosted && folders && !source.handle && (
        <Button
          variant="outline"
          type="button"
          disabled={busy}
          onClick={() =>
            perform(async () => {
              const { handle } = await api<{ handle?: string }>("repo", {
                action: "folder",
              });
              if (handle) {
                sessionStorage.removeItem("auto." + side);
                change({ url: "", handle });
              }
            })
          }
        >
          <FolderOpen />
          Choose {side.toLowerCase()} folder
        </Button>
      )}
      <Alert text={error} />
    </div>
  );
}

export function AutoOpen() {
  const [mode, setMode] = useState<"Migrate" | "Compare">("Migrate");
  const [source, from] = useState(() => draft("Source"));
  const [target, to] = useState(() => draft("Target"));
  const [language, select] = useState(
    () => sessionStorage.getItem("auto.language") || "",
  );
  const { busy, error, perform, clear } = useAction();
  const [lookup, setLookup] = useState(
    () => localStorage.getItem("auto.lookup") !== "off",
  );
  const preview = usePreview(source.handle ? "" : source.url.trim(), lookup);
  const controls = useCatalog();
  const { catalog, available, ready, grant } = controls;
  const languages = catalog?.languages ?? [];
  const compare = mode === "Compare";
  const inspect = !compare && !available;
  const local = !!(source.handle || target.handle);
  const disabled =
    !catalog ||
    (compare
      ? !catalog.online || !catalog.enabled
      : available
        ? !ready
        : controls.busy || !!controls.error);
  const value = languages.find((l) =>
    [l.toLowerCase(), name(l).toLowerCase()].includes(
      language.trim().toLowerCase(),
    ),
  );
  useEffect(() => {
    if (value) sessionStorage.setItem("auto.language", name(value));
  }, [value]);

  return (
    <main className="repo auto-open">
      <div className="repo-intro">
        <Selector
          options={["Migrate", "Compare"] as const}
          label="Workflow"
          value={mode}
          change={(v) => {
            clear();
            setMode(v);
            if (v === "Migrate" && local) {
              if (source.handle) from({ url: "" });
              if (target.handle) to({ url: "" });
            }
          }}
        />
        <h1>{compare ? "Compare repositories" : "Migrate a repository"}</h1>
      </div>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (disabled || busy) return;
          void perform(async () => {
            if (!compare && !value)
              throw new Error("Choose a registered destination language.");
            const job = await start({
              mode: compare ? "compare" : inspect ? "inspect" : "migrate",
              source: source.handle || source.url.trim(),
              ...(compare
                ? { target: target.handle || target.url.trim(), local }
                : {}),
              language: compare ? "" : value,
              ...(compare || inspect ? { settings: {}, export: false } : grant),
              ...(!compare &&
              !inspect &&
              preview &&
              "profile" in preview &&
              preview.profile
                ? { profile: preview.profile }
                : {}),
            });
            go("repo/job/" + job.id);
          });
        }}
      >
        <fieldset disabled={busy}>
          <div className={compare ? "repo-columns" : "auto-fields"}>
            <RepositoryField
              side="Source"
              source={source}
              change={from}
              folders={compare}
            />
            {compare ? (
              <RepositoryField
                side="Target"
                source={target}
                change={to}
                folders
              />
            ) : (
              <label>
                Destination language
                <Input
                  list="language-choices"
                  value={language}
                  required
                  name="language"
                  autoComplete="off"
                  placeholder="Search languages"
                  onChange={(e) => {
                    select(e.target.value);
                    e.target.setCustomValidity("");
                  }}
                  ref={(input) => {
                    input?.setCustomValidity(
                      language && !value
                        ? "Choose a destination from the list."
                        : "",
                    );
                  }}
                />
                <datalist id="language-choices">
                  {languages.map((l) => (
                    <option key={l} value={name(l)} />
                  ))}
                </datalist>
              </label>
            )}
          </div>
          <Choice
            checked={lookup}
            change={(on) => {
              localStorage.setItem("auto.lookup", on ? "on" : "off");
              setLookup(on);
            }}
          >
            Inspect public URLs automatically. Bisim reads GitHub metadata after
            you stop typing and never runs the code.
          </Choice>
          {preview && (
            <p role="status" className="dim">
              {"error" in preview
                ? preview.error
                : [
                    preview.revision?.slice(0, 12),
                    preview.components +
                      (preview.components === 1 ? " component" : " components"),
                    preview.languages.map(name).join(", "),
                    preview.profile ? name(preview.profile) + " profile" : "",
                    preview.omitted ? preview.omitted + " omitted" : "",
                    ...(preview.gaps ?? []).map(name),
                  ]
                    .filter(Boolean)
                    .join(" · ")}
            </p>
          )}
          {hosted && !inspect && (
            <p className="dim">
              Use the exact GitHub commit {compare ? "URLs" : "URL"} approved on
              this runner.
            </p>
          )}
          {compare ? (
            <>
              <div className="auto-consent">
                <p>{catalog?.location} · Read-only comparison</p>
                <p>
                  {source.handle && target.handle
                    ? "Bisim inspects private copies."
                    : "Bisim fetches public snapshots from GitHub."}{" "}
                  It runs isolated checks without AI. Originals stay untouched.
                </p>
                {catalog && !catalog.online && (
                  <p>Runner offline. Reconnect to compare.</p>
                )}
                {catalog && !catalog.enabled && (
                  <p>
                    Automatic comparisons are disabled. Use guided mode on a
                    local runner.
                  </p>
                )}
              </div>
              {(!catalog?.online || controls.error) && (
                <Button
                  variant="outline"
                  type="button"
                  disabled={controls.busy}
                  onClick={() => controls.refresh()}
                >
                  Refresh connections
                </Button>
              )}
              <Alert text={controls.error} />
            </>
          ) : (
            <AgentSettings options={controls} />
          )}
          <Alert text={error} />
          <div className="auto-start">
            <Button size="large" type="submit" disabled={disabled}>
              {inspect && catalog ? "Inspect repository" : mode}
              <ArrowRight />
            </Button>
            <Busy active={busy} />
            {!hosted && (
              <Button
                variant="muted"
                type="button"
                onClick={() => go("repo/guided")}
              >
                Guided mode
              </Button>
            )}
          </div>
        </fieldset>
      </form>
    </main>
  );
}

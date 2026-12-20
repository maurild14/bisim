import { useEffect, useState, useRef } from "react";
import {
  ArrowRight,
  Boxes,
  Check,
  Database,
  FolderOpen,
  Workflow,
  GitCommitHorizontal,
  GitPullRequestArrow,
  FileCode2,
  DatabaseBackup,
  TriangleAlert,
} from "lucide-react";
import { api, go, useAction, type Pins, type Summary } from "./api";
import {
  flows,
  sides,
  names,
  title,
  type Flow,
  type Side,
  type Source,
} from "./model";
import { Button } from "./ui";
import { Input, Choice, Line, Busy, Alert } from "./parts";
export function Project({
  project,
  pins,
  pinned,
}: {
  project?: string;
  pins: Pins | null;
  pinned: (p: Pins) => void;
}) {
  const [refs, setRefs] = useState(
    pins ?? { reference: "4968138", candidate: "1c9ef49" },
  );
  const [selected, choose] = useState<Flow[]>([...flows]);
  const [missing, omit] = useState<Side[]>([]);
  const [preview, show] = useState<Record<Side, Source>>();
  const [problem, fail] = useState("");
  const [folderStatus, notify] = useState("");
  const request = useRef(crypto.randomUUID());
  const { error, busy, perform, clear } = useAction();
  useEffect(() => {
    show(undefined);
    fail("");
    clear();
    request.current = crypto.randomUUID();
    if (!selected.length) return;
    let current = true;
    const timer = setTimeout(() => {
      api<Record<Side, Source>>("preview", {
        ...refs,
        flows: selected,
        missing,
      }).then(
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
  }, [refs, selected, missing]);
  const resolved = preview
    ? {
        reference: preview.reference.revision,
        candidate: preview.candidate.revision,
      }
    : null;
  const saved = !!resolved && sides.every((s) => resolved[s] === pins?.[s]);
  function chooseFolder() {
    perform(async () => {
      notify("Choose a local folder");
      try {
        const { opened } = await api<{ opened: boolean }>("folder");
        notify(opened ? "Project opened in a new tab." : "");
      } catch (e) {
        notify("");
        throw e;
      }
    });
  }
  function submit(pin = false) {
    if (!resolved) return;
    perform(async () => {
      const input = { ...resolved, flows: selected, missing };
      if (pin) {
        await api("pin", input);
        pinned(resolved);
        return;
      }
      const result = await api<Summary>("start", {
        ...input,
        request: request.current,
      });
      go("run/" + result.id);
    });
  }
  return (
    <main className="form project">
      <h1>Compare revisions</h1>
      <div className="folder">
        <FolderOpen />
        <span>{project || "Current project"}</span>
        <Button
          variant="ghost"
          aria-label="Choose folder"
          disabled={busy}
          onClick={chooseFolder}
        >
          Choose folder
        </Button>
      </div>
      {folderStatus && (
        <p role="status" className="hint">
          {folderStatus}
        </p>
      )}
      <fieldset disabled={busy}>
        <Revisions {...{ refs, setRefs, missing, omit, preview }} />
        <Line />
        {flows.map((f) => (
          <Choice
            key={f}
            checked={selected.includes(f)}
            change={(on) =>
              choose(on ? [...selected, f] : selected.filter((x) => x !== f))
            }
          >
            {title(f)} checkout
          </Choice>
        ))}
      </fieldset>
      <p className="hint">
        {missing.length
          ? "Total unverified without both readers."
          : !selected.length
            ? "Choose a flow."
            : "Local Git · Two clean reference runs"}
      </p>
      <Alert text={error || problem} />
      <div className="actions">
        <Button
          variant="ghost"
          disabled={busy || !preview || !!missing.length || saved}
          onClick={() => submit(true)}
        >
          {saved ? (
            <>
              <Check />
              Pinned
            </>
          ) : (
            "Pin for agents"
          )}
        </Button>
        <Button disabled={busy || !preview} onClick={() => submit()}>
          <Busy active={busy} />
          Run comparison <ArrowRight />
        </Button>
      </div>
      <Button
        className="plan-link"
        variant="muted"
        onClick={() => go("migration")}
      >
        <GitPullRequestArrow /> Plan migration
      </Button>
      <Button
        className="plan-link"
        variant="muted"
        onClick={() => go("application")}
      >
        <FileCode2 /> Delegate application
      </Button>
      <Button
        className="plan-link"
        variant="muted"
        onClick={() => go("transfer")}
      >
        <DatabaseBackup /> Rehearse transfer
      </Button>
      <Button variant="ghost" onClick={() => go("rehearsal")}>
        <Boxes /> Inspect project
      </Button>
      <Button variant="ghost" onClick={() => go("discovery")}>
        <Workflow /> Discover flows
      </Button>
      <Button variant="ghost" onClick={() => go("data")}>
        <Database /> Compare databases
      </Button>
    </main>
  );
}

export function Revisions({
  refs,
  setRefs,
  missing,
  omit,
  preview,
}: {
  refs: Pins;
  setRefs: (pins: Pins) => void;
  missing: Side[];
  omit: (s: Side[]) => void;
  preview?: Record<Side, Source>;
}) {
  return (
    <div className="sources">
      {sides.map((s, i) => (
        <div key={s}>
          <label>
            {names[i]}
            <div className="ref-input">
              <GitCommitHorizontal />
              <Input
                value={refs[s]}
                aria-label={names[i] + " revision"}
                maxLength={200}
                onChange={(e) => setRefs({ ...refs, [s]: e.target.value })}
              />
            </div>
          </label>
          <button
            className="reader"
            type="button"
            aria-label={names[i] + " order reader"}
            aria-pressed={!missing.includes(s)}
            onClick={() =>
              omit(
                missing.includes(s)
                  ? missing.filter((x) => x !== s)
                  : [...missing, s],
              )
            }
          >
            {missing.includes(s) ? (
              <>
                <TriangleAlert />
                Reader off
              </>
            ) : (
              <>
                <Database />
                {preview
                  ? title(preview[s].router) + " · SQLite"
                  : "Order reader"}
              </>
            )}
          </button>
        </div>
      ))}
    </div>
  );
}

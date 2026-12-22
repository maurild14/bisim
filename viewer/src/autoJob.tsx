import { useEffect, useRef, useState } from "react";
import { Download, Square } from "lucide-react";
import { Alert, Busy } from "./parts";
import { Button } from "./ui";
import { AccessDenied, go, useAction } from "./api";
import { auto, name, type Job } from "./auto";
import { AgentSettings, useCatalog } from "./autoSettings";
import { RecordDetails, pretty } from "./repoEditor";

function save(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.download = filename;
  link.href = url;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 5000);
}
const active = (job: Job) => job.state === "running" || job.state === "queued";
const duration = (seconds: number) =>
  Math.floor(seconds / 60) + "m " + Math.floor(seconds % 60) + "s";

// Added cases create a new revision. Earlier rows and failures are kept.
function AddCase({ job, onJob }: { job: Job; onJob: (job: Job) => void }) {
  const [args, setArgs] = useState('["example"]');
  const { perform, busy, error } = useAction();
  return (
    <details>
      <summary>Add a case</summary>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void perform(async () => {
            let parsed: unknown;
            try {
              parsed = JSON.parse(args);
            } catch {
              throw new Error("Enter the call arguments as a JSON list.");
            }
            onJob(
              await auto<Job>("cases", {
                id: job.id,
                revision: job.revision,
                cases: [{ args: parsed }],
              }),
            );
          });
        }}
      >
        <fieldset disabled={busy}>
          <label>
            Arguments (JSON list)
            <textarea
              value={args}
              rows={2}
              spellCheck={false}
              onChange={(e) => setArgs(e.target.value)}
            />
          </label>
          <Button variant="outline" type="submit">
            Check case
          </Button>
          <Busy active={busy} />
        </fieldset>
      </form>
      <Alert text={error} />
    </details>
  );
}

function Repair({ job, onJob }: { job: Job; onJob: (job: Job) => void }) {
  const controls = useCatalog();
  const { perform, busy, error } = useAction();
  return (
    <fieldset disabled={busy}>
      <AgentSettings options={controls} />
      <Button
        disabled={!controls.ready}
        onClick={() =>
          perform(async () => {
            onJob(
              await auto<Job>("repair", {
                id: job.id,
                revision: job.revision,
                ...controls.grant,
              }),
            );
          })
        }
      >
        Repair with AI
      </Button>
      <Alert text={error} />
    </fieldset>
  );
}

function Evidence({ job }: { job: Job }) {
  const inventory = job.inventory;
  const counts = Object.entries(job.counts ?? {});
  const install = job.install || job.receipt?.install;
  return (
    <>
      {inventory && (
        <section>
          <h2>Inventory</h2>
          <p>
            {inventory.languages.map(name).join(", ")} · {inventory.files} files
            · {inventory.components} components · {inventory.omitted} omitted
          </p>
          {inventory.gaps?.map((gap, i) => (
            <p key={i}>{name(gap)}</p>
          ))}
          <RecordDetails label="Components and operations" value={inventory} />
        </section>
      )}
      {job.counts && (
        <section>
          <h2>Checks</h2>
          <dl className="auto-counts">
            {counts.map(
              ([key, n]) =>
                typeof n === "number" && (
                  <div key={key}>
                    <dt>{name(key)}</dt>
                    <dd>{n}</dd>
                  </div>
                ),
            )}
          </dl>
          {counts.map(
            ([key, breakdown]) =>
              typeof breakdown !== "number" && (
                <RecordDetails key={key} label={name(key)} value={breakdown} />
              ),
          )}
        </section>
      )}
      {!!job.gaps?.length && (
        <section>
          <h2>Unverified</h2>
          <ul>
            {job.gaps.map((g, i) => (
              <li key={i}>{g}</li>
            ))}
          </ul>
        </section>
      )}
      {install && (
        <section>
          <h2>Installation</h2>
          <pre tabIndex={0}>{install}</pre>
        </section>
      )}
      {!!job.attempts.length && (
        <section>
          <h2>Agent starts</h2>
          {job.attempts.map((a, i) => (
            <details key={i}>
              <summary>
                {i + 1} · {name(a.role)} · {name(a.provider)} ·{" "}
                {a.observed?.model || "Unreported"} ·{" "}
                {a.observed?.effort || "Unreported"}
              </summary>
              {(["requested", "resolved", "observed"] as const).map((key) => (
                <p key={key}>
                  {name(key)} · {a[key]?.model || "Unreported"} ·{" "}
                  {a[key]?.effort || "Unreported"}
                </p>
              ))}
              <pre tabIndex={0}>{pretty(a)}</pre>
            </details>
          ))}
        </section>
      )}
      <RecordDetails label="Candidate changes" value={job.changes} />
      <RecordDetails label="Earlier differences" value={job.prior_findings} />
      <RecordDetails label="Verification receipt" value={job.receipt} />
    </>
  );
}
export function AutoJob({ id }: { id: string }) {
  const [job, set] = useState<Job>();
  const [stale, fail] = useState("");
  const [now, tick] = useState(Date.now());
  const [wake, refresh] = useState(0);
  const title = useRef<HTMLHeadingElement>(null);
  const { perform, error, busy } = useAction();
  function receive(next: Job) {
    if (next.id !== id) {
      go("repo/job/" + next.id);
      return;
    }
    set((old) => (!old || old.revision <= next.revision ? next : old));
    fail("");
  }
  useEffect(() => {
    let live = true,
      timer: number;
    async function poll() {
      let wait = 2500;
      try {
        const next = await auto<Job>("status", { id });
        if (!live) return;
        receive(next);
        wait = active(next) ? 1200 : 15000;
      } catch (err) {
        if (!live) return;
        if (err instanceof AccessDenied) {
          set(undefined);
          fail(err.message);
          return;
        }
        fail((err as Error).message + " · Retrying");
      }
      timer = window.setTimeout(poll, wait);
    }
    void poll();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [id, wake]);
  const running = job && active(job);
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => tick(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [running]);
  useEffect(() => {
    if (document.activeElement === document.body) title.current?.focus();
  }, [job?.state]);
  if (!job)
    return (
      <main>
        <p role="status">{stale || "Opening job"}</p>
      </main>
    );
  const operation = running ? job.operation : name(job.state);
  const first = job.findings?.[0];
  const identity = { id, revision: job.revision };
  const blocked = busy || !!stale;
  const updated = (next: Job) => {
    receive(next);
    if (active(next)) refresh((n) => n + 1);
  };
  const action = (kind: "stop" | "resume") =>
    perform(async () =>
      updated(
        await auto<Job>(kind, {
          ...identity,
          // Resuming accepts the detected profile and its displayed budget.
          ...(kind === "resume" && job.detected_profile
            ? { profile: job.detected_profile }
            : {}),
        }),
      ),
    );
  const download = () =>
    perform(async () => {
      try {
        const { zip } = await auto<{ zip: string }>("download", identity);
        const bytes = Uint8Array.from(atob(zip), (c) => c.charCodeAt(0));
        const hash = new Uint8Array(
          await crypto.subtle.digest("SHA-256", bytes),
        );
        const digest = Array.from(hash, (b) =>
          b.toString(16).padStart(2, "0"),
        ).join("");
        if (job.receipt?.revoked || job.receipt?.artifact_digest !== digest)
          throw new Error(
            "Archive did not match the verification receipt. Download blocked.",
          );
        save(
          new Blob([bytes], { type: "application/zip" }),
          "bisim-verified.zip",
        );
      } catch (err) {
        receive(await auto<Job>("status", { id }));
        throw err;
      }
    });
  return (
    <main className="repo auto-result">
      <p className="dim">
        {name(job.mode)}
        {job.language ? " · " + name(job.language) : ""} · Revision{" "}
        {job.revision}
      </p>
      <h1 ref={title} tabIndex={-1}>
        {stale ? "Status unavailable" : operation}
      </h1>
      <span role="status" className="sr-only">
        {stale || operation}
      </span>
      {stale && (
        <p>
          {stale}. Last known state · {operation}
        </p>
      )}
      {job.reason && <p className="repo-gap">{job.reason}</p>}
      {first && (
        <section className="repo-finding">
          <h2>
            {first.operation} · {name(first.classification)}
          </h2>
          <p>Input</p>
          <pre tabIndex={0}>
            {first.args === null ? "Withheld" : pretty(first.args)}
          </pre>
          {first.classification !== "sealed" && (
            <div className="repo-columns">
              <div>
                Expected<pre tabIndex={0}>{pretty(first.expected)}</pre>
              </div>
              <div>
                Observed<pre tabIndex={0}>{pretty(first.observed)}</pre>
              </div>
            </div>
          )}
          <p>{first.action}</p>
          <p className="dim">Evidence · {first.evidence}</p>
          <RecordDetails label="Review differences" value={job.findings} />
        </section>
      )}
      <p className="dim">
        {job.starts} agent {job.starts === 1 ? "start" : "starts"}
        {job.interventions !== undefined && (
          <> · {job.interventions} manual actions</>
        )}
        {running && (
          <>
            {" "}
            {job.mode === "migrate" && (
              <>
                · {Math.max(0, (job.max_starts ?? 7) - job.starts)} starts
                remaining{" "}
              </>
            )}
            · {duration(Math.max(0, now / 1000 - job.started))} elapsed
            {job.expires && (
              <> · {duration(Math.max(0, job.expires - now / 1000))} left</>
            )}
          </>
        )}
      </p>
      {running && job.progress?.total && (
        <p>
          {job.progress.completed} of {job.progress.total} completed
        </p>
      )}
      <div className="repo-actions">
        {running ? (
          <Button
            disabled={blocked}
            variant="outline"
            onClick={() => action("stop")}
          >
            <Square />
            Stop
          </Button>
        ) : job.download &&
          job.state === "verified" &&
          !job.receipt?.revoked &&
          job.receipt?.artifact_digest ? (
          <Button disabled={blocked} onClick={download}>
            <Download />
            Download verified scope
          </Button>
        ) : job.resumable ? (
          <Button disabled={blocked} onClick={() => action("resume")}>
            {job.detected_profile
              ? "Use " + name(job.detected_profile) + " profile"
              : "Resume"}
          </Button>
        ) : (
          !job.repairable && (
            <Button onClick={() => go("repo/new")}>
              {job.state === "blocked"
                ? "Resolve blocker"
                : job.state === "inspected"
                  ? "Return to draft"
                  : "New job"}
            </Button>
          )
        )}
        <Button
          variant="ghost"
          disabled={blocked}
          onClick={() =>
            perform(async () => {
              const fresh = await auto<Job>("status", { id });
              receive(fresh);
              save(
                new Blob([pretty(fresh)], { type: "application/json" }),
                "bisim-report.json",
              );
            })
          }
        >
          <Download />
          Report JSON
        </Button>
        <Busy active={busy} />
      </div>
      <Alert text={error} />
      {job.repairable && !stale && <Repair job={job} onJob={updated} />}
      {job.profile === "typed-library" &&
        !stale &&
        ["matched", "difference", "verified", "blocked"].includes(
          job.state,
        ) && <AddCase job={job} onJob={updated} />}
      {job.events.length > 0 && (
        <section>
          <h2>Activity</h2>
          <ol className="auto-events">
            {job.events
              .slice(-5)
              .reverse()
              .map((e) => (
                <li key={e.seq}>
                  <code>{e.seq}</code> {e.message}
                </li>
              ))}
          </ol>
          {job.events.length > 5 && (
            <RecordDetails label="All events" value={job.events} />
          )}
        </section>
      )}
      <Evidence job={job} />
    </main>
  );
}

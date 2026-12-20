import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { Tooltip } from "radix-ui";
import { History as Clock, Plug, Plus } from "lucide-react";
import { Mark, Contours, useBackgroundMotion } from "./identity";
import { Home } from "./home";
import { Result } from "./report";
import { HistoryPanel } from "./history";
import { example, type Run } from "./model";
import { api, go, hosted, Offline, type History } from "./api";
import { Hosted } from "./hosted";
import { Button, IconButton } from "./ui";
import { Agents } from "./agents";
import { Project } from "./project";
import { Rehearsal } from "./rehearsal";
import { Discovery } from "./discovery";
import { DataRehearsal } from "./data";
import { Application } from "./application";
import { Transfer } from "./transfer";
import { Migration } from "./migration";
import { ProgressView } from "./progress";
import { Repository } from "./repository";

type Reading = { run: Run; events: { sequence: number; stage: string }[] };
function RunPage({
  id,
  flow,
  report = false,
}: {
  id: string;
  flow?: string;
  report?: boolean;
}) {
  const [run, setRun] = useState<Run | undefined>(
    id === "example" ? example : undefined,
  );
  const [error, fail] = useState("");
  const [stale, mark] = useState(false);
  useEffect(() => {
    if (id === "example") return;
    let current = true,
      after = 0,
      timer: number;
    const observe = async () => {
      try {
        const data = await api<Reading>("read", { id, after });
        if (!current) return;
        for (const e of data.events) {
          if (e.sequence !== after + 1)
            throw new Error("Progress unavailable.");
          after = e.sequence;
        }
        mark(false);
        setRun(data.run);
        if (data.run.exit_code !== null && data.events.length < 16) {
          timer = window.setTimeout(observe, 30000);
          return;
        }
      } catch (e) {
        if (!current) return;
        if (!(e instanceof Offline)) {
          fail((e as Error).message);
          return;
        }
        mark(true);
      }
      timer = window.setTimeout(observe, 850);
    };
    observe();
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [id]);
  if (error) return <Unavailable error={error} />;
  if (!run)
    return (
      <div role="status">
        {stale ? "Disconnected · Retrying" : "Opening run"}
      </div>
    );
  if (run.exit_code === null) return <ProgressView run={run} stale={stale} />;
  return (
    <>
      {stale && (
        <p role="status" className="stale">
          Disconnected · Last known result
        </p>
      )}
      <Result run={run} flow={flow} report={report} />
    </>
  );
}
function Unavailable({ error }: { error: string }) {
  return (
    <main className="form">
      <h1>Report unavailable</h1>
      <p className="notice">{error}</p>
      <Button onClick={() => go("home")}>Back to Bisim</Button>
    </main>
  );
}
function App() {
  const { animate, control } = useBackgroundMotion();
  const [route, setRoute] = useState(location.hash.slice(1));
  const [repositorySession] = useState(() => route.split("/")[0] === "repo");
  const [index, save] = useState<History>();
  const [agent, connect] = useState(false);
  const [search, show] = useState(false);
  useEffect(() => {
    function shortcut(e: KeyboardEvent) {
      if (
        (e.ctrlKey || e.metaKey) &&
        e.key.toLowerCase() === "k" &&
        !document.querySelector("[role=dialog]") &&
        index &&
        route !== "example" &&
        route !== "home"
      ) {
        e.preventDefault();
        show(true);
      }
    }
    document.addEventListener("keydown", shortcut);
    return () => document.removeEventListener("keydown", shortcut);
  }, [index, route]);
  const [error, fail] = useState("");
  useEffect(() => {
    const routeChanged = () => {
      setRoute(location.hash.slice(1));
      connect(false);
      show(false);
      fail("");
    };
    window.addEventListener("hashchange", routeChanged);
    return () => window.removeEventListener("hashchange", routeChanged);
  }, []);
  useEffect(() => {
    if (
      hosted ||
      route.split("/")[0] === "repo" ||
      route === "record" ||
      route === "home" ||
      route === "example" ||
      route === "report/example"
    )
      return;
    let current = true;
    api<History>("history").then(
      (info) => {
        if (!current) return;
        save(info);
        if (!route) {
          const latest = info.runs.find((run) => !run.repair);
          location.replace(
            latest
              ? (latest.migration ? "#migration/" : "#run/") + latest.id
              : "#home",
          );
        }
      },
      (e) => {
        if (current) fail(e.message);
      },
    );
    return () => {
      current = false;
    };
  }, [route]);
  if (hosted)
    return (
      <>
        <Contours animate={animate} />
        {control}
        <Hosted route={route} />
      </>
    );
  if (route.split("/")[0] === "repo")
    return (
      <>
        <Contours animate={animate} />
        {control}
        <Repository key={route} route={route} />
      </>
    );
  if (route === "record") return <Rehearsal readOnly />;
  if (route === "home")
    return (
      <>
        <Home
          animate={animate}
          open={() => go("project")}
          example={() => go("example")}
        />
        {control}
      </>
    );
  if (route === "example" || route === "report/example")
    return (
      <>
        <header>
          <button
            className="brand"
            onClick={() => go(repositorySession ? "repo/new" : "home")}
          >
            <Mark />
            Bisim
          </button>
        </header>
        <Contours animate={animate} />
        {control}
        <RunPage id="example" report={route.startsWith("report/")} />
      </>
    );
  if (error) return <Unavailable error={error} />;
  if (!index)
    return (
      <div className="skeleton" role="status" aria-label="Opening project" />
    );
  const [view, id, flow] = route.split("/");
  return (
    <>
      <Contours animate={animate} />
      {control}
      <header>
        <button className="brand" onClick={() => go("home")}>
          <Mark /> Bisim
        </button>
        <nav>
          <IconButton label="Run history" onClick={() => show(true)}>
            <Clock />
          </IconButton>
          <IconButton label="Integrations" onClick={() => connect(true)}>
            <Plug />
          </IconButton>
          <IconButton label="New comparison" onClick={() => go("project")}>
            <Plus />
          </IconButton>
        </nav>
      </header>
      {view === "rehearsal" ? (
        <Rehearsal />
      ) : view === "discovery" ? (
        <Discovery />
      ) : view === "data" ? (
        <DataRehearsal />
      ) : view === "application" ? (
        <Application />
      ) : view === "transfer" ? (
        <Transfer />
      ) : view === "migration" ? (
        <Migration key={id} link={id} project={index.project} />
      ) : view === "run" || view === "report" ? (
        <RunPage key={id} id={id} flow={flow} report={view === "report"} />
      ) : (
        <Project
          project={index.project}
          pins={index.pins}
          pinned={(pins) => save({ ...index, pins })}
        />
      )}
      {search && <HistoryPanel close={() => show(false)} />}
      {agent && <Agents close={() => connect(false)} />}
    </>
  );
}
createRoot(document.getElementById("root")!).render(
  <Tooltip.Provider delayDuration={500}>
    <App />
  </Tooltip.Provider>,
);

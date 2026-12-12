import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { Tooltip } from "radix-ui";
import { History as Clock, Plug, Plus } from "lucide-react";
import { Home } from "./home";
import { Compare } from "./compare";
import { example, type Run } from "./model";
import { api, go, Offline, type History } from "./api";
import { Button, IconButton } from "./ui";
import { Agents } from "./agents";
import { Project } from "./project";
import { ProgressView } from "./progress";

type Reading = { run: Run; events: { sequence: number; stage: string }[] };
function RunPage({ id, flow }: { id: string; flow?: string }) {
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
        if (data.run.exit_code !== null && data.events.length < 16) return;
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
  const cases = run.result?.cases ?? [];
  const item = flow
    ? cases.find((c) => c.flow === flow)
    : (cases.find((c) => c.first_difference) ?? cases[0]);
  if (!item) return <Unavailable error={run.stage} />;
  return (
    <Compare
      key={item.flow}
      run={run}
      item={item}
      evidence={() => {}}
      items={[["Back to Bisim", () => go("home")]]}
    />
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
  const [route, setRoute] = useState(location.hash.slice(1));
  const [index, save] = useState<History>();
  const [agent, connect] = useState(false);
  const [error, fail] = useState("");
  useEffect(() => {
    const routeChanged = () => {
      setRoute(location.hash.slice(1));
      connect(false);
    };
    window.addEventListener("hashchange", routeChanged);
    return () => window.removeEventListener("hashchange", routeChanged);
  }, []);
  useEffect(() => {
    if (route === "home" || route === "example") return;
    let current = true;
    api<History>("history").then(
      (info) => {
        if (!current) return;
        save(info);
        if (!route)
          location.replace(
            "#" + (info.runs.length ? "run/" + info.runs[0].id : "home"),
          );
      },
      (e) => {
        if (current) fail(e.message);
      },
    );
    return () => {
      current = false;
    };
  }, [route]);
  if (route === "home")
    return <Home open={() => go("project")} example={() => go("example")} />;
  if (route === "example") return <RunPage id="example" />;
  if (error) return <Unavailable error={error} />;
  if (!index)
    return (
      <div className="skeleton" role="status" aria-label="Opening project" />
    );
  const [view, id, flow] = route.split("/");
  return (
    <>
      <header>
        <button className="brand" onClick={() => go("home")}>
          Bisim
        </button>
        <nav>
          <IconButton label="Run history" onClick={() => go("history")}>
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
      {view === "run" ? (
        <RunPage key={id} id={id} flow={flow} />
      ) : (
        <Project
          pins={index.pins}
          pinned={(pins) => save({ ...index, pins })}
        />
      )}
      {agent && <Agents close={() => connect(false)} />}
    </>
  );
}
createRoot(document.getElementById("root")!).render(
  <Tooltip.Provider delayDuration={500}>
    <App />
  </Tooltip.Provider>,
);

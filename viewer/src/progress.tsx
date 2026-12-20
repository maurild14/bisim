import { CircleCheck, Dot, TriangleAlert, Square } from "lucide-react";
import { BorderBeam } from "border-beam";
import { api, useAction, useDelay, useMotion } from "./api";
import { title, flows, type Run } from "./model";
import { Button } from "./ui";
import { Bar, Busy, Alert } from "./parts";

export function ProgressView({ run, stale }: { run: Run; stale: boolean }) {
  const { perform, error, busy } = useAction();
  const active = run.exit_code === null && !stale && run.stage !== "cancelling";
  const motion = useMotion();
  const show = useDelay(active, 3100);
  const done = run.result?.cases ?? [];
  const [flow, stage] = run.stage.split(".");
  const descriptions: Record<string, string> = {
    repeat: "Checking stability",
    reference: "Running reference",
    candidate: "Running candidate",
    queued: "Queued",
    running: "Preparing",
    evaluating: "Evaluating",
    cancelling: "Cancelling",
  };
  return (
    <main className="form progress">
      <div className="live" role="status">
        <Busy active={active} />
        {stale
          ? "Disconnected · Last known progress"
          : (descriptions[stage ?? flow] ?? title(run.stage))}
      </div>
      <h1>
        {run.repair
          ? "Checking proposed patch"
          : run.plan.mode === "migration"
            ? "Checking migration"
            : "Comparing checkout"}
      </h1>
      <BorderBeam
        active={motion && show}
        theme="dark"
        colorVariant="ocean"
        size="line"
        strength={0.7}
        className="work"
      >
        <section>
          {(run.plan.mode === "migration" ? run.plan.flows : flows).map((f) => {
            const result = done.find((c) => c.flow === f);
            const omitted = !run.plan.flows.includes(f);
            return (
              <div key={f} className={"spread " + (omitted ? "dim" : "")}>
                <span>{title(f)}</span>
                <span>
                  {omitted
                    ? "Omitted"
                    : result?.verdict
                      ? title(result.verdict)
                      : f === flow
                        ? "In progress"
                        : "Waiting"}
                  {result?.verdict === "pass" ? (
                    <CircleCheck />
                  ) : result?.verdict === "regression" ? (
                    <TriangleAlert />
                  ) : (
                    <Dot />
                  )}
                </span>
              </div>
            );
          })}
          <Bar total={run.plan.flows.length} completed={done.length} />
        </section>
      </BorderBeam>
      {run.plan.mode !== "migration" && <code>{run.id.slice(0, 8)}</code>}
      <div className="actions">
        <Button
          variant="outline"
          disabled={!active || busy}
          onClick={() =>
            perform(async () => {
              await api("cancel", { id: run.id });
            })
          }
        >
          <Square />
          Cancel run
        </Button>
      </div>
      <Alert text={error} />
    </main>
  );
}

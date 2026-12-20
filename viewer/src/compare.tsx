import { useState } from "react";
import { ChevronLeft, ChevronRight, CircleCheck } from "lucide-react";
import { Button, IconButton, More, Selector } from "./ui";
import { go } from "./api";
import {
  firstStep,
  labels,
  money,
  names,
  repairLabel,
  shortRevision,
  sides,
  steps,
  title,
  type Case,
  type Evidence,
  type Run,
  type Side,
} from "./model";

function Screen({ data, step }: { data: Evidence | null; step: number }) {
  const frame = data?.trace?.find((f) => f.step === steps[step]);
  const value =
    step >= 4
      ? data?.confirmation
      : (frame?.total ?? (step === 3 ? data?.review : null));
  const missing =
    !data || (data.trace && !frame) || (!data.trace && value == null);
  return (
    <div className="screen">
      <span>
        {missing ? (
          "Step unavailable"
        ) : step >= 4 && value != null ? (
          <>
            <CircleCheck /> Order confirmed
          </>
        ) : (
          labels[step]
        )}
      </span>
      {!missing && value != null && <strong>{money(value)}</strong>}
    </div>
  );
}
function Value({
  data,
  side,
  step,
  item,
}: {
  data: Evidence | null;
  side: Side;
  step: number;
  item: Case;
}) {
  const diff = item.first_difference;
  const field =
    step < 4
      ? "review"
      : diff?.field === "review"
        ? "amount"
        : (diff?.field ?? "amount");
  const orders = data?.orders;
  const order = orders?.length === 1 ? orders[0] : null;
  const frame = data?.trace?.find((f) => f.step === steps[step]);
  const fields: Record<string, [string, string | number | null | undefined]> = {
    amount: ["Saved total", money(order?.amount)],
    count: ["Orders saved", orders?.length],
    review: [
      "On screen",
      money(frame?.total ?? (step === 3 ? data?.review : null)),
    ],
    confirmation: ["Confirmed total", money(data?.confirmation)],
    currency: [
      "Currency",
      order?.currency === false ? "Mismatch" : order?.currency,
    ],
    sku: ["Product", order?.sku === false ? "Mismatch" : order?.sku],
    quantity: ["Quantity", order?.quantity],
  };
  const [label, value] = fields[field];
  const mark =
    side === "candidate" && diff?.field === field && step === firstStep(item);
  return (
    <div className="stat">
      <span>{label}</span>
      <strong className={mark ? "mismatch" : ""}>
        {value == null || value === "Unverified"
          ? label === "Saved total"
            ? "Total unverified"
            : "Unverified"
          : value}
      </strong>
    </div>
  );
}
export function Compare({
  run,
  item,
  evidence,
  items,
}: {
  run: Run;
  item: Case;
  evidence: (step: number) => void;
  items: [string, () => void][];
}) {
  const [step, setStep] = useState(firstStep(item));
  const [side, setSide] = useState<(typeof names)[number]>("Reference");
  return (
    <main className="compare">
      <div className="sr-only" role="status">
        {title(item.verdict ?? "pending_review")}
      </div>
      <h1>{title(item.flow)} checkout</h1>
      {run.repair && <p className="notice">{repairLabel}</p>}
      {run.plan.mode === "migration" && (
        <Button variant="muted" onClick={() => go("migration/" + run.id)}>
          Migration review <ChevronRight />
        </Button>
      )}
      <div className="pair desktop">
        {sides.map((s, i) => (
          <section key={s}>
            <h2>
              {names[i]}
              <code>{shortRevision(run.plan[s])}</code>
            </h2>
            <Screen data={item.evidence[s]} step={step} />
          </section>
        ))}
      </div>
      <Selector
        className="mobile"
        label="Screen"
        options={names}
        value={side}
        change={setSide}
        panel={(v) => (
          <Screen
            step={step}
            data={item.evidence[v === "Reference" ? "reference" : "candidate"]}
          />
        )}
      />
      <div className="pair totals" aria-live="polite">
        {sides.map((s) => (
          <Value
            key={s}
            side={s}
            data={item.evidence[s]}
            step={step}
            item={item}
          />
        ))}
      </div>
      <div className="controls">
        <div className="stepper">
          <IconButton
            label="Previous step"
            disabled={!step}
            onClick={() => setStep(step - 1)}
          >
            <ChevronLeft />
          </IconButton>
          <span role="status">
            {labels[step]} <span className="dim">{step + 1} / 6</span>
          </span>
          <IconButton
            label="Next step"
            disabled={step === 5}
            onClick={() => setStep(step + 1)}
          >
            <ChevronRight />
          </IconButton>
        </div>
        <Button onClick={() => evidence(step)}>View evidence</Button>
        <More items={items} />
      </div>
      {!item.coverage.complete && (
        <p className="notice">Incomplete · {title(item.reason)}</p>
      )}
      {run.result?.coverage?.omitted.map((flow) => (
        <p key={flow} className="notice">
          {title(flow)} omitted
        </p>
      ))}
    </main>
  );
}

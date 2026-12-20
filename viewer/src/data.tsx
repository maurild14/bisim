import { useEffect, useRef, useState } from "react";
import { ArrowLeft, ArrowRight, Database } from "lucide-react";
import { api, go, useAction } from "./api";
import { Alert, Busy } from "./parts";
import { Button } from "./ui";

const scenarios = {
  swap: "Swapped borrowers",
  control: "Equivalent loans",
  dropped: "Missing event",
  duplicate: "Duplicate event",
  "missing-reader": "Unavailable reader",
  delayed: "Delayed settlement",
  "missing-cutoff": "Missing cutoff",
  "swap-gap": "Swapped borrowers and a gap",
};

type Mapping = {
  key: string[];
  cardinality: string;
  source: { table: string; fields: string[] };
  target: { table: string; fields: string[] };
  types: string[];
};
type Counts = {
  source_keys: number;
  target_keys: number;
  source_rows: number;
  target_rows: number;
  source_duplicates: number;
  target_duplicates: number;
  missing: number;
  additional: number;
  fields: number;
  relationships: number;
};
type Verdict = "pass" | "regression" | "inconclusive";
type Check = {
  checkpoint: "before" | "delta" | "after";
  store: string;
  claim?: "multiset" | "entities";
  verdict: Verdict;
  complete: boolean;
  reason: string;
  source_records: number | null;
  target_records: number | null;
  counts: Partial<Counts> & {
    invalid_source?: number;
    invalid_target?: number;
  };
  examples: {
    partition: number;
    ordinal: number;
    kind: string;
    field: number | null;
  }[];
  ledger: (Counts & {
    partition: number;
    source_read: boolean;
    target_read: boolean;
  })[];
  metrics: { partitions: number; duration_ms: number; spill_bytes: number };
};
export type DataRecord = {
  schema: "data/v1";
  case?: keyof typeof scenarios;
  verdict: Verdict;
  complete: boolean;
  reason: string;
  settlement_retries?: number;
  mapping?: Mapping;
  checks: Check[];
};
const labels = {
  pass: "Pass",
  regression: "Regression",
  inconclusive: "Inconclusive",
};
const describe = (code: string) => code.replaceAll("_", " ");

function MappingEditor({
  mapping,
  templates,
  update,
}: {
  mapping: Mapping;
  templates: Mapping[];
  update: (m: Mapping) => void;
}) {
  const side = mapping.cardinality === "N:1" ? "source" : "target";
  function changeType(index: number, rule: string) {
    const types = mapping.types.slice();
    types[index] = rule;
    update({ ...mapping, types });
  }
  return (
    <section className="lab-side">
      <h2>Business mapping</h2>
      <p>
        Match by <code>{mapping.key.join(" + ")}</code>.
      </p>
      <div className="data-rules">
        <label>
          Storage layout
          <select
            value={mapping.cardinality}
            onChange={(e) => {
              const next = templates.find(
                (t) => t.cardinality === e.target.value,
              );
              if (!next) return;
              const binding = next.cardinality === "N:1" ? "source" : "target";
              const fields = next[binding].fields.slice();
              fields[0] = mapping[side].fields[0];
              update({
                ...next,
                types: mapping.types,
                [binding]: { ...next[binding], fields },
              });
            }}
          >
            <option value="1:N">1:N · Loans → events</option>
            <option value="1:1">1:1 · Loans → documents</option>
            <option value="N:1">N:1 · Events → loans</option>
          </select>
        </label>
        <label>
          {side === "source" ? "Borrower comes from" : "Borrower maps to"}
          <select
            value={mapping[side].fields[0]}
            onChange={(e) => {
              const fields = mapping[side].fields.slice();
              fields[0] = e.target.value;
              update({ ...mapping, [side]: { ...mapping[side], fields } });
            }}
          >
            <option value="member">member</option>
            <option value="alternate_member">alternate_member</option>
          </select>
        </label>
        <label>
          Borrower comparison
          <select
            value={mapping.types[0]}
            onChange={(e) => changeType(0, e.target.value)}
          >
            <option value="text">Exact text</option>
            <option value="nfc">Unicode NFC</option>
          </select>
        </label>
        <label>
          {mapping.cardinality === "1:1"
            ? "Embedded history"
            : "History maps to events"}
          <select
            value={mapping.types[2]}
            onChange={(e) => changeType(2, e.target.value)}
          >
            <option value="multiset:text">Ignore order</option>
            <option value="ordered:text">By position</option>
          </select>
        </label>
      </div>
      <p>
        Both history rules count repeats. Fees must match charges to two decimal
        places.
      </p>
      <details>
        <summary>Reuse the initial state mapping</summary>
        <p>
          Download a one-store plan for the before checkpoint. Review it before
          supplying your own synthetic snapshots.
        </p>
        <Button
          variant="ghost"
          onClick={() => {
            const plan = {
              schema: "data-plan/v1",
              partitions: 100,
              cutoff: null,
              stores: [
                {
                  source: "sqlite",
                  target: "sqlite",
                  checks: { before: mapping },
                },
              ],
            };
            const link = document.createElement("a");
            link.download = "data-plan.json";
            link.href = URL.createObjectURL(
              new Blob([JSON.stringify(plan, null, 2)], {
                type: "application/json",
              }),
            );
            link.click();
            setTimeout(() => URL.revokeObjectURL(link.href), 1000);
          }}
        >
          Download plan
        </Button>
      </details>
    </section>
  );
}

function Totals({
  counts,
  check,
  multiset,
}: {
  counts: Check["counts"];
  check?: Check;
  multiset: boolean;
}) {
  const rows = [
    ...(check
      ? [["Stored records", check.source_records, check.target_records]]
      : []),
    ["Projected rows", counts.source_rows, counts.target_rows],
    ...(multiset
      ? []
      : [
          ["Distinct keys", counts.source_keys, counts.target_keys],
          ["Duplicates", counts.source_duplicates, counts.target_duplicates],
        ]),
    ...(check
      ? [["Invalid values", counts.invalid_source, counts.invalid_target]]
      : []),
  ];
  return (
    <table aria-label={check ? "Reader counts" : "Partition counts"}>
      <thead>
        <tr>
          <th>Measure</th>
          <th>Source</th>
          <th>Target</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(([name, source, target]) => (
          <tr key={name}>
            <th scope="row">{name}</th>
            <td>{source ?? "Unknown"}</td>
            <td>{target ?? "Unknown"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function differences(c: Partial<Counts>, multiset: boolean) {
  return [
    [c.missing, "missing"],
    [c.additional, "additional"],
    [c.relationships, c.relationships === 1 ? "relationship" : "relationships"],
    [c.fields, c.fields === 1 ? "field" : "fields"],
    [!multiset && c.source_duplicates, "repeated on source"],
    [!multiset && c.target_duplicates, "repeated on target"],
  ]
    .filter(([n]) => n)
    .map((parts) => parts.join(" "))
    .join(" · ");
}

function Evidence({ check }: { check: Check }) {
  const { ledger, metrics, examples } = check;
  const multiset = check.claim === "multiset";
  const counts = differences(check.counts, multiset);
  const [partition, select] = useState(
    examples[0]?.partition ?? ledger[0]?.partition,
  );
  const part = ledger.find((row) => row.partition === partition);
  return (
    <div className="data-evidence">
      {multiset && (
        <p>
          Multiset comparison only. Each occurrence counts. Row identity is
          unknown.
        </p>
      )}
      {counts && <strong>{counts}</strong>}
      {examples.length > 0 && (
        <ul aria-label="Difference examples">
          {examples.map((example, i) => (
            <li key={i}>
              Partition {example.partition} · #{example.ordinal} ·{" "}
              {describe(example.kind)}
              {example.field !== null &&
                " · " +
                  ((check.store === "loans" &&
                    ["borrower", "fee", "history"][example.field]) ||
                    "field " + (example.field + 1))}
            </li>
          ))}
        </ul>
      )}
      {check.source_records !== null || check.target_records !== null ? (
        <Totals counts={check.counts} check={check} multiset={multiset} />
      ) : (
        <p>Record counts unavailable.</p>
      )}
      {part && (
        <details>
          <summary>
            Partition ledger ·{" "}
            {ledger.filter((row) => row.source_read && row.target_read).length}{" "}
            of {metrics.partitions} read on both sides
          </summary>
          <label>
            Partition
            <select
              value={partition}
              onChange={(e) => select(Number(e.target.value))}
            >
              {ledger.map((row) => (
                <option key={row.partition} value={row.partition}>
                  {row.partition} ·{" "}
                  {differences(row, multiset) ||
                    (row.source_read && row.target_read
                      ? "Read"
                      : "Incomplete")}
                </option>
              ))}
            </select>
          </label>
          <p>
            Source {part.source_read ? "read" : "incomplete"} · Target{" "}
            {part.target_read ? "read" : "incomplete"}
          </p>
          {(part.source_read || part.target_read) && (
            <Totals counts={part} multiset={multiset} />
          )}
          <p>
            Entire check · {metrics.duration_ms} ms · {metrics.spill_bytes}{" "}
            bytes of scratch space
          </p>
        </details>
      )}
    </div>
  );
}

function finding(record: DataRecord, first?: Check) {
  if (record.verdict === "pass" && record.settlement_retries === 1)
    return "Both stores match after one settlement retry.";
  if (record.verdict === "pass")
    return "All projected records match within the checked scope.";
  if (record.verdict === "inconclusive")
    return (
      describe(record.reason) + ". Restore the missing evidence and run again."
    );
  if (first?.store === "loans") {
    const count = first.counts.relationships;
    if (count)
      return count === 1
        ? "One loan points to a different borrower."
        : count + " loans point to different borrowers.";
    if (first.examples.some((e) => e.field === 2))
      return "The event history differs from the source loan.";
  }
  return "Inspect the first difference and the mapping for this checkpoint.";
}

export function DataResult({ record }: { record: DataRecord }) {
  const { checks, verdict, mapping } = record;
  const first = checks.find((c) => c.verdict === verdict);
  return (
    <>
      <p className="lab-meta">
        <Database />{" "}
        {record.case && Object.hasOwn(scenarios, record.case)
          ? scenarios[record.case]
          : "Database evidence"}
        {" · "}
        {record.complete ? "Complete coverage" : "Incomplete coverage"}
      </p>
      <h1 tabIndex={-1}>{labels[verdict]}</h1>
      <p className="data-summary">
        {finding(record, first)} Application behavior remains unverified.
      </p>
      {mapping && (
        <p>
          {mapping.cardinality} · <code>{mapping.source.fields[0]}</code> →{" "}
          <code>{mapping.target.fields[0]}</code> ·{" "}
          {mapping.types[0] === "text" ? "Exact text" : "Unicode NFC"} ·{" "}
          {mapping.types[2] === "ordered:text" ? "By position" : "Ignore order"}
        </p>
      )}
      <section className="data-checks">
        <h2>Evidence by checkpoint</h2>
        {checks.map((check, i) => (
          <details key={i} open={check === first}>
            <summary>
              <span className="data-name">
                {describe(check.checkpoint)} · {describe(check.store)}
              </span>
              <span
                className={check.verdict === "regression" ? "lab-mark" : ""}
              >
                {labels[check.verdict]}
              </span>
              {!check.complete && <small>{describe(check.reason)}</small>}
            </summary>
            <Evidence check={check} />
          </details>
        ))}
      </section>
    </>
  );
}

export function DataRehearsal() {
  const [mapping, edit] = useState<Mapping>();
  const [templates, setTemplates] = useState<Mapping[]>([]);
  const [scenario, choose] = useState("swap");
  const [record, show] = useState<DataRecord>();
  const main = useRef<HTMLElement>(null);
  const { busy, error, perform, clear } = useAction();
  useEffect(() => {
    perform(async () => {
      const draft = await api<{ mapping: Mapping; templates: Mapping[] }>(
        "data",
      );
      setTemplates(draft.templates);
      edit(draft.mapping);
    });
  }, []);
  useEffect(() => {
    const title = main.current?.querySelector("h1");
    title?.focus({ preventScroll: true });
    title?.scrollIntoView({ block: "start" });
  }, [record]);

  return (
    <main ref={main} className="lab data-lab">
      <Button variant="ghost" onClick={() => go("project")}>
        <ArrowLeft /> Compare revisions
      </Button>
      {record ? (
        <>
          <DataResult record={record} />
          <Button onClick={() => show(undefined)}>Edit mapping</Button>
        </>
      ) : (
        <>
          <p className="lab-meta">
            <Database /> Library return · Synthetic data only
          </p>
          <h1 tabIndex={-1}>Compare databases</h1>
          <p>
            Can five events reconstruct two loans? Check each borrower, fee and
            history before and after a return.
          </p>
          {mapping && (
            <fieldset disabled={busy} onChange={clear}>
              <MappingEditor
                mapping={mapping}
                update={edit}
                templates={templates}
              />
              <div className="data-controls">
                <label>
                  Test case
                  <select
                    value={scenario}
                    onChange={(e) => choose(e.target.value)}
                  >
                    {Object.entries(scenarios).map(([value, name]) => (
                      <option key={value} value={value}>
                        {name}
                      </option>
                    ))}
                  </select>
                </label>
                <Button
                  onClick={() =>
                    perform(async () =>
                      show(
                        await api<DataRecord>("data", {
                          case: scenario,
                          mapping,
                        }),
                      ),
                    )
                  }
                >
                  <Busy active={busy} /> Run comparison <ArrowRight />
                </Button>
              </div>
            </fieldset>
          )}
          <p role="status" className="sr-only">
            {busy ? (mapping ? "Checking records" : "Loading mapping") : ""}
          </p>
          <Alert text={error} />
        </>
      )}
    </main>
  );
}

export type Flow = "wholesale" | "retail";
export const flows = ["wholesale", "retail"] as const;
export const sides = ["reference", "candidate"] as const;
export type Side = (typeof sides)[number];
export const names = ["Reference", "Candidate"] as const;
export const steps = [
  "select_customer",
  "review_initial",
  "back",
  "review",
  "save",
  "confirm",
] as const;
export const labels = [
  "Customer",
  "Review",
  "Back",
  "Review",
  "Save",
  "Confirm",
];
export type Trace = {
  step: (typeof steps)[number];
  elapsed_ms: number;
  total: number | null;
  network: { operation: string; method: string; status: number } | null;
};
export type Evidence = {
  review: number | null;
  confirmation: number | null;
  orders:
    | {
        amount: number | null;
        currency: string | false | null;
        sku: string | false | null;
        quantity: number | null;
      }[]
    | null;
  trace?: Trace[];
  issue?: string | null;
  screenshot?: string | null;
};
export type Difference = {
  step: string;
  field: string;
  expected: number | string;
  actual: number | string | false;
} | null;
export type Case = {
  flow: Flow;
  verdict: string | null;
  reason: string;
  coverage: { complete: boolean; gaps: Record<string, string[]> };
  first_difference: Difference;
  evidence: Record<Side | "repeat", Evidence | null>;
  screenshots_match: boolean | null;
};
export type Source = {
  revision: string;
  reader: string | null;
  router: string;
  sha256?: string;
};
export type Run = {
  id: string;
  repair?: boolean;
  state: string;
  stage: string;
  parent_id?: string | null;
  created_at: number;
  exit_code: number | null;
  plan: {
    reference: Source;
    candidate?: Source;
    mode: string;
    flows: Flow[];
    engine: string;
    contract: string;
  };
  result?: {
    verdict: string | null;
    reason: string;
    coverage?: { omitted: Flow[]; unfinished: Flow[]; complete: boolean };
    cases?: Case[];
    first_difference?: Difference;
  } | null;
};
export const repairLabel = "Repair check · Temporary candidate copy";
export const migrationLabel =
  "Migration check · Review required before acceptance";
export const shortRevision = (source?: Source, size = 8) =>
  source?.revision.startsWith("worktree:")
    ? "Copy " + source.revision.slice(9, 17)
    : (source?.revision.slice(0, size) ?? "—");
export const title = (s: string) =>
  s.charAt(0).toUpperCase() + s.slice(1).replaceAll("_", " ");
export const money = (n: number | null | undefined) =>
  n == null
    ? "Unverified"
    : new Intl.NumberFormat("en-US", {
        style: "currency",
        currency: "USD",
      }).format(n / 100);
export const firstStep = (c: Case) =>
  c.first_difference?.step === "Review" ? 3 : 4;
// Timings from the bundled Pages and App wholesale checkout, in milliseconds.
const sample = (amount: number, times: number[]): Evidence => ({
  trace: steps.map((step, i) => ({
    step,
    total: 9000,
    elapsed_ms: times[i],
    network:
      step === "save"
        ? { method: "POST", operation: "create_order", status: 201 }
        : null,
  })),
  review: 9000,
  confirmation: 9000,
  orders: [{ amount, currency: "USD", sku: "SKU-01", quantity: 1 }],
});
export const example: Run = {
  id: "example",
  state: "finished",
  stage: "finished",
  created_at: 0,
  exit_code: 1,
  plan: {
    mode: "compare",
    flows: ["wholesale"],
    engine: "Example",
    contract: "checkout/v1",
    reference: { revision: "4968138", reader: "sqlite", router: "pages" },
    candidate: { revision: "1c9ef49", reader: "sqlite", router: "app" },
  },
  result: {
    verdict: "regression",
    reason: "amount_mismatch",
    coverage: { omitted: ["retail"], unfinished: [], complete: true },
    cases: [
      {
        flow: "wholesale",
        verdict: "regression",
        reason: "amount_mismatch",
        coverage: { complete: true, gaps: {} },
        first_difference: {
          step: "Save",
          field: "amount",
          expected: 9000,
          actual: 10000,
        },
        evidence: {
          reference: sample(9000, [933, 971, 1023, 1069, 1424, 1920]),
          repeat: sample(9000, [1228, 1297, 1355, 1392, 1709, 1754]),
          candidate: sample(10000, [2395, 2457, 2514, 2553, 3480, 3918]),
        },
        screenshots_match: true,
      },
    ],
  },
};

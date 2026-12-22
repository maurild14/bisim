import { api } from "./api";

export const roles = ["analyst", "author", "reviewer"] as const;
export type Role = (typeof roles)[number];
type Provider = {
  local?: "connect" | "disconnect" | "enable";
  provider: string;
  state: string;
  reason: string;
  billing: string;
  connection: string;
  version: string;
  models: {
    id: string;
    label: string;
    is_default: boolean;
    efforts: string[];
    default_effort: string | null;
  }[];
};
export type Catalog = {
  catalog_revision: string;
  refreshed_at: number;
  providers: Provider[];
  languages: string[];
  enabled: boolean;
  online: boolean;
  location: string;
  repairs?: number;
  minutes?: number;
  max_starts?: number;
};
type Choice = { provider: string; model: string; effort: string };
export type Settings = Choice & { roles?: Partial<Record<Role, Choice>> };
export const defaults: Choice = {
  provider: "auto",
  model: "auto",
  effort: "auto",
};

export const labels: Record<string, string> = {
  codex: "Codex",
  claude: "Claude Code",
  c: "C",
  cpp: "C++",
  csharp: "C#",
  typescript: "TypeScript",
  javascript: "JavaScript",
  php: "PHP",
  setup: "Setup needed",
  queued: "Queued",
  running: "Running",
  blocked: "Blocked",
  inspected: "Inspected",
  difference: "Difference found",
  verified: "Verified scope",
  cancelled: "Cancelled",
  expired: "Expired",
  disputed: "Disputed",
  matched: "Checked scope matched",
};
export function name(value: string) {
  if (!value) return "Unreported";
  return Object.hasOwn(labels, value)
    ? labels[value]
    : value.charAt(0).toUpperCase() + value.slice(1).replaceAll("_", " ");
}

// Preview only. The controller validates each request against its frozen revision.
export function resolve(catalog: Catalog, choice: Choice) {
  const provider =
    choice.provider === "auto"
      ? (catalog.providers.find((p) => p.state === "ready") ??
        catalog.providers.find(
          (p) => p.state === "restricted" && p.models.length,
        ))
      : catalog.providers.find((p) => p.provider === choice.provider);
  const model = provider?.models.find((m) =>
    choice.model === "auto" ? m.is_default : m.id === choice.model,
  );
  const efforts = model?.efforts ?? [];
  const supported =
    !!provider &&
    ((choice.model === "auto" && provider.provider === "claude") || !!model) &&
    (choice.effort === "auto" || efforts.includes(choice.effort));
  const valid = supported && provider.state === "ready";
  const summary =
    supported &&
    (valid || (provider.state === "restricted" && provider.models.length))
      ? [
          name(provider.provider),
          model?.label || "Default model",
          choice.effort === "auto"
            ? model?.default_effort
              ? name(model.default_effort)
              : "Default effort"
            : name(choice.effort),
        ].join(" · ")
      : "Setup needed";
  return { provider, model, efforts, valid, summary };
}

type Launch = {
  role: string;
  provider: string;
  version: string;
  connection: string;
  requested?: Choice;
  resolved?: Choice;
  observed?: Choice;
  elapsed_ms?: number;
};
type Finding = {
  operation: string;
  classification: string;
  args: unknown;
  expected: unknown;
  observed: unknown;
  evidence: string;
  action: string;
};
export type Recent = {
  id: string;
  mode: string;
  language: string;
  state: string;
};
export type Job = Recent & {
  revision: number;
  operation: string;
  events: { seq: number; message: string }[];
  started: number;
  starts: number;
  attempts: Launch[];
  changes?: unknown;
  prior_findings?: unknown;
  interventions?: number;
  max_starts?: number;
  expires?: number;
  profile?: string;
  detected_profile?: string;
  progress?: { completed: number; total: number };
  inventory?: {
    files: number;
    revision?: string;
    components: number;
    omitted: number;
    languages: string[];
    gaps?: string[];
    operations?: unknown[];
    profile?: string | null;
  };
  reason?: string;
  counts?: Record<string, number | Record<string, number>>;
  gaps?: string[];
  findings?: Finding[];
  receipt?: { install?: string; artifact_digest?: string; revoked?: boolean };
  download: boolean;
  resumable?: boolean;
  repairable?: boolean;
  install?: string;
  eligibility?: string;
  next?: string;
};

export function auto<T>(action: string, fields: object = {}) {
  return api<T>("auto", { action, ...fields });
}

// Keep a request identity over a lost acknowledgement, without saving input
// material, local handles or a previous grant. An acknowledged start consumes it.
export async function start(fields: object) {
  const bytes = new TextEncoder().encode(JSON.stringify(fields));
  const fingerprint = Array.from(
    new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)),
  ).join("-");
  const slot = "pending.start." + fingerprint;
  const key = sessionStorage.getItem(slot) ?? crypto.randomUUID();
  sessionStorage.setItem(slot, key);
  const job = await auto<Job>("start", { key, ...fields });
  sessionStorage.removeItem(slot);
  return job;
}

export function readPreferences(): Settings {
  try {
    const saved = JSON.parse(sessionStorage.getItem("auto.settings") || "null");
    const parse = (v: Choice): Choice => {
      if (
        ![v.provider, v.model, v.effort].every(
          (value) => typeof value === "string",
        )
      )
        throw new Error();
      return { provider: v.provider, model: v.model, effort: v.effort };
    };
    return {
      ...parse(saved),
      roles: Object.fromEntries(
        roles
          .filter((r) => saved.roles?.[r])
          .map((r) => [r, parse(saved.roles[r])]),
      ),
    };
  } catch {
    return defaults;
  }
}

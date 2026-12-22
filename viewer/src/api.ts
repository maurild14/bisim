import { useEffect, useState } from "react";
import type { Flow, Run, Side } from "./model";

declare const __HOSTED__: boolean;
export const hosted = __HOSTED__;
const params = new URLSearchParams(location.hash.slice(1));
if (!hosted && params.has("session")) {
  sessionStorage.setItem("review", params.get("session")!);
  history.replaceState(null, "", "#" + (params.get("open") || ""));
}
export class Offline extends Error {}
export class AccessDenied extends Error {}
let authorization = "";
export function signIn(username: string, password: string) {
  authorization =
    username && password ? "Basic " + btoa(username + ":" + password) : "";
}
export async function api<T>(op: string, data: unknown = {}): Promise<T> {
  if (hosted && op !== "auto") throw new Error("Local operation only.");
  let res: Response;
  try {
    res = await fetch("/api/" + op, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(hosted
          ? { Authorization: authorization }
          : {
              "X-Bisim-Session": sessionStorage.getItem("review") ?? "",
            }),
      },
      body: JSON.stringify(data),
      cache: "no-store",
      redirect: "error",
      credentials: "omit",
      // The native picker can stay open until the user makes a choice.
      signal:
        op === "folder" || op === "repo" || op === "connection"
          ? undefined
          : AbortSignal.timeout(55000),
    });
  } catch {
    throw new Offline("Connection lost");
  }
  const json = await res.json().catch(() => {
    throw new Error("The server did not return a valid response.");
  });
  if (!res.ok) {
    const error = typeof json.error === "string" ? json.error : "Unavailable";
    if (
      op === "auto" &&
      [401, 403].includes(res.status) &&
      !error.includes("runner offline")
    )
      throw new AccessDenied(error);
    throw new Error(error);
  }
  return json;
}
export type Pins = Record<Side, string>;
export type Summary = Pick<
  Run,
  "id" | "repair" | "state" | "stage" | "created_at" | "exit_code"
> & { migration?: boolean; flows: Flow[]; verdict: string | null };
export type History = { project?: string; pins: Pins | null; runs: Summary[] };
export const go = (path: string) => {
  location.hash = path;
};
export function useDelay(active: boolean, ms: number) {
  const [delayed, set] = useState(false);
  useEffect(() => {
    if (!active) {
      set(false);
      return;
    }
    const token = setTimeout(() => set(true), ms);
    return () => clearTimeout(token);
  }, [active, ms]);
  return active && delayed;
}
export function useMotion() {
  const [on, set] = useState(false);
  useEffect(() => {
    const pref = matchMedia("(prefers-reduced-motion: reduce)");
    const update = () => set(!pref.matches && !document.hidden);
    update();
    pref.addEventListener("change", update);
    document.addEventListener("visibilitychange", update);
    return () => {
      pref.removeEventListener("change", update);
      document.removeEventListener("visibilitychange", update);
    };
  }, []);
  return on;
}
export function useAction() {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function perform(fn: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Try again.");
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, perform, clear: () => setError("") };
}

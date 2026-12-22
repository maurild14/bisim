import { useEffect, useState } from "react";
import { Check, RefreshCw } from "lucide-react";
import { Alert, Busy, Input, Modal } from "./parts";
import { Button } from "./ui";
import { api, hosted, useAction } from "./api";
import {
  auto,
  defaults,
  name,
  readPreferences,
  resolve,
  roles,
  type Catalog,
  type Settings,
} from "./auto";

export function useCatalog() {
  const [catalog, set] = useState<Catalog>();
  const [settings, choose] = useState<Settings>(readPreferences);
  const [exportPrivate, save] = useState(
    () => sessionStorage.getItem("auto.export") !== "off",
  );
  const { perform, error, busy } = useAction();
  const [pending, wait] = useState("");
  const connect = (
    provider: string,
    action: "connect" | "enable" | "disconnect" | "api",
  ) =>
    perform(async () => {
      wait(action === "connect" ? provider : action === "api" ? "api" : "");
      try {
        const result = await api<{ changed: boolean }>("connection", {
          provider,
          action,
        });
        if (!result.changed) return;
        wait("");
        const next = await auto<Catalog>("capabilities", { refresh: true });
        set(next);
        if (action !== "disconnect")
          choose((old) => ({ ...old, ...defaults, provider }));
        else
          choose((old) =>
            old.provider === provider ? { ...old, ...defaults } : old,
          );
      } finally {
        wait("");
      }
    });
  const refresh = (force = true, waitForRunner = false) =>
    perform(async () => {
      let result = await auto<Catalog>("capabilities", { refresh: force });
      // Confirming the code and receiving the first heartbeat are separate transactions.
      for (let i = 0; waitForRunner && !result.online && i < 5; i++) {
        await new Promise((resolve) => setTimeout(resolve, 1000));
        result = await auto<Catalog>("capabilities", { refresh: true });
      }
      set(result);
    });
  useEffect(() => {
    void refresh(false);
  }, []);
  useEffect(() => {
    sessionStorage.setItem("auto.settings", JSON.stringify(settings));
    sessionStorage.setItem("auto.export", exportPrivate ? "on" : "off");
  }, [settings, exportPrivate]);
  const available = !!(
    catalog?.enabled &&
    catalog.online &&
    catalog.providers.some((p) => p.state === "ready")
  );
  const plan = catalog
    ? roles.map((role) => resolve(catalog, settings.roles?.[role] ?? settings))
    : [];
  const ready = available && plan.every((r) => r.valid) && !error && !busy;
  const grant = {
    // Keep the same wire order on reload so a lost start acknowledgement
    // retries with the original idempotency key, including optional roles.
    settings: {
      ...settings,
      roles: Object.fromEntries(roles.map((r) => [r, settings.roles?.[r]])),
      catalog_revision: catalog?.catalog_revision,
    },
    export: exportPrivate,
  };
  return {
    catalog,
    pending,
    connect,
    settings,
    choose,
    refresh,
    error,
    busy,
    available,
    plan,
    ready,
    grant,
    save,
  };
}

function Connection({
  catalog,
  value,
  change,
}: {
  catalog: Catalog;
  value: typeof defaults;
  change: (v: typeof defaults) => void;
}) {
  const { provider, model, efforts } = resolve(catalog, value);
  const [message, notify] = useState("");
  function reset(choice: typeof defaults) {
    notify(value.effort === "auto" ? "" : "Effort reset to Auto.");
    change(choice);
  }
  return (
    <>
      <div className="auto-options">
        <label>
          Provider
          <select
            value={value.provider}
            onChange={(e) => reset({ ...defaults, provider: e.target.value })}
          >
            <option value="auto">Auto</option>
            {catalog.providers.map((p) => (
              <option
                key={p.provider}
                value={p.provider}
                disabled={p.local === "connect" || p.local === "enable"}
              >
                {name(p.provider)}
              </option>
            ))}
            {value.provider !== "auto" && !provider && (
              <option value={value.provider}>Unavailable</option>
            )}
          </select>
        </label>
        <label>
          Model
          <select
            disabled={!provider?.models.length}
            value={value.model}
            onChange={(e) =>
              reset({ ...value, model: e.target.value, effort: "auto" })
            }
          >
            <option value="auto">Auto</option>
            {provider?.models.map((m) => (
              <option key={m.id} value={m.id} data-default={m.is_default}>
                {m.label}
              </option>
            ))}
            {value.model !== "auto" && !model && (
              <option value={value.model}>Unavailable</option>
            )}
          </select>
        </label>
        <label>
          Effort
          <select
            disabled={!efforts.length && value.effort === "auto"}
            value={value.effort}
            onChange={(e) => {
              notify("");
              change({ ...value, effort: e.target.value });
            }}
          >
            <option value="auto">Auto</option>
            {efforts.map((e) => (
              <option key={e} value={e}>
                {name(e)}
              </option>
            ))}
            {value.effort !== "auto" && !efforts.includes(value.effort) && (
              <option value={value.effort}>Unavailable</option>
            )}
          </select>
        </label>
      </div>
      <span role="status">{message}</span>
      {provider?.local === "disconnect" && !!provider.models.length && (
        <p className="dim">
          {provider.connection === "api"
            ? "Using the Anthropic API. Billed separately."
            : provider.provider === "codex"
              ? "Using your ChatGPT subscription. Global Codex instructions may apply."
              : "Using your Claude subscription"}
        </p>
      )}
      {!provider?.local && provider?.reason && (
        <p className="dim">{provider.reason}</p>
      )}
      {!!provider?.models.length && !efforts.length && (
        <p className="dim">
          {model
            ? "No verified effort options for this model."
            : "Choose a model to see effort options."}
        </p>
      )}
    </>
  );
}

type LocalOptions = { options: ReturnType<typeof useCatalog> };

function Accounts({ options }: LocalOptions) {
  const { catalog, busy, pending, connect } = options;
  const [disconnect, select] = useState("");
  return (
    <>
      <div className="agent-accounts">
        {catalog?.providers.map(({ provider, local, reason, models }) => {
          if (!local) return null;
          const label = local === "connect" ? "Sign in" : name(local);
          return (
            <div key={provider} className="agent-account">
              <div>
                {name(provider)}
                {local === "disconnect" && !!models.length && (
                  <span className="dim">
                    <Check aria-hidden size={16} /> Connected
                  </span>
                )}
                {local !== "enable" && !models.length && reason && (
                  <p className="dim">{reason}</p>
                )}
              </div>
              <Button
                type="button"
                variant={local === "disconnect" ? "ghost" : "outline"}
                disabled={busy}
                aria-label={
                  label + (local === "connect" ? " to " : " ") + name(provider)
                }
                onClick={() =>
                  local === "disconnect"
                    ? select(provider)
                    : connect(provider, local)
                }
              >
                {label}
              </Button>
            </div>
          );
        })}
      </div>
      {pending && (
        <p role="status">
          {pending === "api"
            ? "Enter your API key in the Bisim desktop window."
            : "Finish signing in with " + name(pending) + " on this device."}
        </p>
      )}
      {disconnect && (
        <Modal
          title={"Disconnect " + name(disconnect) + "?"}
          close={() => select("")}
          description="This only disconnects the account from this viewer. Running jobs may continue and incur charges."
        >
          <div className="repo-actions">
            <Button type="button" variant="outline" onClick={() => select("")}>
              Cancel
            </Button>
            <Button
              type="button"
              disabled={busy}
              onClick={() => {
                select("");
                void connect(disconnect, "disconnect");
              }}
            >
              Disconnect
            </Button>
          </div>
        </Modal>
      )}
    </>
  );
}

function ClaudeApi({ options }: LocalOptions) {
  const [open, show] = useState(false);
  return (
    <div className="repo-actions">
      <Button
        type="button"
        variant="outline"
        disabled={options.busy}
        onClick={() => show(true)}
      >
        Use an Anthropic API key
      </Button>
      {open && (
        <Modal
          title="Use the Anthropic API?"
          close={() => show(false)}
          description="Claude Code will use this key for the viewer session. API usage is billed separately from your Claude subscription."
        >
          <div className="repo-actions">
            <Button variant="ghost" asChild>
              <a
                href="https://platform.claude.com/settings/keys"
                target="_blank"
                rel="noopener noreferrer"
              >
                Get API key
              </a>
            </Button>
            <Button
              type="button"
              disabled={options.busy}
              onClick={() => {
                show(false);
                void options.connect("claude", "api");
              }}
            >
              Enter key on device
            </Button>
          </div>
        </Modal>
      )}
    </div>
  );
}

function Pair({
  refresh,
  online,
}: {
  refresh: ReturnType<typeof useCatalog>["refresh"];
  online: boolean;
}) {
  const [code, enter] = useState("");
  const [paired, done] = useState(false);
  const [revoking, revoke] = useState(false);
  const [devices, list] = useState<
    { id: string; kind: string; paired: boolean }[]
  >([]);
  const { perform, error, busy } = useAction();
  const load = () =>
    perform(async () => {
      list((await auto<{ devices: typeof devices }>("devices")).devices);
    });
  return (
    <details onToggle={(e) => e.currentTarget.open && load()}>
      <summary>Pair a runner</summary>
      {devices.length > 0 && (
        <ul>
          {devices.map((d) => (
            <li key={d.id}>
              {d.kind} runner ending {d.id.slice(-6)}
              {d.paired ? "" : " (waiting for pairing)"}{" "}
              <Button
                variant="ghost"
                type="button"
                disabled={busy}
                aria-label={`Revoke runner ending ${d.id.slice(-6)}`}
                onClick={() =>
                  perform(async () => {
                    await auto("revoke", { device: d.id });
                    await load();
                    refresh();
                  })
                }
              >
                Revoke
              </Button>
            </li>
          ))}
        </ul>
      )}
      <label>
        One-time device code
        <Input
          value={code}
          onKeyDown={(e) => {
            if (e.key === "Enter") e.preventDefault();
          }}
          onChange={(e) => enter(e.target.value)}
          autoComplete="off"
          maxLength={128}
        />
      </label>
      <p className="dim">
        Confirm only a matching code shown on your own runner. It can receive
        jobs for this account.
      </p>
      <Button
        variant="outline"
        type="button"
        disabled={busy || !code.trim()}
        onClick={() =>
          perform(async () => {
            const result = await auto<{ paired: boolean }>("pair", {
              code: code.trim(),
            });
            done(result.paired);
            enter("");
            await refresh(true, result.paired);
            await load();
          })
        }
      >
        Confirm pairing
      </Button>
      <span role="status">{paired ? "Paired" : ""}</span>
      {online && (
        <Button variant="ghost" type="button" onClick={() => revoke(true)}>
          Disconnect runners
        </Button>
      )}
      {revoking ? (
        <Modal
          title="Disconnect all runners?"
          description="This removes access to every paired or assigned runner on this account. Work already running can continue and incur charges. Stop active jobs first."
          close={() => revoke(false)}
        >
          <Alert text={error} />
          <div className="repo-actions">
            <Button
              type="button"
              variant="outline"
              onClick={() => revoke(false)}
            >
              Keep connected
            </Button>
            <Button
              type="button"
              disabled={busy}
              onClick={() =>
                perform(async () => {
                  await auto("revoke");
                  done(false);
                  revoke(false);
                  refresh();
                })
              }
            >
              Disconnect all
            </Button>
          </div>
        </Modal>
      ) : (
        <Alert text={error} />
      )}
    </details>
  );
}

export function AgentSettings({
  options,
}: {
  options: ReturnType<typeof useCatalog>;
}) {
  const {
    catalog,
    settings,
    choose,
    refresh,
    busy,
    error,
    available,
    plan,
    grant,
    save,
  } = options;
  const summary = [...new Set(plan.map((p) => p.summary))];
  const setup =
    !hosted &&
    catalog?.providers.some((p) => p.local) &&
    !catalog.providers.some((p) => p.models.length);
  const offerApi =
    !hosted &&
    catalog?.providers.some(
      (p) => p.provider === "claude" && p.local && p.connection !== "api",
    );
  const missing = available && plan.some((p) => !p.valid);
  const bill = [
    ...new Set(plan.map((p) => p.provider?.billing).filter(Boolean)),
  ];
  return (
    <>
      {!catalog ? (
        <div className="repo-line">
          <span role="status">
            {busy ? "Checking connections" : "Connections unavailable"}
          </span>
          <Busy active={busy} />
          {!busy && (
            <Button type="button" variant="outline" onClick={() => refresh()}>
              Retry
            </Button>
          )}
        </div>
      ) : (
        <>
          <details className="auto-settings">
            <summary>
              Agent settings{" "}
              <span className="dim">
                {setup
                  ? "Connect an account"
                  : summary.length === 1
                    ? summary[0]
                    : "Per role"}
              </span>
            </summary>
            {!hosted && <Accounts options={options} />}
            {setup ? (
              offerApi && (
                <details>
                  <summary>Advanced</summary>
                  <ClaudeApi options={options} />
                </details>
              )
            ) : (
              <>
                <Connection
                  catalog={catalog}
                  value={settings}
                  change={(next) => choose({ ...settings, ...next })}
                />
                <details>
                  <summary>Advanced · Settings by role</summary>
                  {roles.map((role, i) => {
                    const override = settings.roles?.[role];
                    const assign = (value?: typeof defaults) =>
                      choose({
                        ...settings,
                        roles: { ...settings.roles, [role]: value },
                      });
                    return (
                      <fieldset key={role}>
                        <legend>{name(role)}</legend>
                        <p>{plan[i].summary}</p>
                        <label className="repo-check">
                          <input
                            type="checkbox"
                            checked={!!override}
                            onChange={(e) =>
                              assign(
                                e.target.checked
                                  ? {
                                      provider: settings.provider,
                                      model: settings.model,
                                      effort: settings.effort,
                                    }
                                  : undefined,
                              )
                            }
                          />
                          Override for {role}
                        </label>
                        {override && (
                          <Connection
                            value={override}
                            change={assign}
                            catalog={catalog}
                          />
                        )}
                      </fieldset>
                    );
                  })}
                  <p className="dim">Repairs use the author settings.</p>
                  {offerApi && <ClaudeApi options={options} />}
                </details>
                <label className="repo-check">
                  <input
                    type="checkbox"
                    checked={grant.export}
                    onChange={(e) => save(e.target.checked)}
                  />
                  Export privately after verification
                </label>
                <div className="repo-line">
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => {
                      choose(defaults);
                      save(true);
                    }}
                  >
                    Restore defaults
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    disabled={busy}
                    onClick={() => refresh()}
                  >
                    <RefreshCw />
                    Refresh connections
                  </Button>
                </div>
              </>
            )}
            {setup && (
              <Button
                type="button"
                variant="ghost"
                disabled={busy}
                onClick={() => refresh()}
              >
                <RefreshCw /> Refresh connections
              </Button>
            )}
            <p className="dim" role="status">
              {options.pending || (setup && !busy)
                ? ""
                : busy
                  ? "Refreshing"
                  : catalog.refreshed_at
                    ? "Updated " +
                      new Date(catalog.refreshed_at * 1000).toLocaleString()
                    : "No refresh recorded"}
            </p>
          </details>
          {hosted && <Pair refresh={refresh} online={catalog.online} />}
          {missing && (
            <Alert text="Selection unavailable. Refresh connections or restore defaults in Agent settings." />
          )}
          <div className="auto-consent">
            <p>
              {catalog.location} ·{" "}
              {available
                ? `${catalog.max_starts ?? 7} starts, including up to ${catalog.repairs ?? 2} repairs · ${catalog.minutes ?? 30} min · No money cap`
                : catalog.online
                  ? "Inspection only"
                  : "Setup needed"}
            </p>
            {!available ? (
              <>
                <p>
                  {!catalog.online
                    ? "Pair or reconnect the runner, then refresh connections. Your draft stays in this tab."
                    : !catalog.enabled
                      ? "Autonomous starts are disabled on this runner."
                      : !hosted && catalog.providers.some((p) => p.local)
                        ? setup
                          ? "Connect an account to migrate."
                          : catalog.providers.find((p) => p.models.length)
                              ?.reason ||
                            "Set up the isolated worker to migrate."
                        : "Connect an authorized agent on your runner and refresh connections."}
                </p>
                {hosted && !catalog.online ? (
                  <p>
                    Inspect public GitHub metadata while offline. This checks
                    file names and languages without running code or contacting
                    a model.
                  </p>
                ) : (
                  <p>
                    Inspection fetches a public snapshot from GitHub. It runs no
                    project code and contacts no model.
                  </p>
                )}
              </>
            ) : (
              !missing && (
                <>
                  {summary.length > 1 &&
                    plan.map((p, i) => (
                      <p key={i}>
                        {name(roles[i])} · {p.summary}
                      </p>
                    ))}
                  <p>{bill.join(" · ")}</p>
                  <p>
                    Starting allows GitHub access, isolated runs and sharing
                    approved public source, synthetic examples, candidate files
                    and sanitized failures with{" "}
                    {[
                      ...new Set(plan.map((p) => name(p.provider!.provider))),
                    ].join(" and ")}
                    . Originals stay untouched.{" "}
                    {grant.export
                      ? "Includes private export."
                      : "Private export off."}
                  </p>
                </>
              )
            )}
          </div>
        </>
      )}
      <Alert text={error} />
    </>
  );
}

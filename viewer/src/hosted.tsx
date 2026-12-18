import { useState } from "react";
import { Alert, Busy, Input } from "./parts";
import { Button } from "./ui";
import { signIn, useAction } from "./api";
import { auto } from "./auto";
import { Repository } from "./repository";
import { Mark } from "./identity";

function clearDraft() {
  for (const key of Object.keys(sessionStorage)) {
    if (key.startsWith("auto.") || key.startsWith("pending.start."))
      sessionStorage.removeItem(key);
  }
}

export function Hosted({ route }: { route: string }) {
  const [authenticated, confirm] = useState(false);
  const { perform, busy, error } = useAction();
  if (authenticated)
    return (
      <Repository
        route={route}
        key={route}
        logout={() => {
          signIn("", "");
          clearDraft();
          confirm(false);
        }}
      />
    );
  return (
    <>
      <header>
        <span className="brand">
          <Mark />
          Bisim
        </span>
      </header>
      <main className="repo auto-login">
        <h1>Sign in</h1>
        <p className="dim">
          Use your Bisim access details. Provider credentials stay on the
          runner.
        </p>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const data = new FormData(e.currentTarget);
            void perform(async () => {
              if (
                location.protocol !== "https:" &&
                location.hostname !== "127.0.0.1" &&
                location.hostname !== "localhost"
              )
                throw new Error("Sign-in requires HTTPS.");
              try {
                signIn(
                  String(data.get("account")),
                  String(data.get("password")),
                );
                await auto("recent");
                const account = new TextEncoder().encode(
                  String(data.get("account")),
                );
                const scope = new Uint8Array(
                  await crypto.subtle.digest("SHA-256", account),
                ).join("-");
                if (sessionStorage.getItem("auto.account") !== scope)
                  clearDraft();
                sessionStorage.setItem("auto.account", scope);
                confirm(true);
              } catch {
                signIn("", "");
                throw new Error(
                  "Cannot sign in. Check your Bisim access and connection.",
                );
              }
            });
          }}
        >
          <label>
            Account
            <Input required name="account" autoComplete="username" />
          </label>
          <label>
            Password
            <Input
              required
              type="password"
              name="password"
              autoComplete="current-password"
            />
          </label>
          <Button disabled={busy}>Sign in</Button>
          <Busy active={busy} />
        </form>
        <Alert text={error} />
      </main>
    </>
  );
}

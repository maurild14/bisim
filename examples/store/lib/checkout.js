"use client";

import { useEffect, useState } from "react";
import { item, quote, tiers } from "./catalog";

const dollars = new Intl.NumberFormat("en-US", { style: "currency", currency: item.currency });
const money = cents => dollars.format(cents / 100);

export default function Checkout() {
  const [ready, setReady] = useState(false);
  const [tier, setTier] = useState(null);
  const [draft, setDraft] = useState({ tier: "Retail" });
  const [step, setStep] = useState("Checkout");
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(false);
  const { subtotal, discount, total } = quote(tier);

  // Let the browser act on the controls only after React attaches handlers.
  useEffect(() => setReady(true), []);

  function choose(option) {
    setTier(option);
    setDraft({ tier: option });
  }

  function back() {
    setDraft({ tier: "Retail" });
    setStep("Checkout");
  }

  async function save() {
    setSaving(true);
    try {
      const response = await fetch("/api/orders", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(draft),
      });
      if (response.status === 201) setStep("Order confirmed");
      else setFailed(true);
    } catch {
      setFailed(true);
    } finally {
      setSaving(false);
    }
  }

  return (
    <main>
      <style>{styles}</style>
      <header><span aria-hidden="true" />Field Paper Supply</header>
      <h1 aria-live="polite">{step}</h1>
      {step === "Checkout" ? (
        <div role="group" aria-label="Customer type">
          {tiers.map(option => (
            <button key={option} disabled={!ready} aria-pressed={tier === option}
              onClick={() => choose(option)}>
              {option}
            </button>
          ))}
        </div>
      ) : <p>{tier} customer</p>}
      <dl>
        <div><dt>{item.name}</dt><dd>{money(subtotal)}</dd></div>
        {discount > 0 && (
          <div><dt>Wholesale discount (10%)</dt><dd>−{money(discount)}</dd></div>
        )}
        <div className="total">
          <dt>Total</dt>
          <dd data-testid="total"><data value={quote(draft.tier).total}>{money(total)}</data></dd>
        </div>
      </dl>
      {step === "Checkout" && (
        <button className="primary" disabled={!tier} onClick={() => setStep("Review order")}>
          Review order
        </button>
      )}
      {step === "Review order" && !failed && (
        <footer>
          <button disabled={saving} onClick={back}>Back</button>
          <button className="primary" disabled={saving} onClick={save}>
            {saving ? "Saving…" : "Confirm purchase"}
          </button>
        </footer>
      )}
      {failed && <p role="alert">We couldn’t confirm this order. Check its status before retrying.</p>}
    </main>
  );
}

const styles = `
  body { margin: 0; color: #173d33; background: #f3f2eb; font: 1rem/1.5 system-ui, sans-serif; }
  main { max-width: 26rem; margin: 8vh auto; padding: clamp(1rem, 5vw, 3rem); background: white; }
  header { display: flex; align-items: center; gap: .65rem; font-weight: 650; }
  header span { width: 1.2rem; height: 1.5rem; background: #173d33; box-shadow: inset .22rem 0 #daac57; }
  h1 { font: 500 clamp(2rem, 8vw, 2.8rem)/1.1 Georgia, serif; letter-spacing: -.04em; }
  dl { margin: 2rem 0; font-variant-numeric: tabular-nums; }
  dl div, footer, [role="group"] { display: flex; gap: .75rem; flex-wrap: wrap; }
  dl div { justify-content: space-between; margin-top: .6rem; }
  dd { margin: 0; }
  .total { border-top: 1px dashed #96aca4; margin-top: 1.5rem; padding-top: 1rem; font-size: 1.5rem; font-weight: 650; }
  button { flex: 1; padding: .75rem 1rem; font: inherit; font-weight: 600; border-radius: .45rem;
    color: inherit; background: white; border: 1px solid #688179; cursor: pointer; }
  button[aria-pressed="true"] { background: #e1eee5; box-shadow: inset 0 0 0 2px; }
  button:focus-visible { outline: 3px solid #255bbe; outline-offset: 3px; }
  button:disabled { cursor: default; opacity: .6; }
  .primary { width: 100%; color: white; background: #173d33; border-color: #173d33; }
  .primary:hover:enabled { background: #26594c; }
`;

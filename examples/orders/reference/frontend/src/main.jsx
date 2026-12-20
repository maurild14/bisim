import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";

const load = (path) => fetch(path).then((r) => (r.ok ? r.json() : []));

function App() {
  const [products, setProducts] = useState([]);
  const [orders, setOrders] = useState([]);
  const [message, setMessage] = useState("");

  useEffect(() => {
    const refresh = () => {
      load("/api/products").then(setProducts, () => {});
      load("/api/orders").then(setOrders, () => {});
    };
    refresh();
    const timer = setInterval(refresh, 1000);
    return () => clearInterval(timer);
  }, []);

  async function submit(event) {
    event.preventDefault();
    const form = Object.fromEntries(new FormData(event.target));
    const { sku, quantity, email } = form;
    const requestId = crypto.randomUUID?.() ?? `${Date.now()}-${Math.random()}`;
    const res = await fetch("/api/orders", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ requestId, sku, quantity: Number(quantity), email }),
    });
    setMessage(res.ok ? "Order received" : "Order refused");
  }

  return (
    <main>
      <h1>Orders</h1>
      <form onSubmit={submit}>
        <label>
          Product{" "}
          <select name="sku" required>
            {products.map((p) => (
              <option key={p.sku} value={p.sku}>{`${p.name} (${p.stock})`}</option>
            ))}
          </select>
        </label>{" "}
        <label>
          Quantity <input name="quantity" type="number" min="1" max="10" defaultValue="1" />
        </label>{" "}
        <label>
          Email <input name="email" type="email" required />
        </label>{" "}
        <button type="submit">Order</button>
      </form>
      <p role="status">{message}</p>
      <ul aria-label="Recent orders">
        {orders.map((o) => (
          <li key={o.id}>{`${o.quantity} ${o.sku} for ${o.email}: ${o.status}`}</li>
        ))}
      </ul>
    </main>
  );
}

createRoot(document.getElementById("root")).render(<App />);

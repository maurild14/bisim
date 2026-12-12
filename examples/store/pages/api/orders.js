import { tiers } from "../../lib/catalog";
import { placeOrder } from "../../lib/orders";

export default function orders(req, res) {
  if (req.method !== "POST") {
    res.setHeader("Allow", "POST");
    return res.status(405).end();
  }
  const tier = req.body?.tier;
  if (!tiers.includes(tier)) return res.status(400).end();
  placeOrder(tier);
  return res.status(201).end();
}

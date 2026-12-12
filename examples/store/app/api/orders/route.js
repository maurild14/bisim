import { tiers } from "../../../lib/catalog";
import { placeOrder } from "../../../lib/orders";

export async function POST(request) {
  const order = await request.json().catch(() => null);
  if (!tiers.includes(order?.tier)) return new Response(null, { status: 400 });
  placeOrder(order.tier);
  return new Response(null, { status: 201 });
}

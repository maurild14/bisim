export const item = {
  sku: "SKU-01",
  name: "Pocket notebooks · box of 24",
  quantity: 1,
  unitPrice: 10_000,
  currency: "USD",
};

export const tiers = ["Wholesale", "Retail"];

export function quote(tier) {
  const subtotal = item.unitPrice * item.quantity;
  const discount = tier === "Wholesale" ? Math.round(subtotal * 0.1) : 0;
  return { subtotal, discount, total: subtotal - discount };
}

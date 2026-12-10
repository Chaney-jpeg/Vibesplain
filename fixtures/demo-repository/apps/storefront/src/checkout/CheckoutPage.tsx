type Cart = { items: Array<{ sku: string; quantity: number }> };

export async function submitOrder(cart: Cart) {
  const response = await fetch("/api/orders", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(cart),
  });
  return response.json();
}

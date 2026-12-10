package acme

suspend fun authorize(order: Order): PaymentResult {
    return provider.charge(order.total)
}

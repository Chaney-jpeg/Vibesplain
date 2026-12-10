package com.acme.orders;

public final class OrderService {
    public Order placeOrder(Command command) {
        var order = Order.from(command);
        repository.save(order);
        events.publish(new OrderPlaced(order.id()));
        return order;
    }
}

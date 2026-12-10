pub async fn handle(event: OrderPlaced) -> Result<(), Error> {
    email.send(receipt_for(event)).await
}

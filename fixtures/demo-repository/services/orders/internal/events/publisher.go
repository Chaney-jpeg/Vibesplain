package events

func Publish(ctx Context, event Event) error {
	return producer.Send(ctx, event.Topic(), event)
}

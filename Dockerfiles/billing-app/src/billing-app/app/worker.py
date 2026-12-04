import pika
import json
import os
from .models.models import db, Order
from opentelemetry import propagate, trace
from opentelemetry.trace import SpanKind, Status, StatusCode

tracer = trace.get_tracer("billing-app")

def start_order_consumer(app):
    """Background worker to consume order messages from RabbitMQ"""
    print("start")
    
    # Use environment variables with defaults
    user = os.getenv("RABBITMQ_USER", "admin")
    password = os.getenv("RABBITMQ_PASSWORD", "admin")
    host = app.config['RABBITMQ_HOST']
    port = app.config['RABBITMQ_PORT']
    queue = app.config['RABBITMQ_QUEUE']
    
    credentials = pika.PlainCredentials(user, password)
    
    connection = pika.BlockingConnection(pika.ConnectionParameters(
        host=host,
        port=port,
        credentials=credentials
    ))
    print("connect")
    channel = connection.channel()
    print("channel")
    
    print(queue)
    channel.queue_declare(queue=queue, durable=True, arguments={"x-queue-type": "quorum"})
    print("RABBITMQ_QUEUE")

    def callback(ch, method, properties, body):
        headers = {k: (v.decode() if isinstance(v, bytes) else v)
                   for k, v in (properties.headers or {}).items()}
        parent_ctx = propagate.extract(headers)   # rebuilds the trace context from "traceparent"
        with tracer.start_as_current_span(
            f"process {queue}", context=parent_ctx, kind=SpanKind.CONSUMER
        ) as span, app.app_context():
            span.set_attribute("messaging.system", "rabbitmq")
            span.set_attribute("messaging.destination.name", queue)
            span.set_attribute("messaging.operation.type", "process")
            try:
                data = json.loads(body)
                # Create the order in the Billing DB using required fields
                new_order = Order(
                    user_id=str(data['user_id']),
                    number_of_items=int(data['number_of_items']),
                    total_amount=float(data['total_amount'])
                )
                db.session.add(new_order)
                db.session.commit()
                print(f" [x] Order recorded for User {data['user_id']}")
            except Exception as e:
                print(f" [!] Error processing message: {e}")
                span.record_exception(e)
                span.set_status(Status(StatusCode.ERROR, type(e).__name__))
        ch.basic_ack(delivery_tag=method.delivery_tag)

    channel.basic_qos(prefetch_count=1)
    channel.basic_consume(queue=queue, on_message_callback=callback)
    print(f" [*] Waiting for messages in {queue}. To exit press CTRL+C")
    channel.start_consuming()
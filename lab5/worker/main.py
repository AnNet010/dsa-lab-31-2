import asyncio
import json
import os
from datetime import datetime, timezone
from decimal import Decimal

import aio_pika
from sqlalchemy import text

from db import create_tables, engine
from domain import check_reject_reason, apply_operation

import models 

RABBITMQ_URL = os.environ["RABBITMQ_URL"]


async def handle_operation(conn, op: dict):
    acc = await conn.execute(
        text("SELECT balance FROM accounts WHERE customer_id = :id"),
        {"id": op["customer_id"]},
    )
    acc = acc.mappings().first()
    if acc is None:
        balance = 0
        await conn.execute(
            text("INSERT INTO accounts (customer_id, balance) VALUES (:id, 0)"),
            {"id": op["customer_id"]},
        )
    else:
        balance = acc["balance"]

    purchase = None
    existing_return = None
    if op["type"] in ("purchase", "return"):
        purchase = await conn.execute(
            text(
                "SELECT * FROM operations WHERE check_number = :cn "
                "AND type = 'purchase' AND status = 'applied' LIMIT 1"
            ),
            {"cn": op["check_number"]},
        )
        purchase = purchase.mappings().first()

    if op["type"] == "return" and purchase is not None:
        existing_return = await conn.execute(
            text(
                "SELECT 1 FROM operations WHERE check_number = :cn "
                "AND type = 'return' AND status = 'applied' LIMIT 1"
            ),
            {"cn": op["check_number"]},
        )
        existing_return = existing_return.mappings().first()

    reject_reason = check_reject_reason(op, purchase, existing_return, balance)

    if reject_reason is None:
        points_delta, balance_after = apply_operation(op, purchase, balance)
        status = "applied"
    else:
        points_delta, balance_after = 0, balance
        status = "rejected"

    await conn.execute(
        text("""
            INSERT INTO operations (
                operation_id, type, customer_id, store_id, check_number,
                amount, points, points_delta, balance_after,
                status, reject_reason, occurred_at, processed_at
            ) VALUES (
                :operation_id, :type, :customer_id, :store_id, :check_number,
                :amount, :points, :points_delta, :balance_after,
                :status, :reject_reason, :occurred_at, :processed_at
            )
        """),
        {
            "operation_id": op["operation_id"],
            "type": op["type"],
            "customer_id": op["customer_id"],
            "store_id": op["store_id"],
            "check_number": op["check_number"],
            "amount": Decimal(op["amount"]) if op.get("amount") else None,
            "points": op.get("points"),
            "points_delta": points_delta,
            "balance_after": balance_after,
            "status": status,
            "reject_reason": reject_reason,
            "occurred_at": datetime.fromisoformat(op["occurred_at"]),
            "processed_at": datetime.now(timezone.utc),
        },
    )

    if status == "applied":
        await conn.execute(
            text("UPDATE accounts SET balance = :b WHERE customer_id = :id"),
            {"b": balance_after, "id": op["customer_id"]},
        )

    return status, points_delta, balance_after, reject_reason


async def main():
    await create_tables()

    connection = await aio_pika.connect_robust(RABBITMQ_URL)
    async with connection:
        channel = await connection.channel(publisher_confirms=True)

        exchange = await channel.declare_exchange(
            "loyalty", aio_pika.ExchangeType.DIRECT, durable=True
        )
        queue = await channel.declare_queue(
            "operations", durable=True, arguments={"x-queue-type": "quorum"}
        )
        await queue.bind(exchange, routing_key="operation")

        events_exchange = await channel.declare_exchange(
            "loyalty.events", aio_pika.ExchangeType.FANOUT, durable=True
        )
        for name in ("notifier.events", "analytics.events"):
            q = await channel.declare_queue(
                name, durable=True, arguments={"x-queue-type": "quorum"}
            )
            await q.bind(events_exchange)

        await channel.set_qos(prefetch_count=1)

        async with queue.iterator() as messages:
            async for message in messages:
                op = json.loads(message.body.decode("utf-8"))
                async with engine.begin() as conn:
                    status, points_delta, balance_after, reject_reason = \
                        await handle_operation(conn, op)

                event = {
                    "operation_id": op["operation_id"],
                    "type": op["type"],
                    "customer_id": op["customer_id"],
                    "store_id": op["store_id"],
                    "status": status,
                    "points_delta": points_delta,
                    "balance_after": balance_after,
                    "reject_reason": reject_reason,
                    "processed_at": datetime.now(timezone.utc).isoformat(),
                }
                event_message = aio_pika.Message(
                    body=json.dumps(event).encode("utf-8"),
                    content_type="application/json",
                    message_id=op["operation_id"],
                    delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                )

                await events_exchange.publish(
                    event_message, routing_key="", mandatory=True
                )
                await message.ack()


if __name__ == "__main__":
    asyncio.run(main())
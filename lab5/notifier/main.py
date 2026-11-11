import asyncio
import json
import os
import random
from contextlib import asynccontextmanager

import aio_pika
from fastapi import FastAPI

RABBITMQ_URL = os.environ["RABBITMQ_URL"]
MIN_DELAY_MS = int(os.environ.get("MIN_DELAY_MS", "200"))
MAX_DELAY_MS = int(os.environ.get("MAX_DELAY_MS", "1500"))
UNSUBSCRIBED = {
    x.strip() for x in os.environ.get("UNSUBSCRIBED", "").split(",") if x.strip()
}

notifications: dict[str, list[dict]] = {}
received_count = 0
sent_count = 0


def build_text(event: dict) -> str:
    if event["status"] == "rejected":
        return f"Операция отклонена: {event['reject_reason']}"
    n = abs(event["points_delta"])
    if event["points_delta"] >= 0:
        return f"Начислено {n} баллов, баланс {event['balance_after']}"
    return f"Списано {n} баллов, баланс {event['balance_after']}"


async def consume_events():
    global received_count, sent_count
    connection = await aio_pika.connect_robust(RABBITMQ_URL)
    async with connection:
        channel = await connection.channel()
        exchange = await channel.declare_exchange(
            "loyalty.events", aio_pika.ExchangeType.FANOUT, durable=True
        )
        queue = await channel.declare_queue(
            "notifier.events", durable=True, arguments={"x-queue-type": "quorum"}
        )
        await queue.bind(exchange)

        async with queue.iterator() as messages:
            async for message in messages:
                event = json.loads(message.body.decode("utf-8"))
                received_count += 1

                if event["customer_id"] in UNSUBSCRIBED:
                    await message.ack()
                    continue

                text = build_text(event)
                delay_ms = random.randint(MIN_DELAY_MS, MAX_DELAY_MS)
                await asyncio.sleep(delay_ms / 1000)

                notifications.setdefault(event["customer_id"], []).append({
                    "text": text,
                    "processed_at": event["processed_at"],
                })
                sent_count += 1
                print(f"[notifier] {event['customer_id']}: {text}")

                await message.ack()


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(consume_events())
    yield
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


app = FastAPI(lifespan=lifespan)


@app.get("/notifications")
async def get_notifications(customer_id: str):
    return notifications.get(customer_id, [])


@app.get("/stats")
async def stats():
    return {"received": received_count, "sent": sent_count}
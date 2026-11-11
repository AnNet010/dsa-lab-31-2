import asyncio
import json
import os
from contextlib import asynccontextmanager

import aio_pika
from fastapi import FastAPI, HTTPException

RABBITMQ_URL = os.environ["RABBITMQ_URL"]

stores: dict[str, dict] = {}
received_count = 0


def new_store_stats() -> dict:
    return {
        "purchase_applied": 0,
        "return_applied": 0,
        "redeem_applied": 0,
        "rejected": 0,
        "points_accrued": 0,
        "points_returned": 0,
        "points_redeemed": 0,
    }


async def consume_events():
    global received_count
    connection = await aio_pika.connect_robust(RABBITMQ_URL)
    async with connection:
        channel = await connection.channel()
        exchange = await channel.declare_exchange(
            "loyalty.events", aio_pika.ExchangeType.FANOUT, durable=True
        )
        queue = await channel.declare_queue(
            "analytics.events", durable=True, arguments={"x-queue-type": "quorum"}
        )
        await queue.bind(exchange)

        async with queue.iterator() as messages:
            async for message in messages:
                event = json.loads(message.body.decode("utf-8"))
                received_count += 1

                st = stores.setdefault(event["store_id"], new_store_stats())

                if event["status"] == "rejected":
                    st["rejected"] += 1
                else:
                    t = event["type"]
                    if t == "purchase":
                        st["purchase_applied"] += 1
                        st["points_accrued"] += event["points_delta"]
                    elif t == "return":
                        st["return_applied"] += 1
                        st["points_returned"] += abs(event["points_delta"])
                    elif t == "redeem":
                        st["redeem_applied"] += 1
                        st["points_redeemed"] += abs(event["points_delta"])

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


@app.get("/stores")
async def get_stores():
    return [{"store_id": sid, **st} for sid, st in stores.items()]


@app.get("/stores/{store_id}")
async def get_store(store_id: str):
    if store_id not in stores:
        raise HTTPException(404)
    return {"store_id": store_id, **stores[store_id]}


@app.get("/stats")
async def stats():
    return {"received": received_count}
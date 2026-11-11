import os
from decimal import Decimal
from typing import Literal

import aio_pika
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

DATABASE_URL = os.environ["DATABASE_URL"]
RABBITMQ_URL = os.environ["RABBITMQ_URL"]

engine = create_async_engine(DATABASE_URL)
app = FastAPI()


class OperationIn(BaseModel):
    operation_id: str
    type: Literal["purchase", "return", "redeem"]
    customer_id: str
    store_id: str
    check_number: str
    occurred_at: str
    amount: Decimal | None = None
    points: int | None = None


@app.post("/operations", status_code=202)
async def create_operation(op: OperationIn):
    if op.type in ("purchase", "redeem"):
        if op.amount is None or op.amount <= 0:
            raise HTTPException(422, "Сумма должна быть положительной")
    if op.type == "return":
        if op.amount is not None:
            raise HTTPException(422, "Сумма не указывается для возврата")
        if op.points is not None:
            raise HTTPException(422, "Баллы не указываются для возврата")
    if op.type == "redeem":
        if op.points is None or op.points <= 0:
            raise HTTPException(422, "Баллы должны быть положительными")
    if op.type == "purchase":
        if op.points is not None:
            raise HTTPException(422, "Баллы не указываются для покупки")

    try:
        await publish_operation(op)
    except Exception:
        raise HTTPException(503, "Брокер не подтвердил публикацию")

    return {"operation_id": op.operation_id}


@app.get("/operations/{operation_id}")
async def get_operation(operation_id: str):
    async with engine.connect() as conn:
        row = await conn.execute(
            text(
                "SELECT operation_id, status, points_delta, balance_after, reject_reason "
                "FROM operations WHERE operation_id = :id"
            ),
            {"id": operation_id},
        )
        row = row.mappings().first()
    if row is None:
        raise HTTPException(404)
    return dict(row)


@app.get("/accounts/{customer_id}")
async def get_account(customer_id: str):
    async with engine.connect() as conn:
        acc = await conn.execute(
            text("SELECT customer_id, balance FROM accounts WHERE customer_id = :id"),
            {"id": customer_id},
        )
        acc = acc.mappings().first()
        if acc is None:
            raise HTTPException(404)

        ops = await conn.execute(
            text(
                "SELECT operation_id, type, status, points_delta, balance_after, "
                "reject_reason, processed_at "
                "FROM operations WHERE customer_id = :id "
                "ORDER BY processed_at DESC LIMIT 20"
            ),
            {"id": customer_id},
        )
        ops = [dict(r) for r in ops.mappings()]

    return {"customer_id": customer_id, "balance": acc["balance"], "operations": ops}


@app.get("/health")
async def health():
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return {"status": "ok"}
    except Exception:
        raise HTTPException(503)


async def publish_operation(op: OperationIn):
    connection = await aio_pika.connect_robust(RABBITMQ_URL)
    async with connection:
        channel = await connection.channel(
            publisher_confirms=True, on_return_raises=True
        )
        exchange = await channel.declare_exchange(
            "loyalty", aio_pika.ExchangeType.DIRECT, durable=True
        )
        queue = await channel.declare_queue(
            "operations", durable=True, arguments={"x-queue-type": "quorum"}
        )
        await queue.bind(exchange, routing_key="operation")

        message = aio_pika.Message(
            body=op.model_dump_json().encode("utf-8"),
            content_type="application/json",
            message_id=op.operation_id,
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
        )
        await exchange.publish(message, routing_key="operation", mandatory=True)
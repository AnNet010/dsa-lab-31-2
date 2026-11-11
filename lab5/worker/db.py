import os
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.orm import DeclarativeBase

# ДОБАВИТЬ ВОТ ЭТУ СТРОКУ:
DATABASE_URL = os.environ["DATABASE_URL"]

# Дальше ваш код:
engine = create_async_engine(DATABASE_URL)

class Base(DeclarativeBase):
    pass

async def create_tables():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
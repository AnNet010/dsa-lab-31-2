from sqlalchemy import text

from app.db import Base, engine
from app.models import History, PurchaseRequest


def main():
    Base.metadata.create_all(engine, tables=[PurchaseRequest.__table__, History.__table__])
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            conn.execute(text("""
                CREATE OR REPLACE FUNCTION prevent_history_changes()
                RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN
                    RAISE EXCEPTION 'History is append-only';
                END;
                $$;
            """))
            conn.execute(text("DROP TRIGGER IF EXISTS history_immutable ON purchase_history"))
            conn.execute(text("""
                CREATE TRIGGER history_immutable
                BEFORE UPDATE OR DELETE OR TRUNCATE ON purchase_history
                FOR EACH STATEMENT EXECUTE FUNCTION prevent_history_changes();
            """))


if __name__ == "__main__":
    main()
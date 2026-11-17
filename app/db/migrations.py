"""Small additive, idempotent schema migration for SQLite and PostgreSQL."""
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine
from app.db.base import Base

def migrate_schema(engine: Engine) -> None:
    # New tables are created without touching existing rows or tables.
    Base.metadata.create_all(bind=engine)
    additions = {
        "customers": {
            "marketing_opt_in": "BOOLEAN NOT NULL DEFAULT FALSE",
            "marketing_consent_at": "TIMESTAMP NULL",
        },
        "products": {
            "image_url": "VARCHAR(500) NULL",
            "nutrition_serving_size": "VARCHAR(80) NULL",
            "nutrition_energy_kcal": "NUMERIC(12,3) NULL",
            "nutrition_protein_g": "NUMERIC(12,3) NULL",
            "nutrition_carbs_g": "NUMERIC(12,3) NULL",
            "nutrition_fat_g": "NUMERIC(12,3) NULL",
            "nutrition_fiber_g": "NUMERIC(12,3) NULL",
            "nutrition_source": "VARCHAR(500) NULL",
            "nutrition_verified": "BOOLEAN NOT NULL DEFAULT FALSE",
            "nutrition_verified_at": "TIMESTAMP NULL",
        },
        "notifications": {
            "sent_at": "TIMESTAMP NULL",
            "last_error": "VARCHAR(500) NULL",
            "attempt_count": "INTEGER NOT NULL DEFAULT 0",
            "sending_started_at": "TIMESTAMP NULL",
        },
    }
    with engine.begin() as conn:
        if engine.dialect.name == "sqlite":
            conn.execute(text("INSERT OR IGNORE INTO marketing_worker_leases (id) VALUES ('global')"))
        else:
            conn.execute(text("INSERT INTO marketing_worker_leases (id) VALUES ('global') ON CONFLICT (id) DO NOTHING"))
        inspector = inspect(conn)
        tables = set(inspector.get_table_names())
        for table, columns in additions.items():
            if table not in tables:
                continue
            present = {col["name"] for col in inspect(conn).get_columns(table)}
            for name, ddl in columns.items():
                if name not in present:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
                    present.add(name)

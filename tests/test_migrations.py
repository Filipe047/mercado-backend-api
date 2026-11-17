from sqlalchemy import create_engine, inspect, text
from app.db.migrations import migrate_schema
from app.models import entities as _entities


def test_additive_migration_preserves_legacy_rows_and_is_idempotent():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE customers (id VARCHAR(32) PRIMARY KEY, card_id VARCHAR(32), name VARCHAR(160), email VARCHAR(254), phone VARCHAR(40), since DATE, spend NUMERIC(14,2), visits INTEGER, favorite VARCHAR(80), status VARCHAR(16))"))
        conn.execute(text("CREATE TABLE products (id VARCHAR(32) PRIMARY KEY, name VARCHAR(160), category VARCHAR(80), price NUMERIC(14,2), unit VARCHAR(40), icon VARCHAR(40), tone VARCHAR(40), active BOOLEAN)"))
        conn.execute(text("INSERT INTO customers (id,card_id,name,email,phone,since,spend,visits,favorite,status) VALUES ('CLI-OLD','CARD-OLD','Cliente antigo','old@example.com','12345678','2020-01-01',0,0,'Sem histórico','Novo')"))
    migrate_schema(engine)
    migrate_schema(engine)
    inspector = inspect(engine)
    customer_cols = {c["name"] for c in inspector.get_columns("customers")}
    product_cols = {c["name"] for c in inspector.get_columns("products")}
    assert {"marketing_opt_in", "marketing_consent_at"} <= customer_cols
    assert {"image_url", "nutrition_serving_size", "nutrition_energy_kcal", "nutrition_protein_g", "nutrition_carbs_g", "nutrition_fat_g", "nutrition_fiber_g"} <= product_cols
    with engine.connect() as conn:
        legacy = conn.execute(text("SELECT id, marketing_opt_in FROM customers WHERE id='CLI-OLD'")).one()
        assert legacy.id == "CLI-OLD" and legacy.marketing_opt_in in (0, False)
        tables = set(inspect(conn).get_table_names())
        assert "notifications" in tables
        assert "product_categories" in tables
        assert {"marketing_generation_batches", "marketing_messages", "marketing_delivery_batches", "marketing_queue"} <= tables

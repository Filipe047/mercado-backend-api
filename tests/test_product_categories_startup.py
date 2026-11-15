from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from fastapi.testclient import TestClient

from app.db.seed import CATEGORIES
from app.models.entities import (
    BarcodeRecord, Customer, MonthlyDemand, Product, ProductCategory,
    Purchase, PurchaseItem, StockMovement, StockRecord, Supplier,
)


def test_startup_always_seeds_only_categories_when_demo_seed_is_disabled(tmp_path, monkeypatch):
    from app import main

    database_engine = create_engine(f"sqlite:///{tmp_path / 'categories.sqlite'}")
    monkeypatch.setattr(main, "engine", database_engine)
    monkeypatch.setattr(main, "SessionLocal", sessionmaker(bind=database_engine, expire_on_commit=False))
    monkeypatch.setattr(main.settings, "seed_on_startup", False)
    monkeypatch.setattr(main.settings, "secret_key", "test-startup-secret-key-with-at-least-32-characters")
    monkeypatch.setattr(main.settings, "admin_email", "admin@example.test")
    monkeypatch.setattr(main.settings, "admin_password", "test-only-admin-password-123!")
    monkeypatch.setattr(main.settings, "notification_scheduler_enabled", False)

    for _ in range(2):
        with TestClient(main.app):
            pass

    with sessionmaker(bind=database_engine)() as db:
        rows = db.scalars(select(ProductCategory).order_by(ProductCategory.position)).all()
        assert [row.name for row in rows] == CATEGORIES
        assert len(rows) == 28
        assert db.scalar(select(func.count()).select_from(Customer)) == 0
        assert db.scalar(select(func.count()).select_from(Supplier)) == 0
        assert db.scalar(select(func.count()).select_from(Product)) == 0
        assert db.scalar(select(func.count()).select_from(Purchase)) == 0
        assert db.scalar(select(func.count()).select_from(PurchaseItem)) == 0
        assert db.scalar(select(func.count()).select_from(StockRecord)) == 0
        assert db.scalar(select(func.count()).select_from(BarcodeRecord)) == 0
        assert db.scalar(select(func.count()).select_from(StockMovement)) == 0
        assert db.scalar(select(func.count()).select_from(MonthlyDemand)) == 0
    database_engine.dispose()

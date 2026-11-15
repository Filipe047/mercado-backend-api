from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.db.seed import seed_database
from app.models import entities  # noqa: F401

Base.metadata.create_all(bind=engine)
with SessionLocal() as db:
    inserted = seed_database(db)
print("Esquema criado. " + ("Seeds de demonstração inseridos." if inserted else "Banco já contém dados; seed ignorado."))

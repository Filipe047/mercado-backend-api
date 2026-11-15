from app.db.session import SessionLocal
from app.db.seed import seed_database

with SessionLocal() as db:
    inserted = seed_database(db)
print("Seeds inseridos." if inserted else "Base já populada; nenhuma alteração feita.")

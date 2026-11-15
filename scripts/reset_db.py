"""Reset manual e destrutivo do banco configurado em DATABASE_URL."""
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.db.seed import seed_database
from app.models import entities  # noqa: F401

confirm = input("Isto apagará TODAS as tabelas de DATABASE_URL. Escreva RESET para continuar: ")
if confirm != "RESET":
    raise SystemExit("Cancelado; nenhum dado alterado.")
Base.metadata.drop_all(bind=engine)
Base.metadata.create_all(bind=engine)
with SessionLocal() as db:
    seed_database(db)
print("Base recriada e preenchida com dados de demonstração.")

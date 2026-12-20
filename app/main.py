from contextlib import asynccontextmanager, suppress
import asyncio
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import analytics, assistant, auth, catalog, customers, demand, sales, suppliers
from app.api import marketing as marketing_api
from app.core.config import settings
from app.db.migrations import migrate_schema
from app.db.seed import seed_database, seed_product_categories
from app.db.session import SessionLocal, engine
from app.models import entities as _entities  # register ORM tables before migration

logger = logging.getLogger(__name__)


def _process_marketing_queue_once() -> dict | None:
    from app.services.marketing import process_queue_once
    with SessionLocal() as db:
        return process_queue_once(db)


async def _marketing_worker_loop(stop_event: asyncio.Event) -> None:
    while not stop_event.is_set():
        try:
            result = await asyncio.to_thread(_process_marketing_queue_once)
        except Exception:
            logger.exception("Falha ao processar a fila de Mensagens Inteligentes")
            result = None
        try:
            await asyncio.wait_for(
                stop_event.wait(), timeout=(result or {}).get("intervalSeconds", settings.marketing_worker_poll_seconds)
            )
        except asyncio.TimeoutError:
            pass


@asynccontextmanager
async def lifespan(_: FastAPI):
    if not settings.security_configured:
        raise RuntimeError(
            "Configuração insegura: defina SECRET_KEY com pelo menos 32 caracteres, "
            "ADMIN_EMAIL válido e ADMIN_PASSWORD com pelo menos 12 caracteres antes de iniciar a API."
        )
    migrate_schema(engine)
    with SessionLocal() as db:
        seed_product_categories(db)
    if settings.seed_on_startup:
        with SessionLocal() as db:
            seed_database(db)

    stop_event: asyncio.Event | None = None
    worker_task: asyncio.Task[None] | None = None
    if settings.marketing_worker_enabled:
        if settings.smtp_configured:
            from app.services.marketing import recover_interrupted_sends
            with SessionLocal() as db:
                recover_interrupted_sends(db)
            stop_event = asyncio.Event()
            worker_task = asyncio.create_task(_marketing_worker_loop(stop_event))
            logger.info("Worker sequencial de Mensagens Inteligentes activado")
        else:
            logger.warning(
                "Worker de marketing solicitado, mas não iniciado: configure SMTP_HOST, SMTP_PORT, SMTP_USER e SMTP_PASSWORD"
            )

    try:
        yield
    finally:
        if stop_event is not None:
            stop_event.set()
        if worker_task is not None:
            worker_task.cancel()
            with suppress(asyncio.CancelledError):
                await worker_task


app = FastAPI(
    title=settings.app_name,
    description=(
        "API REST do SmartBuy — contrato alinhado aos modelos Angular (Kz/AOA). "
        "A base é criada vazia; dados de demonstração só são carregados por opção explícita. "
        "O assistente usa tools de leitura e provider LLM opcional, sem execução de SQL pelo modelo."
    ),
    version="1.0.0",
    openapi_url="/openapi.json",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
for module in (
    auth,
    customers,
    catalog,
    sales,
    suppliers,
    demand,
    analytics,
    assistant,
    marketing_api,
):
    app.include_router(module.router, prefix=settings.api_prefix)


@app.get("/", tags=["Sistema"])
def root():
    return {"service": settings.app_name, "docs": "/docs", "health": f"{settings.api_prefix}/health"}

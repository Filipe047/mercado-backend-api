from contextlib import asynccontextmanager, suppress
import asyncio
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import analytics, assistant, auth, catalog, customers, demand, sales, suppliers
from app.api import notifications as notifications_api
from app.core.config import settings
from app.db.migrations import migrate_schema
from app.db.seed import seed_database, seed_product_categories
from app.db.session import SessionLocal, engine
from app.models import entities as _entities  # register ORM tables before migration

logger = logging.getLogger(__name__)


def _process_notification_cycle() -> None:
    from app.services.notifications import (
        dispatch_due_notifications,
        materialize_due_dynamic_recommendations,
    )

    with SessionLocal() as db:
        materialize_due_dynamic_recommendations(db)
        dispatch_due_notifications(db)


async def _notification_loop(stop_event: asyncio.Event) -> None:
    while not stop_event.is_set():
        try:
            await asyncio.to_thread(_process_notification_cycle)
        except Exception:
            logger.exception("Falha ao processar a fila de notificações")
        try:
            await asyncio.wait_for(
                stop_event.wait(), timeout=settings.notification_scheduler_interval_seconds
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
    scheduler_task: asyncio.Task[None] | None = None
    if settings.notification_scheduler_enabled:
        if settings.smtp_configured:
            stop_event = asyncio.Event()
            scheduler_task = asyncio.create_task(_notification_loop(stop_event))
            logger.info("Scheduler de notificações activado")
        else:
            logger.warning(
                "Scheduler solicitado, mas não iniciado: configure SMTP_HOST, SMTP_PORT, SMTP_USER e SMTP_PASSWORD"
            )

    try:
        yield
    finally:
        if stop_event is not None:
            stop_event.set()
        if scheduler_task is not None:
            scheduler_task.cancel()
            with suppress(asyncio.CancelledError):
                await scheduler_task


app = FastAPI(
    title=settings.app_name,
    description=(
        "API REST do Mercado — contrato alinhado aos modelos Angular (Kz/AOA). "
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
    notifications_api,
):
    app.include_router(module.router, prefix=settings.api_prefix)


@app.get("/", tags=["Sistema"])
def root():
    return {"service": settings.app_name, "docs": "/docs", "health": f"{settings.api_prefix}/health"}

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import auth, chama, health, ledger, payments, rto
from app.core.config import get_settings


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Alternative Financing & Rent-to-Own Ledger API",
        version="0.1.0",
    )
    # Note: request bodies are never logged (they may contain phone numbers/passwords).
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(ledger.router)
    app.include_router(payments.router)
    app.include_router(rto.router)
    app.include_router(chama.router)
    app.include_router(chama.payees_router)
    return app


app = create_app()

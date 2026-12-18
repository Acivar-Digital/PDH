"""Main entrypoint for Pydantic Telegram Council.

Sets up FastAPI application, Logfire observability, lifespan webhook sync,
and route endpoints.
"""

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import logfire
from fastapi import FastAPI

from api.webhooks import router as webhooks_router
from core.config import settings
from core.controls import CONTROL_SHEET
from core.telegram import set_webhook

logger = logging.getLogger(__name__)

# Configure Logfire observability
if settings.LOGFIRE_SEND_TO_LOGFIRE or settings.LOGFIRE_TOKEN:
    logfire.configure(
        service_name=settings.LOGFIRE_SERVICE_NAME,
        token=settings.LOGFIRE_TOKEN or None,
        send_to_logfire=settings.LOGFIRE_SEND_TO_LOGFIRE,
    )
else:
    logfire.configure(
        service_name=settings.LOGFIRE_SERVICE_NAME,
        send_to_logfire=False,
    )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Lifespan manager for FastAPI application."""
    if settings.TELEGRAM_WEBHOOK_URL and settings.TELEGRAM_BOT_TOKEN:
        logger.info(
            "Syncing Telegram webhook during startup: %s",
            settings.TELEGRAM_WEBHOOK_URL,
        )
        try:
            result = await set_webhook(
                bot_token=settings.TELEGRAM_BOT_TOKEN,
                url=settings.TELEGRAM_WEBHOOK_URL,
                secret_token=settings.TELEGRAM_WEBHOOK_SECRET or None,
            )
            logger.info("Telegram webhook synced successfully: %s", result)
        except Exception as e:
            logger.error("Failed to sync Telegram webhook on startup: %s", e)
    yield


app = FastAPI(
    title="Pydantic Telegram Council",
    description="Multi-agent deliberative council system over Telegram",
    version="0.1.0",
    lifespan=lifespan,
)

# Instrument FastAPI with Logfire
logfire.instrument_fastapi(app)

# Include webhook router
app.include_router(webhooks_router)


@app.get("/health")
async def health_check() -> dict[str, str]:
    """Health check endpoint."""
    return {"status": "healthy"}


@app.get("/health/models")
async def health_models_check() -> dict[str, object]:
    """Audit connectivity and latency to configured Council model facades."""
    import time

    from pydantic_ai import Agent

    results: dict[str, object] = {}
    for role in ["creator_model", "contrarian_model", "synthesizer_model"]:
        model = getattr(CONTROL_SHEET, role)
        agent = Agent(model, instructions="Respond with exactly 'PONG'.")
        start = time.time()
        try:
            res = await agent.run("PING")
            latency = time.time() - start
            results[role] = {
                "model": model.model_name,
                "status": "ready",
                "latency_sec": round(latency, 2),
                "response": str(res.output).strip(),
            }
        except Exception as exc:
            results[role] = {
                "model": model.model_name,
                "status": "failed",
                "error": str(exc),
            }
    return {"status": "ok", "models": results}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)

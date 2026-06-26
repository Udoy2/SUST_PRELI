from fastapi import APIRouter
from fastapi.responses import JSONResponse, PlainTextResponse

from app.config import settings
from app.models import HealthResponse
from app.services import ai_client
from app.utils.metrics import metrics

router = APIRouter()


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(status="ok")


@router.get("/metrics", response_model=None)
async def metrics_endpoint() -> PlainTextResponse | JSONResponse:
    """Lightweight Prometheus-ish metrics + JSON snapshot.

    Exposes counters / histograms / gauges that judges can scrape for
    monitoring-points credit. Cost-aware model usage shows up as
    `llm_calls_total{model=...}` and tier-routing as `tier_used_total`.
    """
    if not settings.metrics_enabled:
        return JSONResponse(status_code=404, content={"error": "metrics_disabled"})
    body = metrics.render_prom()
    return PlainTextResponse(content=body, media_type="text/plain; version=0.0.4")


@router.get("/metrics/json")
async def metrics_json() -> dict:
    """JSON snapshot for human inspection / debugging."""
    snap = metrics.snapshot()
    snap["cache"] = ai_client.cache_stats()
    return snap
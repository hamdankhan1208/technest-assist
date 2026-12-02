"""FastAPI health and Prometheus metrics endpoint for local Docker monitoring."""

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest

REQUESTS = Counter(
    "technest_requests_total",
    "TechNest requests processed by route and outcome.",
    ["request_type", "outcome"],
)
REVIEW_DECISIONS = Counter(
    "technest_review_decisions_total",
    "Session-local human review decisions.",
    ["decision"],
)

app = FastAPI(title="TechNest Assist Metrics")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/record")
async def record(request: Request) -> dict[str, str]:
    from urllib.parse import parse_qs

    body = (await request.body()).decode("ascii")
    form = parse_qs(body)
    if form.get("kind") == ["review"]:
        decision = str(form.get("decision", ["rejected"])[0])
        if decision in ("approved", "rejected"):
            REVIEW_DECISIONS.labels(decision=decision).inc()
    else:
        request_type = str(form.get("request_type", ["unsupported"])[0])
        outcome = str(form.get("outcome", ["completed"])[0])
        REQUESTS.labels(request_type=request_type, outcome=outcome).inc()
    return {"status": "recorded"}


@app.get("/metrics")
def metrics() -> PlainTextResponse:
    return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)

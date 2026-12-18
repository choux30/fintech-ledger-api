from uuid import uuid4

from fastapi import FastAPI, Request

from app import errors
from app.routers import accounts, audit, entries, reconciliation
from app.schemas import Error

prefix = "/api/v1"
app = FastAPI(
    title="Fintech Ledger API",
    version="0.1.0",
    description="Synthetic USD ledger. Authorize with a reader or writer key. Writes require a writer key and a unique Idempotency-Key. Reuse that key only for retries within 24 hours.",
    responses={n: {"model": Error} for n in (400, 401, 403, 404, 409, 422, 500)},
)
errors.install(app)


@app.middleware("http")
async def request_id(request: Request, call_next):
    request.state.request_id = str(uuid4())
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    return response


for router in (accounts.router, entries.router, audit.router, reconciliation.router):
    app.include_router(router, prefix=prefix)


@app.get(prefix + "/health", tags=["Operations"])
def health():
    """Public process liveness only."""
    return {"status": "ok"}


generate_schema = app.openapi


def schema():
    doc = generate_schema()
    for path in doc["paths"].values():
        for param in path.get("post", {}).get("parameters", []):
            if param["name"] == "Idempotency-Key":
                param.update(
                    required=True,
                    schema={"type": "string", "minLength": 1, "maxLength": 128},
                    example="9f1c2e7a-3b4d-4e5f-8a9b-0c1d2e3f4a5b",
                )
    return doc


app.openapi = schema

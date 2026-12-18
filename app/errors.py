import logging

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException


class Problem(Exception):
    def __init__(self, status, code, message, **details):
        self.status = status
        self.error = {"code": code, "message": message, "details": details}
        super().__init__(message)


def install(app: FastAPI):
    @app.exception_handler(Problem)
    async def problem(request, exc):
        headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else {}
        return JSONResponse({"error": exc.error}, exc.status, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        issues = [
            {"field": ".".join(map(str, e["loc"])), "reason": e["type"]} for e in exc.errors()
        ]
        malformed = any(i["reason"] == "json_invalid" for i in issues)
        return await problem(
            request,
            Problem(
                400 if malformed else 422,
                "malformed_json" if malformed else "invalid_request",
                "Check the request fields.",
                issues=issues,
            ),
        )

    @app.exception_handler(HTTPException)
    async def http_exception(request, exc):
        return await problem(request, Problem(exc.status_code, "http_error", str(exc.detail)))

    @app.exception_handler(SQLAlchemyError)
    @app.exception_handler(Exception)
    async def internal(request, exc):
        logging.getLogger(__name__).error(
            "Request %s failed (%s)", request.state.request_id, type(exc).__name__
        )
        return await problem(
            request, Problem(500, "internal_error", "The request could not be completed.")
        )

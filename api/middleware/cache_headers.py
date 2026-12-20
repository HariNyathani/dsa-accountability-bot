"""HTTP cache policy for explicitly public, anonymous GET routes."""

from dataclasses import dataclass

from fastapi import Request, Response
from starlette.datastructures import State

PUBLIC_MAX_AGE = 60


@dataclass(frozen=True)
class PublicCache:
    state: State
    response: Response


def public_cache(request: Request, response: Response) -> PublicCache | None:
    response.headers.add_vary_header("Cookie, Authorization")
    if "authorization" in request.headers or "dsa_session" in request.cookies:
        response.headers["Cache-Control"] = "private, no-store"
        return None
    response.headers["Cache-Control"] = f"public, max-age={PUBLIC_MAX_AGE}"
    return PublicCache(request.app.state, response)

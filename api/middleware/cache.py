"""Bounded, per-application caches for explicitly public FastAPI reads."""

from functools import wraps
from time import monotonic

from cachetools import TTLCache

from api.middleware.cache_headers import PUBLIC_MAX_AGE, PublicCache


def cached_route(ttl: int = PUBLIC_MAX_AGE, maxsize: int = 128):
    """Cache only anonymous calls with primitive, resolved query arguments."""
    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            context = kwargs.get("_cache")
            if not isinstance(context, PublicCache) or args:
                return await func(*args, **kwargs)
            key = tuple(sorted((k, v) for k, v in kwargs.items() if k != "_cache"))
            if any(type(value) not in (str, int) for _, value in key):
                return await func(*args, **kwargs)

            # Never retain the request, response or credentials in the cache.
            state = context.state
            if not hasattr(state, "public_route_caches"):
                state.public_route_caches = {}
            caches = state.public_route_caches
            if func not in caches:
                caches[func] = TTLCache(maxsize=maxsize, ttl=ttl, timer=monotonic)
            cache = caches[func]
            hit = cache.get(key)
            if hit is not None:
                created, result = hit
                # Downstream caches must not restart the freshness window.
                context.response.headers["Age"] = str(int(monotonic() - created))
                return result

            result = await func(*args, **kwargs)
            cache[key] = (monotonic(), result)
            return result

        return wrapper
    return decorator

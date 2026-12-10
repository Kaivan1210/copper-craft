from functools import wraps

from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import render


def get_client_ip(request) -> str:
    """Extract client IP address safely."""
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "unknown")


def rate_limit(
    key_prefix: str,
    max_requests: int = 10,
    window_seconds: int = 300,
    methods: tuple[str, ...] = ("POST",),
):
    """
    Lightweight cache-backed rate limiter protecting sensitive endpoints
    against brute-force login, coupon enumeration, and form spam.
    """

    def decorator(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if request.method not in methods:
                return view_func(request, *args, **kwargs)

            ip = get_client_ip(request)
            cache_key = f"rl:{key_prefix}:{ip}"
            count = cache.get(cache_key)
            if count is None:
                cache.set(cache_key, 1, timeout=window_seconds)
            elif count >= max_requests:
                if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                    return JsonResponse(
                        {
                            "ok": False,
                            "status": "error",
                            "message": "Too many requests. Please wait a few minutes.",
                        },
                        status=429,
                    )
                return render(request, "errors/429.html", status=429)
            else:
                try:
                    cache.incr(cache_key)
                except ValueError:
                    cache.set(cache_key, count + 1, timeout=window_seconds)

            return view_func(request, *args, **kwargs)

        return _wrapped

    return decorator

"""Security headers for every API response (pure ASGI, so streaming/SSE is untouched)."""

from starlette.types import ASGIApp, Message, Receive, Scope, Send

_DOC_PATHS = ("/docs", "/openapi.json")


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp, *, hsts: bool) -> None:
        self.app = app
        self.hsts = hsts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        is_docs = scope.get("path", "").startswith(_DOC_PATHS)

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {k.lower() for k, _ in headers}

                def add(name: bytes, value: bytes) -> None:
                    if name not in present:  # never override a route's deliberate choice (e.g. SSE Cache-Control)
                        headers.append((name, value))

                add(b"x-content-type-options", b"nosniff")
                add(b"x-frame-options", b"DENY")
                add(b"referrer-policy", b"no-referrer")
                add(b"cache-control", b"no-store")
                if not is_docs:  # the dev-only Swagger page needs inline scripts and a CDN
                    add(b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'")
                if self.hsts:
                    add(b"strict-transport-security", b"max-age=63072000; includeSubDomains")
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)

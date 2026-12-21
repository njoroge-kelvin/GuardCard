# Transport security

## TLS

The application speaks plain HTTP and expects TLS to be terminated by a reverse proxy or load balancer
(nginx, ALB, Cloudflare...). Requirements for that layer:

- TLS 1.2 minimum, TLS 1.3 preferred; no TLS 1.0/1.1, no SSLv3. Modern AEAD cipher suites only.
- Redirect HTTP to HTTPS. Do not expose the application port directly.
- Run uvicorn with `--proxy-headers --forwarded-allow-ips=<proxy ip>` so client addresses (used for rate limits
  and access logs) come from `X-Forwarded-For`, and only from the proxy you trust.
- Cap request bodies at the proxy (`client_max_body_size`), because bodies without a `Content-Length` header are
  not covered by the application-level limit.
- Use TLS from the application to PostgreSQL (`?ssl=require` on the asyncpg URL) and to S3 (the default).

## Headers set by the application

| Header | Value |
| --- | --- |
| `Strict-Transport-Security` | `max-age=63072000; includeSubDomains` when `ENVIRONMENT=production` (or `HSTS_ENABLED=true`) |
| `X-Content-Type-Options` | `nosniff` |
| `X-Frame-Options` | `DENY` |
| `Referrer-Policy` | `no-referrer` |
| `Cache-Control` | `no-store` (responses may contain card metadata or evidence) |
| `Content-Security-Policy` | `default-src 'none'; frame-ancestors 'none'` on API paths |
| `X-Request-ID` | request correlation id (echoed from the client if supplied, otherwise generated) |

HSTS is off outside production: browsers cache it, and a developer pinning `localhost` to HTTPS is a nuisance.
Add `preload` only once every subdomain is HTTPS-only.

## CORS

`BACKEND_CORS_ORIGINS` is an allow-list. A wildcard is refused when `ENVIRONMENT=production`.

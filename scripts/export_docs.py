"""Generate docs/API.md and docs/guardcard.postman_collection.json from the live OpenAPI schema.

python scripts/export_docs.py          # rewrite the files
python scripts/export_docs.py --check  # exit 1 if they are stale (used by CI)
"""

import json
import os
import sys
from pathlib import Path

os.environ.setdefault("ENVIRONMENT", "development")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import app

ROOT = Path(__file__).resolve().parents[1]
METHODS = ("get", "post", "put", "patch", "delete")


def _ops(spec):
    for path, item in spec["paths"].items():
        for method in METHODS:
            if method in item:
                yield path, method, item[method]


def _schema_ref(spec, node):
    if not node:
        return None
    ref = node.get("$ref") or (node.get("items") or {}).get("$ref")
    return ref.rsplit("/", 1)[-1] if ref else node.get("type")


def api_markdown(spec) -> str:
    out = [
        f"# {spec['info']['title']} API",
        "",
        "Generated from the OpenAPI schema by `scripts/export_docs.py`; do not edit by hand. "
        "Interactive docs are served at `/docs` (Swagger UI) and `/redoc`, and the raw schema at `/openapi.json`.",
        "",
        "Authentication: `POST /api/v1/auth/login` returns an access and a refresh token. Send the access token as "
        '`Authorization: Bearer <token>`. Errors use `{"detail": ...}`; validation errors (422) never echo the '
        "submitted values, so a PAN sent in the wrong field is not reflected back.",
        "",
    ]
    by_tag: dict[str, list] = {}
    for path, method, op in _ops(spec):
        by_tag.setdefault((op.get("tags") or ["other"])[0], []).append((path, method, op))
    for tag, ops in by_tag.items():
        out += [f"## {tag}", ""]
        for path, method, op in ops:
            out.append(f"### `{method.upper()} {path}`")
            out.append("")
            out.append(f"**{op.get('summary', '')}**")
            if op.get("description"):
                out += ["", op["description"].strip()]
            body = (op.get("requestBody") or {}).get("content", {})
            for ctype, c in body.items():
                out += ["", f"Request body: `{ctype}` (`{_schema_ref(spec, c.get('schema'))}`)"]
            params = [p for p in op.get("parameters", [])]
            if params:
                out += ["", "| Parameter | In | Required |", "| --- | --- | --- |"]
                out += [
                    f"| `{p['name']}` | {p['in']} | {'yes' if p.get('required') else 'no'} |"
                    for p in params
                ]
            out += ["", "Responses: " + ", ".join(f"`{code}`" for code in op["responses"]), ""]
    return "\n".join(out).rstrip() + "\n"


def postman(spec) -> dict:
    folders: dict[str, list] = {}
    for path, method, op in _ops(spec):
        url_path = [p for p in path.strip("/").split("/") if p]
        url_path = [f":{p[1:-1]}" if p.startswith("{") else p for p in url_path]
        req = {
            "name": op.get("summary", f"{method.upper()} {path}"),
            "request": {
                "method": method.upper(),
                "header": [{"key": "Content-Type", "value": "application/json"}],
                "url": {
                    "raw": "{{baseUrl}}/" + "/".join(url_path),
                    "host": ["{{baseUrl}}"],
                    "path": url_path,
                    "variable": [
                        {"key": p[1:], "value": ""} for p in url_path if p.startswith(":")
                    ],
                },
            },
        }
        if (
            not path.endswith("/health")
            and "/auth/login" not in path
            and "/auth/register" not in path
        ):
            req["request"]["auth"] = {
                "type": "bearer",
                "bearer": [{"key": "token", "value": "{{accessToken}}", "type": "string"}],
            }
        if "/auth/login" in path:
            req["request"]["header"] = [
                {"key": "Content-Type", "value": "application/x-www-form-urlencoded"}
            ]
            req["request"]["body"] = {
                "mode": "urlencoded",
                "urlencoded": [
                    {"key": "username", "value": "{{email}}"},
                    {"key": "password", "value": "{{password}}"},
                ],
            }
            req["event"] = [
                {
                    "listen": "test",
                    "script": {
                        "type": "text/javascript",
                        "exec": [
                            "const j = pm.response.json();",
                            "if (j.access_token) { pm.collectionVariables.set('accessToken', j.access_token); "
                            "pm.collectionVariables.set('refreshToken', j.refresh_token); }",
                        ],
                    },
                }
            ]
        elif (op.get("requestBody") or {}).get("content", {}).get("application/json"):
            req["request"]["body"] = {
                "mode": "raw",
                "raw": "{}",
                "options": {"raw": {"language": "json"}},
            }
        folders.setdefault((op.get("tags") or ["other"])[0], []).append(req)
    return {
        "info": {
            "name": spec["info"]["title"],
            "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
        },
        "variable": [
            {"key": "baseUrl", "value": "http://localhost:8000"},
            {"key": "email", "value": ""},
            {"key": "password", "value": ""},
            {"key": "accessToken", "value": ""},
            {"key": "refreshToken", "value": ""},
        ],
        "item": [{"name": name, "item": items} for name, items in folders.items()],
    }


def main() -> int:
    spec = app.openapi()
    outputs = {
        ROOT / "docs" / "API.md": api_markdown(spec),
        ROOT / "docs" / "guardcard.postman_collection.json": json.dumps(postman(spec), indent=2)
        + "\n",
    }
    stale = []
    for path, text in outputs.items():
        if "--check" in sys.argv:
            if not path.exists() or path.read_text() != text:
                stale.append(str(path.relative_to(ROOT)))
        else:
            path.write_text(text)
    if stale:
        print("stale (run python scripts/export_docs.py):", ", ".join(stale))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

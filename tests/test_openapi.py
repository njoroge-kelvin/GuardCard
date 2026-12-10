async def test_every_operation_is_documented(client):
    spec = (await client.get("/openapi.json")).json()
    assert spec["info"]["title"] and spec["paths"]
    missing = []
    for path, ops in spec["paths"].items():
        for method, op in ops.items():
            if not (op.get("summary") and op.get("tags") and op.get("responses")):
                missing.append(f"{method.upper()} {path}")
    assert not missing, missing


async def test_authenticated_operations_document_auth_errors(client):
    spec = (await client.get("/openapi.json")).json()
    op = spec["paths"]["/api/v1/disputes"]["get"]
    assert {"401", "429"} <= set(op["responses"])


async def test_spec_has_no_pan_or_cvv_response_fields(client):
    spec = (await client.get("/openapi.json")).json()
    for name, schema in spec["components"]["schemas"].items():
        if name.endswith(("Out", "Response")):
            assert not {"pan", "cvv", "cvc"} & set(schema.get("properties", {})), name

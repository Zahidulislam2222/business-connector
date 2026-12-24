"""Makes contract/openapi.json from api/wire.py and api/routes.py. Both apps are written against that file."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel
from pydantic.json_schema import models_json_schema

from . import wire
from .routes import ADDRESSES, Address

CONTRACT = Path(__file__).resolve().parent.parent / "contract"
REF = "#/components/schemas/{model}"
ABOUT = """The API of the Business Connector apps for Android, iPhone and Windows.

Every request needs three headers. `Authorization: DPoP <access token>`. `DPoP: <proof>`, a JWT signed with the
device's own P-256 key as in RFC 9449, new for every request. `X-App-Version: android/12`, the platform
(`android`, `ios` or `windows`) and the whole-number version of the app; below the lowest supported version the
answer is 426 `update_needed`.

A problem is always a `Problem` object. Its `error` is a stable code and the app chooses its words by it:
401 `sign_in_again`, `bad_proof`, or `clock_is_off` with `server_time`; 409 `changed_elsewhere` with `current`, the
server's copy as a `Change`; 410 `removed_elsewhere`; 422 `check_fields` with `fields`; 428 `approval_needed`;
429 `too_many_requests`; 5xx means try again later. Unknown codes are shown with their `message`.

Inside v1 fields and codes are only added. An app ignores fields it does not know."""


def file_paths() -> dict[str, Any]:
    """These run outside the table, because their bodies are not JSON (api/streams.py)."""
    content = {name: {"schema": {"type": "string", "format": "binary"}} for name in ("image/jpeg", "audio/mp4")}
    file_id = {"name": "file_id", "in": "path", "required": True, "schema": {"type": "string", "format": "uuid"}}
    checksum = {
        "name": "X-Content-SHA256",
        "in": "header",
        "required": True,
        "description": "Of the whole body, in lower-case hex",
        "schema": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
    }
    whole = {"schema": {"type": "string", "format": "binary"}}
    return {
        "/files/{file_id}": {
            "parameters": [file_id],
            "put": {
                "operationId": "putFile",
                "summary": "Send one photo or voice note as the plain body. Sending it again changes nothing.",
                "parameters": [checksum],
                "requestBody": {"required": True, "content": content},
                "responses": answers(wire.FileOut),
            },
            "get": {
                "operationId": "getFile",
                "summary": "One file of this business: a photo, a voice note or a PDF.",
                "responses": answers(None) | {"200": {"description": "The file", "content": {"*/*": whole}}},
            },
            "delete": {
                "operationId": "deleteFile",
                "summary": "Remove one photo.",
                "responses": answers(wire.Done),
            },
        },
        "/export": {
            "get": {
                "operationId": "getExport",
                "summary": "Everything kept about the business, as a ZIP. README.txt in it says what is left out.",
                "responses": answers(None)
                | {"200": {"description": "The ZIP", "content": {"application/zip": whole}}},
            }
        },
    }


def answers(gives: type[BaseModel] | None) -> dict[str, Any]:
    def body(name: str) -> dict[str, Any]:
        return {"application/json": {"schema": {"$ref": REF.format(model=name)}}}

    good = {"200": {"description": "Done", "content": body(gives.__name__)}} if gives else {}
    return good | {"default": {"description": "A problem", "content": body("Problem")}}


def operation(address: Address) -> dict[str, Any]:
    name = getattr(address.handler, "__name__", "")
    if name in ("put", "remove"):  # the three simple lists share their code
        name = f"{name}_{address.path.split('/')[1].replace('-', '_')}"
    first, *others = name.split("_")
    made: dict[str, Any] = {
        "operationId": first + "".join(word.capitalize() for word in others),
        "summary": address.about,
        "responses": answers(address.gives),
    }
    if address.query:
        made["parameters"] = [
            {"name": key, "in": "query", "description": about, "schema": {"type": "string"}}
            for key, about in address.query
        ]
    if address.takes:
        schema = {"$ref": REF.format(model=address.takes.__name__)}
        made["requestBody"] = {"required": True, "content": {"application/json": {"schema": schema}}}
    return made


def openapi() -> dict[str, Any]:
    models: dict[type[BaseModel], str] = {wire.Problem: "serialization", wire.FileOut: "serialization"}
    paths: dict[str, Any] = {}
    for address in ADDRESSES:
        models[address.gives] = "serialization"
        if address.takes:
            models[address.takes] = "validation"
        entry = paths.setdefault(address.path, {})
        names = [part[1:-1] for part in address.path.split("/") if part.startswith("{")]
        if names:
            entry["parameters"] = [
                {"name": name, "in": "path", "required": True, "schema": {"type": "string", "format": "uuid"}}
                for name in names
            ]
        entry[address.method.lower()] = operation(address)
    _, schemas = models_json_schema(list(models.items()), ref_template=REF)  # type: ignore[arg-type]
    return {
        "openapi": "3.1.0",
        "info": {"title": "Business Connector apps API", "version": "1", "description": ABOUT},
        "servers": [{"url": "/api/v1"}],
        "security": [{"dpop": []}],
        "paths": dict(sorted((paths | file_paths()).items())),
        "components": {
            "schemas": dict(sorted(schemas["$defs"].items())),
            "securitySchemes": {"dpop": {"type": "http", "scheme": "dpop", "description": "RFC 9449"}},
        },
    }


def as_text(value: Any) -> str:
    return json.dumps(value, indent=1, ensure_ascii=False) + "\n"

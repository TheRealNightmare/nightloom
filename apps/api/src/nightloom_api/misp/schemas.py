"""Request and response bodies for MISP servers and pushes."""

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

from nightloom_api.export.service import REASON_MAX_LENGTH
from nightloom_api.misp.models import MispPush, MispServer
from nightloom_api.misp.service import KEY_MAX_LENGTH, NAME_MAX_LENGTH, URL_MAX_LENGTH, event_link

Name = Annotated[str, StringConstraints(max_length=NAME_MAX_LENGTH * 2)]
Url = Annotated[str, StringConstraints(max_length=URL_MAX_LENGTH * 2)]
Key = Annotated[str, StringConstraints(max_length=KEY_MAX_LENGTH * 2)]


class ServerCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name
    url: Url
    api_key: Key
    verify_tls: bool = True


class ServerUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name | None = None
    url: Url | None = None
    # A new key replaces the stored one; leave it out to keep it.
    api_key: Key | None = None
    verify_tls: bool | None = None


class ServerOut(BaseModel):
    """A server as admins see it: never the key, only a hint of it."""

    id: uuid.UUID
    name: str
    url: str
    key_hint: str
    verify_tls: bool
    test_status: str
    test_error: str | None
    version: str | None
    tested_at: datetime | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def build(cls, row: MispServer) -> "ServerOut":
        return cls(
            id=row.id,
            name=row.name,
            url=row.url,
            key_hint=row.key_hint,
            verify_tls=row.verify_tls,
            test_status=row.test_status,
            test_error=row.test_error,
            version=row.version,
            tested_at=row.tested_at,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )


class ServerList(BaseModel):
    items: list[ServerOut]
    # Whether NIGHTLOOM_AI_SECRET is set: without it no key can be kept.
    ready: bool


class ServerChoice(BaseModel):
    """What case owners see of a server: its name, to choose one."""

    id: uuid.UUID
    name: str


class PushCreate(BaseModel):
    """Body of ``POST /cases/{id}/misp-pushes``."""

    model_config = ConfigDict(extra="forbid")

    server_id: uuid.UUID
    include_person_data: bool = False
    reason: Annotated[str, StringConstraints(max_length=REASON_MAX_LENGTH)] | None = None


class PushOut(BaseModel):
    id: uuid.UUID
    server_id: uuid.UUID | None
    server_name: str
    requested_by: uuid.UUID | None
    include_person_data: bool
    # queued, running, done or failed.
    status: str
    # "added" or "updated".
    action: str | None
    event_uuid: str | None
    attributes: int | None
    error: str | None
    # The event on the MISP server, when it is known.
    link: str | None
    created_at: datetime
    finished_at: datetime | None

    @classmethod
    def build(cls, row: MispPush, server_url: str | None) -> "PushOut":
        return cls(
            id=row.id,
            server_id=row.server_id,
            server_name=row.server_name,
            requested_by=row.requested_by,
            include_person_data=row.include_person_data,
            status=row.status,
            action=row.action,
            event_uuid=row.event_uuid,
            attributes=row.attributes,
            error=row.error,
            link=event_link(server_url, row.misp_event_id) if server_url else None,
            created_at=row.created_at,
            finished_at=row.finished_at,
        )


class PushList(BaseModel):
    items: list[PushOut]
    servers: list[ServerChoice]

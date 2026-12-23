"""The community registry index: one JSON file listing Shuttles to install.

Format (``registry/index.json`` in the Nightloom repository)::

    {
      "format": 1,
      "shuttles": [
        {
          "name": "example-lookup",
          "package": "nightloom-shuttle-example",
          "version": "1.2.0",
          "summary": "Looks up example.org records for a domain.",
          "homepage": "https://github.com/someone/nightloom-shuttle-example",
          "author": "Someone",
          "license": "Apache-2.0",
          "mode": "passive",
          "accepts": ["domain"],
          "network": true
        }
      ]
    }

Everything is checked: an index that does not parse, or holds one entry
that breaks a rule, is refused whole.
"""

import json
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)

from nightloom_core.entities import EntityType
from nightloom_sdk.meta import NAME_PATTERN, Mode

MAX_INDEX_BYTES = 1_000_000
MAX_ENTRIES = 500

PACKAGE_PATTERN = r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,98}[A-Za-z0-9])?$"
VERSION_PATTERN = r"^[0-9]+(?:\.[0-9]+){0,3}(?:(?:a|b|rc)[0-9]+)?(?:\.post[0-9]+)?$"

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class IndexEntry(BaseModel):
    """One Shuttle in the index."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: Annotated[str, StringConstraints(pattern=NAME_PATTERN, max_length=64)]
    package: Annotated[str, StringConstraints(pattern=PACKAGE_PATTERN)]
    version: Annotated[str, StringConstraints(pattern=VERSION_PATTERN, max_length=64)]
    summary: Annotated[Text, StringConstraints(max_length=300)]
    homepage: Annotated[str, StringConstraints(max_length=300)]
    author: Annotated[Text, StringConstraints(max_length=100)]
    license: Annotated[Text, StringConstraints(max_length=60)]
    mode: Mode
    accepts: Annotated[list[EntityType], Field(min_length=1, max_length=30)]
    network: bool

    @field_validator("homepage")
    @classmethod
    def _https(cls, value: str) -> str:
        if not value.startswith("https://") or any(c.isspace() for c in value):
            raise ValueError("The homepage must be an https:// address.")
        return value

    @field_validator("accepts")
    @classmethod
    def _unique(cls, value: list[EntityType]) -> list[EntityType]:
        return sorted(set(value), key=lambda t: t.value)


class Index(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Literal[1]
    shuttles: Annotated[list[IndexEntry], Field(max_length=MAX_ENTRIES)]

    @model_validator(mode="after")
    def _distinct(self) -> "Index":
        names = [entry.name for entry in self.shuttles]
        if len(names) != len(set(names)):
            raise ValueError("Two entries have the same name.")
        return self


class IndexFileError(Exception):
    """The index could not be read; the message says why, for an admin."""


def parse_index(raw: bytes) -> list[IndexEntry]:
    """The entries of an index file, sorted by name; :class:`IndexFileError` if it is unusable."""
    if len(raw) > MAX_INDEX_BYTES:
        raise IndexFileError("The index is larger than 1 MB.")
    try:
        data = json.loads(raw)
    except (UnicodeDecodeError, ValueError) as error:
        raise IndexFileError("The index is not JSON.") from error
    try:
        index = Index.model_validate(data)
    except ValidationError as error:
        first = error.errors()[0]
        where = ".".join(str(part) for part in first["loc"])
        raise IndexFileError(f"The index is not valid: {where}: {first['msg']}.") from error
    return sorted(index.shuttles, key=lambda entry: entry.name)

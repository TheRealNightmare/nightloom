# The Shuttle registry

`index.json` lists third-party Shuttles: Python packages, published on PyPI by
their authors, that add Shuttles to Nightloom. An admin sees the list under
**Admin → Shuttles**, with the exact steps to install each one. Installing one
does not switch it on: Nightloom treats a third-party Shuttle as not installed
until an admin enables it, with a reason, and an upgrade turns it off again
until it is enabled for the new version.

The list is what an author says about their own package. Nightloom does not
review, build or sign these packages, and being listed is not an endorsement.
Read a Shuttle's code before you install it, as you would any dependency.

## Adding a Shuttle

Open a pull request that adds one entry to `shuttles` (keep them sorted by
`name`):

```json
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
```

| Field               | Rule                                                                                                                |
| ------------------- | ------------------------------------------------------------------------------------------------------------------- |
| `name`              | The Shuttle's `meta.name`: lowercase words joined by `-`, at most 64 characters, not the name of a built-in Shuttle |
| `package`           | The PyPI package that provides it (through the `nightloom.shuttles` entry point)                                    |
| `version`           | The release admins should install, as `1.2.0` (`a`, `b`, `rc` and `.post` suffixes allowed)                         |
| `summary`           | One sentence, at most 300 characters                                                                                |
| `homepage`          | An `https://` address where its code can be read                                                                    |
| `author`, `license` | At most 100 and 60 characters                                                                                       |
| `mode`              | `passive`, `visit` or `active`, as in its metadata                                                                  |
| `accepts`           | The entity types it takes, as in its `input_types`                                                                  |
| `network`           | Whether it makes network requests                                                                                   |

Before you open the pull request:

- the package is on PyPI at that version, and its source is public at `homepage`;
- it follows [Writing a Shuttle](../CONTRIBUTING.md#writing-a-shuttle) and the [ethics policy](../ETHICS.md):
  public sources only, the source's terms respected, no credential stuffing,
  no scraping behind sign-ins, no people search of private individuals;
- `uv run pytest apps/api/tests/test_shuttle_index.py` passes (it checks this file).

A new release of a listed Shuttle is a pull request that changes `version`.
Maintainers may remove an entry that breaks these rules.

## For operators

The worker fetches this file from `NIGHTLOOM_SHUTTLE_INDEX_URL` only when an
admin presses **Refresh**; set the variable empty to never fetch it, and upload
the file on the same page instead. See
[Third-party Shuttles](../docs/DEPLOYMENT.md#third-party-shuttles).

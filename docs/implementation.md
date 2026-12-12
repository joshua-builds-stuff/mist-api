# Implementation guide

**TL;DR:** This project is an assistant skill. `SKILL.md` tells the assistant what to do. Python scripts download and query the Mist OpenAPI export and check generated Python source. The examples include reusable helpers, three REST scripts and a local webhook receiver.

<!-- wtfm:revision -->
> Documents **v1.0.1** (`f62dd3c`) · Doc revision **4** · Updated 2026-12-11
> Latest change: Verify the toolkit and archive install in a disposable clone.
<!-- /wtfm:revision -->

This guide is for people who change the project. For people who use it, see [usability.md](usability.md).

## Overview

The skill helps an AI coding assistant work with the Juniper Mist API. The assistant does not guess endpoint details. It queries a local copy of the official OpenAPI file and reads tested example code. The documentation and source review commands do not send tenant requests. The examples connect to a Mist organization only when a person runs them with a token.

## Architecture

```mermaid
flowchart LR
    SK[SKILL.md<br>workflow and rules] --> RO[scripts/refresh_openapi.py]
    SK --> QS[scripts/query_spec.py]
    SK --> VT[scripts/validate_tool.py]
    VT --> QS
    VT --> RS[scripts/request_schema.py]
    SK --> REF[references/*.md]
    SK --> EX[REST examples]
    SK --> WH[webhook_receiver.py]
    RO --> SC[scripts/spec_cache.py]
    QS --> SC
    SC --> CACHE[(User cache<br>mist-api-openapi31.json)]
    RO -- HTTPS --> HPE[networkingdocs.hpe.com]
    EX --> MC[examples/mist_client.py]
    MC -- HTTPS + token --> MIST[Mist cloud API]
```

*The assistant reads `SKILL.md`, then uses the scripts for API facts and the examples for code.*

| Component | Purpose |
| --- | --- |
| `SKILL.md` | The assistant's instructions: evidence order, query steps, write safety, and response shape. |
| `references/` | Detailed guides. The assistant loads one only when its topic applies. |
| `scripts/refresh_openapi.py` | Downloads, validates, and caches the OpenAPI file. Also runs an optional update check. |
| `scripts/query_spec.py` | Prints small, bounded parts of the cached OpenAPI file. |
| `scripts/validate_tool.py`, `scripts/request_schema.py` | Static Python request review with the same cached export and local reference resolution. |
| `scripts/spec_cache.py` | Shared helper: cache location, size limit, and document validation. |
| `examples/mist_client.py` | Shared REST client: host checks, token handling, retries, and pagination. |
| `examples/mist_*.py` | [Name resolution, batch processing, exports and HTTP fixtures](../references/helpers.md), [configuration comparison](../references/config.md) and [single-field changes](../references/changes.md). |
| `examples/list_sites.py`, `get_site_devices_to_csv.py`, `update_wlan_stub.py` | REST scripts that import `mist_client.py`. |
| `examples/webhook_receiver.py` | Standalone local HTTP receiver that verifies signed webhook bodies. |
| `tools/check_secrets.py` | Scans tracked files and Git history for secrets. |
| `agents/openai.yaml` | Display name and default prompt for assistants that read this file. |

## Repository map

| Path | Contents |
| --- | --- |
| `SKILL.md` | Skill entry point. The `name: mist-api` front matter is the skill ID. |
| `scripts/` | OpenAPI download, query and generated source review. Standard library only. |
| `examples/` | The REST scripts use `requests`. The webhook receiver uses only the standard library. |
| `references/` | Task-specific guidance, including the [cookbook](../references/cookbook.md) and [implementation choices](../references/choosing-tools.md). |
| `tests/` | `pytest` suite. Uses fake clients, fake openers, and local servers. No live tenant. |
| `tools/` | `check_secrets.py`. |
| `docs/` | This guide, the usability guide, and the security audit. |
| `VERSION` | Skill version, `x.y.z`. The update check compares it. |
| `.github/` | CI workflow and Dependabot settings. |

## Data and control flow

### OpenAPI download

```mermaid
sequenceDiagram
    participant U as User or assistant
    participant R as refresh_openapi.py
    participant H as networkingdocs.hpe.com
    participant C as User cache
    participant G as raw.githubusercontent.com
    U->>R: python scripts/refresh_openapi.py
    R->>R: _require_official_https_url(SPEC_URL)
    R->>H: GET export (30 s timeout)
    H-->>R: JSON (redirects must stay on the same host)
    R->>R: check content type, size, and OpenAPI 3.x structure
    R->>C: write temp file, then atomic replace
    R->>G: GET VERSION (5 s, 64 bytes, no redirects)
    G-->>R: x.y.z
    R-->>U: "Mist OpenAPI refreshed: version N" (+ NOTE if newer)
```

*A failed download never replaces a valid cache. The update check runs only after a successful download.*

- `refresh_spec()` streams the response into a private temporary file in the cache folder. It validates the file before it replaces the cache.
- `spec_cache.validate_document()` requires `openapi: 3.x`, an `info.title` that contains "Mist", a version, at least one path, and at least one component schema. `MAX_SPEC_BYTES` is 64 MiB.
- `check_for_skill_update()` fails silently. `MIST_SKILL_UPDATE_CHECK=0` and `--offline` turn it off.

### OpenAPI query

`query_spec.py` loads the cache through `spec_cache`. A single query or a `batch` of up to 20 queries shares one validated document. Each query returns a `CommandOutput`. The renderer applies `--max-chars` separately to each result before the batch wraps them in a JSON array. A failed query stops the batch before it prints any results.

For oversized JSON, the renderer searches for the shortest sequence of reductions that fits. It reuses partially shortened trees until the first entry removal. It then calculates omission counts from that saved tree for each trial. See [the reduction order and examples](../references/openapi.md).

### Generated source review

`validate_tool.py` parses Python syntax without executing the file. The visitor matches literal methods and paths against the cached export and checks merged operation parameters. `request_schema.py` follows local schema references with depth and work limits. A manual review finding is expected for writes, dynamic inputs or unsupported client patterns. See [review scope and exit codes](../references/validation.md).

### REST examples

The device export uses `mist_resolver` and `mist_export`. The WLAN script adapts `mist_changes.FieldChange` to retain its CLI confirmation format and existing recovery records. Keep imported modules together when distributing an example.

`MistClient` validates the base URL before constructing its token authentication handler. Explicit Requests authentication takes precedence over session credentials and `.netrc`. A response hook blocks redirects and buffers successful responses up to `max_response_bytes` (16 MiB by default) after decompression. To preserve `.content`, `.json()`, and repeatable iteration, the hook populates Requests' private `_content` cache. Recheck these behaviors when upgrading Requests.

By default, only `GET`, `HEAD`, and `OPTIONS` retry on 429, 500, 502, 503, and 504, with a limit and jitter. `paginate()` walks `page`/`limit` endpoints with a page limit. `MistAPIError` carries an optional status code and omits the response body. The WLAN example validates the original SSID against its rollback rules before a write.

### Secret scanning

`tools/check_secrets.py` scans tracked files and uses `git cat-file --batch-check` to identify reachable historical blobs. It reads up to 1,024 blobs or 8 MiB of content per `--batch` invocation. A single larger blob is read separately. The scanner checks each header and byte count against Git's metadata and fails on incomplete data.

## Key design decisions

| Decision | Reason (from code, tests, and history) |
| --- | --- |
| The OpenAPI file is downloaded, not bundled. | It is large vendor material with its own terms (see `NOTICE`). |
| The download host is pinned to one HTTPS host, and redirects to other hosts are blocked. | Only the official source can fill the cache. When Juniper moved the file to `networkingdocs.hpe.com` (1.0.1), the pin moved with it. |
| Query output has hard limits. | The full file is about 22 MB. Small answers keep the assistant's context focused. |
| Scripts use only the standard library. | The documentation tools work before anything else is installed. |
| The REST client disables write retries by default. | A replayed `PUT` or `POST` can change a tenant twice. |
| The WLAN example treats 5xx, 408, redirects, and transport errors as "unknown outcome". | The server may have applied the change. The example reads back instead of retrying. |
| The webhook receiver refuses non-loopback binds by default. | It is a test harness without TLS. |

## Configuration

Names only. The README has the full table.

| Name | Read by |
| --- | --- |
| `MIST_OPENAPI_PATH` | `spec_cache.py` (absolute cache path) |
| `MIST_SKILL_UPDATE_CHECK` | `refresh_openapi.py` (`0` turns off the update check) |
| `MIST_API_TOKEN`, `MIST_BASE_URL` | REST examples |
| `ORG_ID`, `TARGET_SITE_NAME`, `OUTPUT_CSV`, `SITE_ID`, `WLAN_ID` | REST examples |
| `WEBHOOK_SHARED_SECRET`, `PORT`, `MAX_CONTENT_LENGTH_BYTES` | Webhook receiver |

Default cache paths:

- Windows: `%LOCALAPPDATA%\mist-api\mist-api-openapi31.json`
- macOS: `~/Library/Caches/mist-api/mist-api-openapi31.json`
- Other Unix: `${XDG_CACHE_HOME:-~/.cache}/mist-api/mist-api-openapi31.json`

Lint rules are in `ruff.toml` (`E4`, `E7`, `E9`, `F`, `B`; Python 3.10 target).

## Build, test, run

There is no build step. Run these checks in an isolated Python environment.

```bash
python -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/bandit -q -r scripts examples
.venv/bin/pip-audit -r requirements-dev.txt
.venv/bin/python tools/check_secrets.py
```

The disposable clone of `f62dd3c` passed 38 checks on Python 3.13.16. The run installed the example and development requirements from cached packages with `uv pip install --offline`. It extracted a Git archive and checked the installed commands against cached Mist export `2610.1.0`. It also checked the expected errors for a missing cache, a missing token and a failed batch query.

```text
309 passed, 45 subtests passed
All checks passed!
Tracked files and reachable Git history: no unexpected secret candidates
```

The clone allowed loopback traffic only. The separate [dependency audit](security-audit.md#verification-scope) used the development checkout. Live downloads, update checks and tenant operations were outside the clone verification.

`.github/workflows/ci.yml` runs the same checks on Python 3.10 and 3.13, plus `pytest` on Windows and macOS. Run the commands above before merging, even when the pull request shows no checks.

## Extending

**Add a query command:**

1. Write `cmd_NAME(spec, args) -> CommandOutput` in `scripts/query_spec.py`.
2. Register a sub-parser in `build_parser()` and the handler in `_COMMANDS`. Add `_add_output_limit()` so the output stays bounded.
3. Add tests to `tests/test_query_spec.py` that use a small synthetic spec.
4. Document the command in `references/openapi.md` and `SKILL.md`.

**Add a REST example:**

1. Create `examples/NAME.py`. Import `MistClient`, `MistAPIError`, and `api_path_segment` from `mist_client`.
2. Read the token from `MIST_API_TOKEN`. Exit with a short message when it is missing.
3. Keep writes behind `--apply` and an exact `--confirm-target` value.
4. Add tests in `tests/test_examples.py` with a fake client.
5. List the example in `SKILL.md` and the README.

**Change the download source:** update `SPEC_URL` and `_OFFICIAL_HOST` together, then update `test_source_is_hardcoded_official_https` and the redirect test.

Every change needs a `CHANGELOG.md` entry (see [CONTRIBUTING.md](../CONTRIBUTING.md)). Raise `VERSION` when users must update.

## Known limits

- The webhook receiver is not a production service. It has no TLS, durable queue, replay protection, or rate limit.
- `paginate()` supports `page`/`limit` endpoints only.
- The query tools read at most 64 MiB. Traversal stops at 10,000 visits or 64 nesting levels.
- Installations on 1.0.0 cannot download the OpenAPI file, because the old host now redirects. Their update check also never runs, because it runs only after a successful download.

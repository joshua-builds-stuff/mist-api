# Unofficial API Integration Skill for Juniper Mist

> Build Juniper Mist integrations with an AI coding assistant, the official OpenAPI specification, composable Python helpers and offline checks.

**TL;DR:** Install this repository as the `mist-api` skill for an Agent Skills-compatible assistant, run `python scripts/refresh_openapi.py` once to download Juniper's API reference into a local cache, then ask for Mist API explanations, scripts, or change plans. The assistant verifies endpoints before writing code, and live changes require explicit confirmation.

<!-- wtfm:revision -->
> Documents **v1.0.1** (`f62dd3c`) · Doc revision **8** · Updated 2026-12-11
> Latest change: Check for the offline validator and show its verified output.
<!-- /wtfm:revision -->

For the [unreleased features](CHANGELOG.md#unreleased), install the latest source and check both `query_spec.py batch --help` and `validate_tool.py --help`. The `VERSION` file still reads `1.0.1`. Use the help output to check which commands your copy supports.

This project is independent and is not affiliated with, endorsed by, or sponsored by Juniper Networks or Hewlett Packard Enterprise (HPE).

- [See it in action](#see-it-in-action)
- [Quickstart](#quickstart)
- [Install](#install)
- [Usage](#usage)
  - [When each support script is engaged](#when-each-support-script-is-engaged)
- [Build and validate a tool](#build-and-validate-a-tool)
- [Examples](#examples)
- [Configuration](#configuration)
- [Safety rules built into the skill](#safety-rules-built-into-the-skill)
- [Development](#development)
- [Documentation](#documentation)
- [License](#license)

## See it in action

`SKILL.md` controls the workflow. When a Mist task requires exact endpoint, field, authentication, or pagination details, the assistant engages the supporting scripts in this order:

```mermaid
flowchart TD
    A[Mist API request] --> B[SKILL.md determines the scope<br>and information needed]
    B --> C{Valid cached API<br>specification?}
    C -- missing or freshness matters --> D[refresh_openapi.py<br>downloads it]
    C -- usable cache --> E[query_spec.py searches<br>the cached specification]
    D --> E
    E --> F[One query or a batch<br>of up to 20 queries]
    F --> G[The assistant reads the relevant<br>example or reference file]
    G --> H[Explanation, code,<br>or change plan]
    H -->|Generated Python| I[Review source against the cache<br>and test with fake responses]
```

*The assistant uses a cached export to look up endpoints and fields.*

These commands ran against cached Mist API export `2610.1.0`. Results can change with the export version.

```text
$ python scripts/query_spec.py find wlans --limit 5
GET     /api/v1/orgs/{org_id}/wlans  - listOrgWlans
GET     /api/v1/sites/{site_id}/wlans  - listSiteWlans
GET     /api/v1/sites/{site_id}/wlans/derived  - listSiteWlansDerived
POST    /api/v1/orgs/{org_id}/wlans  - createOrgWlan
POST    /api/v1/sites/{site_id}/wlans  - createSiteWlan
... (15 more; raise --limit to show them)

$ python scripts/query_spec.py schema wlan --property ssid --max-depth 1
{
  "_meta": {
    "max_chars": 6000,
    "reasons": [],
    "truncated": false
  },
  "data": {
    "component": "wlan",
    "property": "ssid",
    "required": true,
    "schema": {
      "description": "Name of the SSID",
      "type": "string"
    }
  }
}
```

The scripts under `scripts/` inspect API documentation and generated Python source. They do not connect to a Mist tenant or change its configuration.

## Quickstart

Start in the parent directory of a Git clone named `mist-api`. These commands install the tracked files in your personal skills folder. Use Python 3.10 or newer.

```bash
mkdir -p ~/.claude/skills/mist-api
git -C mist-api archive HEAD | tar -x -C ~/.claude/skills/mist-api
cd ~/.claude/skills/mist-api
python scripts/query_spec.py --help
python scripts/validate_tool.py --help
```

Check for `batch` in the query help and `--json` in the validator help. These steps need no network or token. For your first lookup, download the public API reference and search it.

```bash
python scripts/refresh_openapi.py
python scripts/query_spec.py find wlans --limit 5
```

Then ask your assistant a Mist API question. [docs/usability.md](docs/usability.md) walks through the first steps with the expected output.

## Install

You need an Agent Skills-compatible coding assistant and Python 3.10 or newer. The REST examples also use the Python `requests` package. The webhook receiver and documentation commands use only the standard library.

Commands in this README use `python`. If that command is unavailable, try `python3` or `py -3`.

### Install the skill

For a personal Claude Code installation, run these commands from the parent of your `mist-api` clone.

```bash
mkdir -p ~/.claude/skills/mist-api
git -C mist-api archive HEAD | tar -x -C ~/.claude/skills/mist-api
```

If you downloaded a source archive, extract it and copy the folder that contains `SKILL.md` to `~/.claude/skills/mist-api`. The `git archive` command requires a Git clone.

For a project-only Claude Code skill, use `.claude/skills/mist-api`. Other Agent Skills-compatible assistants use their corresponding skill directory.

Share a tagged GitHub source archive or `git archive HEAD`, not a copy of a used
working folder. Archives include tracked files only; review them before sharing.
Do not include `.env`, virtual environments, downloaded caches, CSV exports,
Terraform state, or rollback/pending recovery records.

### Install the example requirements

Use an isolated environment (`python -m venv .venv`) for dependencies. Activate it
using your platform's Python instructions, then install:

```bash
python -m pip install -r examples/requirements.txt
```

### Download the API reference manual

From the installed skill folder, run the download command to populate your local cache. The example below shows the output format. The version depends on the export.

```bash
python scripts/refresh_openapi.py
```

```text
Mist OpenAPI refreshed: version <version> at <your cache folder>/mist-api-openapi31.json
```

The file comes from `networkingdocs.hpe.com`, where Juniper now publishes it. This downloads API documentation only; it does not configure your Mist tenant.

The official Mist API documentation also moved from `www.juniper.net` to [networkingdocs.hpe.com](https://networkingdocs.hpe.com/documentation/us/en/software/mist/api/http/getting-started/how-to-get-started/). Old `www.juniper.net` links redirect there. The skill uses this page when the cached specification cannot answer a question.

> [!IMPORTANT]
> Version 1.0.0 cannot download the reference. It fails with `redirect blocked: downloads must remain on https://www.juniper.net` because the old address now redirects to HPE. Update to 1.0.1 or later.

Later, you can check which cached version is available without downloading or changing anything:

```bash
python scripts/refresh_openapi.py --offline
```

After a successful download, the tool also makes one small HTTPS request to this
project's repository to compare your installed skill `VERSION` with the published
one, and prints a single `NOTE:` line when an update exists. The check never runs
with `--offline`, never retries, stays silent on any failure, and
`MIST_SKILL_UPDATE_CHECK=0` disables it.

Automation and test environments can choose a different cache file with `MIST_OPENAPI_PATH`. Use of downloaded Juniper material is subject to Juniper's applicable terms; see [NOTICE](NOTICE).

## Usage

You ask your assistant for Mist API help. The assistant runs the scripts below when it needs exact API details. You can also run them yourself.

### When each support script is engaged

#### `scripts/refresh_openapi.py`

This script manages the local copy of Juniper's Mist OpenAPI specification.

- `python scripts/refresh_openapi.py --offline` is engaged first. It verifies that a usable cached specification exists without using the network or writing files.
- `python scripts/refresh_openapi.py` is engaged when no valid cache exists or when current API details are important. It downloads the specification from `networkingdocs.hpe.com`, validates it, and safely replaces the cached copy.
- If a download fails, the existing valid cache remains in place.

#### `scripts/spec_cache.py`

This is a shared internal helper. A user normally does not run it directly.

It is automatically imported by both `refresh_openapi.py` and `query_spec.py` to:

- Choose the cache location for the operating system.
- Honor an explicit file path or the `MIST_OPENAPI_PATH` environment variable.
- Prevent the downloaded specification from being stored inside the installed skill.
- Enforce the file-size limit and validate that the file is a Mist OpenAPI 3.x document.

#### `scripts/query_spec.py`

The script loads and validates the local specification, then prints only the requested section.

The usual command flow is:

1. `info` confirms the specification version, available servers, and authentication schemes.
2. `find TERM` searches for possible endpoints when the exact path is unknown.
3. `show METHOD PATH` displays a concise view of one endpoint: parameters, security, request body, and responses. Parameter lines name the data model and print the allowed `enum[...]` or `const=` values; request and response schemas are named even inside composed models and arrays.
4. `operation METHOD PATH` is used when expanded request or response schemas are needed.
5. `schema NAME` is used to inspect a reusable data model. Add `--property FIELD` when only one field is needed; the name printed by `show` is the usual argument. Composed models are merged into one answer when possible, and otherwise reported per variant.
6. `tags` or `tag NAME` is used to browse groups of related endpoints.

Example:

```bash
python scripts/refresh_openapi.py --offline
python scripts/query_spec.py find wlans
python scripts/query_spec.py show GET "/api/v1/orgs/{org_id}/wlans"
python scripts/query_spec.py operation GET "/api/v1/orgs/{org_id}/wlans" --max-depth 1
python scripts/query_spec.py schema wlan --property ssid --max-depth 1
```

When you know several queries up front, use `batch` to load the specification once. Separate up to 20 queries with `--next`. The command returns one JSON array in request order.

```bash
python scripts/query_spec.py batch find wlans --limit 5 --next schema wlan --property ssid
```

Output is deliberately bounded with `--limit`, `--max-depth`, and `--max-chars`. This keeps searches focused and prevents the full API specification from being placed into the assistant's context. Oversized results are trimmed in stages while staying valid and keeping the root schema visible. [references/openapi.md](references/openapi.md) describes the exact label formats, the trim order, and the `schema --property` JSON for composed models.

Reference files are loaded only when their topic applies: implementation patterns for REST code, safety guidance for writes, event integration guidance for webhooks or WebSockets, and Terraform guidance for declarative workflows.

## Build and validate a tool

Start with the [implementation guide](references/choosing-tools.md) to choose the bundled client, optional Python SDK, direct HTTPS, Terraform, webhooks or WebSockets. The [Mist cookbook](references/cookbook.md) shows how to trace effective WLAN settings, map dependencies between organizations, track asynchronous claims and select writable fields.

Copy only the Python modules your tool uses from `examples/` and include their dependencies. The [helper examples](references/helpers.md) run on synthetic data.

| Building block | Use it for |
| --- | --- |
| [mist_resolver](examples/mist_resolver.py) | Find an organization, site, device or WLAN template by an unambiguous name. |
| [mist_config](references/config.md) | Compare selected fields and trace values and enable flags across known layers. |
| [mist_changes](references/changes.md) | Preview, verify and reverse a supported single-field change. |
| [mist_bulk](references/helpers.md#bound-a-batch-and-publish-a-complete-report) | Limit independent jobs, pace their starts and report partial failures. |
| [mist_export](examples/mist_export.py) | Publish complete CSV and JSON files atomically. |
| [mist_testing](references/helpers.md#resolve-one-target-and-test-it-offline) | Supply synthetic HTTP responses and inspect requests without a network connection. |

Review the generated Python file from the skill directory. Try the included site listing first. This uses the cached export and never runs the input file.

```bash
python scripts/validate_tool.py examples/list_sites.py
python scripts/validate_tool.py --json examples/get_site_devices_to_csv.py
```

With cached export `2610.1.0`, the first command printed the line below. The second returned `[]`. Replace the example path with your Python file.

```text
No findings in supported static checks. Verify runtime behavior separately.
```

The [reviewer](references/validation.md) checks recognizable requests, literal fields, pagination, credentials, retries and deprecated operations. Exit 0 means no findings in supported checks, 1 means review is needed and 2 means the check could not run. Review writes and dynamic code manually. Test behavior with fake responses before connecting to Mist.

## Examples

The four runnable scripts support `--help`. The three REST scripts need a Mist API token. The local webhook receiver uses a shared secret. All REST examples import `mist_client.py`. The CSV example also needs `mist_resolver.py` and `mist_export.py`. The WLAN example also needs `mist_changes.py`.

- `examples/mist_client.py` checks the HTTPS destination, gives the explicit token precedence over session and `.netrc` authentication, and handles timeouts, retries, pagination, and safe errors. It accepts JSON objects or arrays and caps each decoded success response at 16 MiB by default. See [client settings and limits](references/implementation-patterns.md).
- `examples/list_sites.py` is used as the starting pattern for listing every site in an organization.
- `examples/get_site_devices_to_csv.py` is used for resolving a site and exporting its device statistics to CSV.
- `examples/update_wlan_stub.py` is used for previewing, applying, verifying, or rolling back one WLAN SSID change. It remains read-only unless `--apply` and the matching confirmation target are supplied, verifies uncertain outcomes without retrying the write, and keeps uncertain-recovery information separate from confirmed rollback. The file format and failure cases are in [references/safety-and-troubleshooting.md](references/safety-and-troubleshooting.md).
- `examples/webhook_receiver.py` is used when testing inbound Mist webhook delivery and signature validation on a local machine. After a successful bind it logs a usable listen URL; an IPv6 host is wrapped in brackets (`http://[::1]:8080/mist/webhook`). IPv4 addresses and hostnames are not wrapped. Details are in [references/event-integrations.md](references/event-integrations.md).

With `MIST_API_TOKEN` unset, the site listing stops before sending a request. This example runs from the skill folder.

```text
$ python examples/list_sites.py --org-id ORG_ID
Set MIST_API_TOKEN in your environment.
```

## Configuration

| Variable | Used by | Meaning |
| --- | --- | --- |
| `MIST_API_TOKEN` | REST examples | Required secret API token; never paste it into chat or commit it |
| `MIST_BASE_URL` | REST examples | Optional official regional HTTPS origin ending in `/api/v1` |
| `ORG_ID` | Site listing / CSV export | Organization identifier |
| `TARGET_SITE_NAME`, `OUTPUT_CSV` | CSV export | Site lookup name and optional output path |
| `SITE_ID`, `WLAN_ID` | WLAN example | Explicit target identifiers |
| `WEBHOOK_SHARED_SECRET` | Webhook receiver | Required webhook HMAC secret |
| `PORT`, `MAX_CONTENT_LENGTH_BYTES` | Webhook receiver | Optional listen port and body-size limit |
| `MIST_OPENAPI_PATH` | Documentation tools | Optional absolute cache path outside the installation |
| `MIST_SKILL_UPDATE_CHECK` | Refresh tool | Optional; set to `0` to disable the post-download skill update notice |

The webhook example is not a production service: connection admission, inactivity
timeouts, and total connection deadlines limit resource use but do not provide TLS,
durable processing, replay protection, or production rate limiting.

## Safety rules built into the skill

- API tokens should come from environment variables, never hardcoded files or chat output.
- Read-only discovery comes before configuration changes.
- Exact endpoints and fields are verified instead of guessed.
- A configured value counts only when its feature is enabled. For example, a WLAN bandwidth limit is read together with its matching `*_enabled` flag, and a change confirms the resulting effective state.
- Large result sets use pagination so records are not silently missed.
- Requests use timeouts and limited retries instead of retrying forever.
- Writes use the smallest necessary payload and a clearly bounded target list.
- Current state is checked again before a change to reduce the chance of overwriting someone else's work.
- Live writes and deletes require explicit, last-minute confirmation.
- The result is read back and compared with the requested outcome.

## Development

These commands are for developers maintaining this skill; a normal user does not need to run them.

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
ruff check .
ruff format --check .
bandit -q -r scripts examples
pip-audit -r requirements-dev.txt
python tools/check_secrets.py
```

`ruff check` uses the rule set pinned in `ruff.toml` (`E4`, `E7`, `E9`, `F`, and `B`). A local run from this directory matches CI as Ruff's default rules change. No extra install step is required.

Run all six checks locally before merging, even if the pull request shows no checks. See the [verification scope](docs/security-audit.md) for the latest recorded results.

### Folder map

```text
mist-api/
  SKILL.md                 Main instructions and workflow for the assistant
  CHANGELOG.md             User-facing revisions
  VERSION                  Skill version used by the update notice
  agents/openai.yaml       Skill information for compatible assistants
  scripts/                 OpenAPI lookup and Python source review
  references/              Detailed procedures and troubleshooting notes
  examples/                Python helpers and runnable examples
  docs/                    Implementation, usability, and security-audit guides
  tests/                   Automated checks for this project
  tools/                   Secret scanner
  LICENSE
  NOTICE
```

## Documentation

| Document | For |
| --- | --- |
| [docs/usability.md](docs/usability.md) | Users: getting started, task guides, and common problems |
| [docs/implementation.md](docs/implementation.md) | Maintainers: architecture, data flow, design decisions, and how to extend |
| [docs/security-audit.md](docs/security-audit.md) | Observed security checks and network access |
| [Mist API documentation](https://networkingdocs.hpe.com/documentation/us/en/software/mist/api/http/getting-started/how-to-get-started/) | The official Mist API guide, on `networkingdocs.hpe.com` |
| [CHANGELOG.md](CHANGELOG.md) | Every user-facing change |
| [CONTRIBUTING.md](CONTRIBUTING.md) | How to submit a change |
| [SECURITY.md](SECURITY.md) | Private vulnerability reporting |

## License

Authored project files are available under the [MIT License](LICENSE). Juniper content is not included under that license.

The project license does not grant rights to vendor documentation, trademarks,
logos, API services, or tenant data. Do not bundle downloaded specifications or
vendor manuals in forks, releases, or shared working folders. See [NOTICE](NOTICE)
for the vendor-material boundary.

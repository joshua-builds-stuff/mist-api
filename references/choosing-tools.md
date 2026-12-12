# Choose an implementation for a Mist tool

Start with the task, the system that owns the configuration and the evidence needed to verify the result. Use the [OpenAPI queries](openapi.md) for REST operations regardless of the client. SDK methods, Terraform resources and event subscriptions each need their own documentation check.

| Need | Start with | Verify before relying on it |
| --- | --- | --- |
| A new Python report, migration step or carefully scoped change | [MistClient](../examples/mist_client.py) with the relevant [helpers](helpers.md) | Method, model, pagination style and read-back behavior. Supply the imported modules alongside the generated script. |
| An existing SDK application or interactive selectors | The optional [mistapi SDK](https://pypi.org/project/mistapi/) | Installed version, operation signature, cloud, authentication, pagination and retry policy. |
| A single diagnostic request or integration in another language | Direct HTTPS using the [request patterns](implementation-patterns.md) | Validate the regional host before adding authorization. Bound time and response size, disable redirects, redact errors and inspect status. |
| Ongoing management of desired configuration | The [Juniper Mist Terraform provider](https://registry.terraform.io/providers/Juniper/mist/latest/docs) | Check the pinned provider's schema, import support, replacement behavior and plan. Keep one owner per field. See [Terraform guidance](terraform.md). |
| Notification of a supported organization or site event | [Webhooks](https://networkingdocs.hpe.com/documentation/us/en/software/mist/automation-integration/topics/concept/mist-webhooks-overview.html) | Confirm topic and scope. Verify the raw body signature, queue promptly and handle duplicate deliveries. |
| A live view of a supported channel, such as device statistics | [WebSockets](https://networkingdocs.hpe.com/documentation/us/en/software/mist/automation-integration/topics/concept/websocket-api-overview.html) | Verify the channel, authentication and subscription acknowledgment. Bound queues and reconnects. Reconcile gaps with a fresh read. |

Use [event integration guidance](event-integrations.md) when combining approaches. For example, a webhook can trigger a REST read to confirm current state. Require separate authorization for any resulting configuration change.

## Compare two read-only Python implementations

Check the operation once from the skill directory. The cached export `2610.1.0` lists a page-based array for this endpoint.

```bash
python scripts/query_spec.py show GET '/api/v1/orgs/{org_id}/sites'
```

Both functions below count only the **first page** of up to 20 sites. Calling either function contacts Mist. Use a read-only token from `MIST_API_TOKEN` and an authorized organization UUID. Only return counts here to keep tenant data out of output.

### Bundled client

Copy `examples/mist_client.py` next to the generated file and install [the example dependencies](../examples/requirements.txt). Set `MIST_BASE_URL` to the account's regional HTTPS origin including `/api/v1` if it differs from the default.

```python
import os
from uuid import UUID

from mist_client import DEFAULT_BASE_URL, MistClient


def first_page_count(org_id: str) -> int:
    org_id = str(UUID(org_id))
    with MistClient(
        os.environ["MIST_API_TOKEN"],
        base_url=os.environ.get("MIST_BASE_URL", DEFAULT_BASE_URL),
    ) as client:
        rows = client.request_json(
            "GET", f"/orgs/{org_id}/sites", params={"page": 1, "limit": 20}
        )
        if not isinstance(rows, list):
            raise ValueError("Unexpected site response")
        return len(rows)
```

For a complete list, use `client.paginate` inside the context manager as in [list_sites.py](../examples/list_sites.py). Recheck the response shape before applying that pattern to a search endpoint.

### Optional Python SDK

Use an isolated environment. The example was checked against `mistapi` 0.64.2. Choose a reviewed version for the target project. Check its signature offline before using a different version.

```bash
python -m pip install "mistapi==0.64.2"
python -c "import inspect, mistapi; print(inspect.signature(mistapi.api.v1.orgs.sites.listOrgSites))"
```

Set the constant to the verified regional hostname for the account. The SDK accepts a hostname without the scheme or API path. This example passes the token explicitly using the toolkit's environment variable, so no credential file is needed.

**Offline tests must replace the session constructor.** In 0.64.2, constructing `APISession` with a token can already call `GET /api/v1/self`. Mocking only `login()` leaves that request enabled. Replace `mistapi.APISession` and the SDK operation before invoking the function.

```python
import os
from uuid import UUID

import mistapi

MIST_HOST = "api.mist.com"


def sdk_first_page_count(org_id: str) -> int:
    org_id = str(UUID(org_id))
    token = os.environ["MIST_API_TOKEN"]
    if not token.strip() or "\r" in token or "\n" in token:
        raise ValueError("Invalid Mist token")
    session = mistapi.APISession(
        host=MIST_HOST,
        apitoken=token,
        show_cli_notif=False,
        console_log_level=0,
        logging_log_level=0,
    )
    session.login()
    response = mistapi.api.v1.orgs.sites.listOrgSites(session, org_id, page=1, limit=20)
    if response.status_code != 200 or not isinstance(response.data, list):
        raise RuntimeError("Site lookup failed")
    return len(response.data)
```

The SDK owns its transport. Review timeout, logging, redirect, retry and response-size behavior separately before deploying unattended. Inspect the SDK's pagination behavior before collecting further pages. If those policies need explicit controls, prefer the bundled client. For writes with either approach, follow the [change workflow](changes.md) and test uncertain outcomes with fake responses.

## Check the generated code

Run `python scripts/validate_tool.py PATH_TO_SCRIPT` against the saved Python source. Expect a pagination finding for the first example because its caller deliberately requests one page. Change the implementation if the actual task needs every site. The SDK snippet needs manual review because the validator cannot see through SDK methods. Test both a successful response and an unexpected response shape with network access disabled.

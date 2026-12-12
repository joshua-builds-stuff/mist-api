# Reusable Python helpers

Copy the modules you need from `examples/` beside your tool. [mist_bulk.py](../examples/mist_bulk.py) and [mist_export.py](../examples/mist_export.py) use the standard library. [mist_resolver.py](../examples/mist_resolver.py) imports [mist_client.py](../examples/mist_client.py). The client and [mist_testing.py](../examples/mist_testing.py) use `requests` from [examples/requirements.txt](../examples/requirements.txt).

## Resolve one target and test it offline

The following example uses only synthetic data. The fake session serves each response or Requests exception once. A call after the last fixture raises an assertion. Check the actual method, path, parameters and body as well as the result.

```python
from mist_client import MistClient
from mist_resolver import find_site_id
from mist_testing import FakeSession, response

session = FakeSession([response(200, [{"name": "HQ", "id": "site"}])])
with MistClient("synthetic", session=session) as client:
    assert find_site_id(client, "org", "hq") == "site"
(call,) = session.calls
assert call.method == "GET" and call.url.endswith("/api/v1/orgs/org/sites")
assert call.params == {"limit": 100, "page": 1}
assert call.json_body is None
session.assert_consumed()
```

Use `response(429, headers={"Retry-After": "2"})` or `requests.Timeout()` in the queue for failure tests. Pass `sleep=delays.append, retry_jitter=0` to the client after defining `delays = []` to record retry delays without sleeping. This fixture bypasses HTTP transport and authentication hooks. Test those separately. Never queue real credentials or tenant data.

| Function | Search scope |
| --- | --- |
| `find_org_id(client, org_name)` | Direct `org` privileges on `/self`. Site-only and MSP access need separate discovery. |
| `find_site_id(client, org_id, site_name)` | Sites in one organization |
| `find_device_id(client, site_id, device_name, device_type="switch")` | Configured devices at one site. Choose `ap`, `switch` or `gateway` explicitly. |
| `find_template_id(client, org_id, template_name)` | WLAN templates in one organization |

Names must match in full after trimming and case folding. The list lookups check subsequent pages for duplicates. A missing or ambiguous name raises `ValueError`. A matched row with a bad ID or conflicting scope raises `MistAPIError`. Always confirm the resolved ID before a change.

## Bound a batch and publish a complete report

This example counts records already in memory. It writes files to a temporary directory that is removed on exit.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from mist_bulk import run_bulk
from mist_export import atomic_write_csv, atomic_write_json

records = {"site-a": ["device"], "site-b": []}
results = run_bulk(
    list(records),
    lambda site: len(records[site]),
    max_targets=2,
    max_workers=2,
    starts_per_second=2,
)
if any(not r.ok for r in results):
    raise RuntimeError("Incomplete batch, retaining the previous report")
rows = [{"site": r.target, "count": r.value} for r in results]
with TemporaryDirectory() as folder:
    path = Path(folder)
    atomic_write_csv(path / "counts.csv", rows, fieldnames=["site", "count"])
    atomic_write_json(path / "counts.json", rows)
```

Set `max_targets` from an approved limit (1–1000). The batch rejects empty, duplicate or oversized input before calling the worker. Use canonical IDs. The pool runs 1–16 workers (default 1), spacing starts across the pool at 0.01–100 per second (default 1). A worker can make multiple calls, so budget separately for pagination, requests and retries. Give each concurrent job its own client with timeouts. In-flight jobs can finish after an interrupt.

Each result has `target`, `ok`, `value` and `error_type`. Results preserve input order. The helper records ordinary worker exceptions by class name, continues independent jobs and never retries a worker. Use the [change workflow](changes.md) for per-target approval, verification and recovery. Keep dependent steps sequential and stop after an unresolved prerequisite.

CSV output includes only the selected fields, escapes formula-like headings and values, and returns the row count. JSON output includes everything you supply. Select safe fields before passing data to either writer. Both replace the destination only after a complete write to a temporary file in the same directory. Keep reports outside the skill and source tree.

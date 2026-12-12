# Mist implementation cookbook

Use these recipes when a tool needs more than one API call or must distinguish stored settings from effective behavior. The examples use [Mist OpenAPI](openapi.md) export `2610.1.0`. Run the lookup commands from the skill directory against the export you plan to support. They only read documentation. Recheck operation details and tenant-specific assumptions before generating a writer.

## Explain which WLAN settings apply at a site

An SSID can occur on multiple WLANs. Identify the site and WLAN by ID, then collect three kinds of evidence.

| Question | Evidence to collect |
| --- | --- |
| What is configured at this site? | Page through `GET /api/v1/sites/{site_id}/wlans`. Keep missing fields distinct from explicit `false`, `null` and zero. |
| What does Mist derive for the site? | Request `GET /api/v1/sites/{site_id}/wlans/derived` with `wlan_id` and `resolve=true` for [site variables](https://networkingdocs.hpe.com/documentation/us/en/software/mist/mist-wan/topics/task/site-variables-with-wan-examples.html). Check for exactly one matching ID. The export lists no page parameters for this operation. |
| Where would a change belong? | Check the WLAN's `template_id`, the organization WLAN, template scope and any exceptions. A missing local match alone cannot identify the owner. Stop if the source or target is ambiguous. |

```bash
python scripts/query_spec.py batch show GET '/api/v1/sites/{site_id}/wlans' --next show GET '/api/v1/sites/{site_id}/wlans/derived'
python scripts/query_spec.py batch schema wlan --property enabled --next schema wlan --property wlan_limit_down_enabled --next schema wlan --property wlan_limit_down
```

Evaluate each feature with its own enable flag. This offline example uses [configuration helpers](config.md) against a synthetic derived row.

```python
from mist_config import MISSING, resolve_field

row = {"enabled": True, "wlan_limit_down": 8000, "wlan_limit_down_enabled": False}
limit = resolve_field(
    "wlan_limit_down",
    layers=[("derived", row)],
    enabled_by="wlan_limit_down_enabled",
)
assert limit.value == 8000 and limit.enabled is False
assert limit.active_value is MISSING
```

Report the downlink limit as disabled. If its flag is missing, report unknown unless a verified default applies and label that assumption. If the flag is true but the value is absent or an unresolved variable, report an unresolved limit. Check the WLAN's own `enabled` and device applicability separately. A derived configuration does not prove an AP is broadcasting or enforcing it. Verify operational claims with device or client data.

Use named layers only when that resource's precedence and merge rules are established. For example, [switch configuration](https://networkingdocs.hpe.com/documentation/us/en/software/mist/mist-wired/topics/concept/wired-config-overview.html) has organization, site and device levels. Reusing that hierarchy for every WLAN field or concatenating inherited lists can give the wrong answer.

## Plan a cross-organization copy

Start with a read-only plan. For a WLAN associated with a template, inspect the references on both the WLAN and the template.

```bash
python scripts/query_spec.py batch schema wlan --property template_id --next schema template --property applies --next schema template --property exceptions --next schema template --property deviceprofile_ids
python scripts/query_spec.py batch show GET '/api/v1/orgs/{org_id}/templates' --next show POST '/api/v1/orgs/{org_id}/wlans'
```

1. Inventory both organizations with separately scoped clients. Record the cloud, organization, object kind and source ID for each dependency. Match a destination by approved identity and verify its contents. A name match is only a candidate.
2. For each field that references another object, record the required mapping. Include `applies.org_id`, `applies.site_ids`, `applies.sitegroup_ids`, exceptions and device profile filters when present. Confirm that destination group membership and variables produce the intended scope.
3. Resolve prerequisites before dependents. For example, map the destination site group, then the WLAN template, then the WLAN referencing that template. Block missing mappings, duplicate candidates and dependency cycles. Never drop an unresolved exclusion, which could expand coverage.
4. Translate only identified reference fields. Omit source object IDs and server metadata. Re-provision secrets through the approved secret source. Never copy masked credentials or perform a global string replacement.

This synthetic example shows one edge in the dependency graph. The mapping is scoped to one reviewed destination organization and cloud.

```python
mapped = {("source-org", "wlan-template", "source-template"): "target-template"}
source = {"ssid": "Guest", "template_id": "source-template"}
key = ("source-org", "wlan-template", source["template_id"])
if key not in mapped:
    raise ValueError("Unresolved WLAN template")
planned_fields = {"ssid": source["ssid"], "template_id": mapped[key]}
```

These fields are a plan fragment. Validate the complete request and preview all affected sites before requesting approval. A newly created destination object gets its mapping only after verification. After a partial failure, stop dependent writes, reconcile the confirmed destination IDs and regenerate the plan. Verify both included and excluded sites using derived reads.

## Track an asynchronous inventory claim

```bash
python scripts/query_spec.py batch show POST '/api/v1/orgs/{org_id}/claims' --next show GET '/api/v1/orgs/{org_id}/claims/{claim_id}' --next schema response_async_claim_status --property status
```

For this operation a successful HTTP 200 can mean that inventory work is queued. License processing with `type=all` may already have occurred. Once an approved submission returns a `claim_id`, retain it privately with the cloud, organization and expected inventory count. Never retain the activation code in logs.

| Read result | Next action |
| --- | --- |
| `prepared` or `ongoing` | Poll the same claim's GET with bounded delays, a finite request timeout and an overall deadline. Use the existing read retry policy. |
| `done` | Check `failed`, `succeed` and `total` against the expected count. Use `detail=true` to reconcile individual failures. Verify resulting inventory before continuing. |
| Missing or unknown status, inconsistent counts or deadline reached | Preserve the job reference and mark the result unresolved or partial. Resume reads separately. |
| Submission timed out before receiving an ID | Reconcile `GET /api/v1/orgs/{org_id}/claims` and the expected inventory. If the job cannot be identified uniquely, stop for review. |

A finished job reporting two successes and one failure is partial. Never replay the entire claim on a timeout. Look up each operation's own status schema before reusing this polling pattern.

## Build the smallest safe write

```bash
python scripts/query_spec.py batch show PUT '/api/v1/sites/{site_id}/wlans/{wlan_id}' --next schema wlan --property id --next schema wlan --property ssid
```

For a site-owned WLAN rename, `id` is read-only and `ssid` is required. Allow only `ssid` in the change body. Treat absent fields, explicit nulls and empty lists as distinct. Check replacement behavior and required companion fields for every new operation, especially when a request and response share a model. Never replay an entire GET or derived response as a PUT.

Use the [change helpers](changes.md) and [WLAN example](../examples/update_wlan_stub.py) for confirmation, stale-read checks, verification and rollback. Before rollout, test a concurrent edit, a rejected write, a timeout after acceptance and an unavailable verification read. Preserve a separate pending record when both the write and its verification are uncertain.

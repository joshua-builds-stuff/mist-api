# Review a generated Python tool before use

From the installed skill directory, use Python 3.10+ and the same cached Mist export used for design. The reviewer uses the standard library. It reads one UTF-8 Python file up to 512 KiB, parses it as syntax and never imports or executes the target. It does not fetch references, contact a tenant or require a token.

```bash
python scripts/refresh_openapi.py --offline
python scripts/validate_tool.py examples/list_sites.py
python scripts/validate_tool.py --json /absolute/path/to/generated.py
```

Use `--spec /absolute/path/to/export.json` for a chosen export outside the installation. The default cache follows [the query tools](openapi.md). Record the export version with the review.

| Exit status | Meaning | Next step |
| --- | --- | --- |
| 0 | No findings in the supported checks | Test with synthetic responses and review remaining assumptions. |
| 1 | One or more findings, including manual review | Inspect the reported lines. Correct mistakes and rerun. Record unresolved cases and intentional choices. |
| 2 | Input, syntax, cache or analysis error | Fix the input. No review result is available. |

`--json` prints an array of objects with `line`, `code` and `message` on success or findings. Input errors go to stderr. Findings omit source text, paths, IDs and payload values. The line can point to a local assignment. For example, a single-page call such as `client.request_json("GET", f"/orgs/{org_id}/sites")` produces `pagination` with a page-based export. Use `client.paginate` for a complete page/limit array or explicitly label a first-page sample.

## What to check

- **Operations.** The reviewer recognizes `request_json`, `request` and `paginate`, plus common Requests calls. For a `FieldChange` constructor it checks GET and PUT availability and the field name. Review the value supplied later and the actual confirmation separately. It matches literal paths and f-strings with variable ID segments. Use the client-relative path for MistClient and include `/api/v1` in a full HTTPS URL. Check missing methods, unknown paths, deprecated operations and unsupported arguments with `query_spec.py show`.
- **Parameters and payloads.** Check required and undocumented query keys, missing JSON bodies, required writable fields, unexpected keys, read-only and deprecated fields, arrays, primitive types, literal choices and some length and numeric bounds. For `schema-review`, inspect `operation` and `schema --property`. Only local references are followed. Conjunctions combine properties and a branch with no findings can satisfy an alternative. A field missing from a documented model warrants review even if the server accepts extra properties.
- **Pagination.** Check the response model as well as `page` and `limit`. A search result with a nested `results` array needs its own traversal. Confirm page termination, duplicates, limits and interrupted reads in tests.
- **Credentials and retries.** Inspect literal token arguments, sensitive names in assignments, mappings and output, unsafe retry settings and direct HTTP transport warnings. Review aliases, custom transports, timeouts, response sizes, redirects, logs and exceptions manually. Use a dedicated secret scan as well.
- **Writes.** Every recognized write gets a review finding even when intentional. Verify exact last-minute confirmation, a bounded target list, stale-state detection, minimal payload, one write attempt and verified recovery. A static check cannot establish authorization or prove a runtime safeguard. Follow [change guidance](changes.md).

## Boundaries

This is a conservative source review. It uses simple local bindings and methods by name. It does not model control flow, mutation through aliases, all wrappers, computed URLs, every Requests calling convention, or the complete JSON Schema language. It cannot verify actual ID values, live permissions, feature applicability or retry behavior inside a dependency. The first 200 recognized calls are reviewed. A limit finding means work remains. Review each relevant file, including helper implementations. SDK calls require [version-specific review](choosing-tools.md). No recognized calls also produces a finding. For Terraform, events, cURL or other languages use the matching reference and native checks.

Before delivery, test the generated code separately with [offline fixtures](helpers.md). Include empty and multi-page reads, rejected requests, timeouts and partial results. For writes also test stale state, refusal of mismatched confirmation, verification failure and rollback after a later edit. Keep live testing separate and require explicit approval for any mutation.

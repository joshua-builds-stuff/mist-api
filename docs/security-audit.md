# Security audit data: mist-api

**TL;DR:** The static scan flagged one synthetic URL in a test. The history scan found no unexpected secret candidates. The development dependency audit reported no known vulnerabilities.

<!-- wtfm:revision -->
> Documents **v1.0.1** (`f62dd3c`) · Doc revision **2** · Updated 2026-12-11
> Latest change: Refresh the test count, fixture location and dependency audit scope.
<!-- /wtfm:revision -->

These checks cover the source, tests, and installed packages. They do not assess a live Mist tenant.

## Summary

- High: **1** (reviewed: test data, not a credential)
- Medium: **0**
- Low: **0**

## Checks performed

| Check | Result |
| --- | --- |
| Text files scanned for secret-like strings (static scan) | 66 files, 1 finding (below) |
| `python tools/check_secrets.py` (tracked files and reachable Git history) | `no unexpected secret candidates` |
| `bandit -q -r scripts examples` | No issues reported |
| Dependency audit | The separate `pip-audit -r requirements-dev.txt` check reported no known vulnerabilities. See [verification scope](#verification-scope). |
| Security policy (`SECURITY.md`) | Present |
| GitHub Actions workflows reviewed | 1 (`ci.yml`): `permissions: contents: read`, actions pinned to commit SHAs |
| Lockfiles | No lockfile. Dependencies are version ranges in `requirements-dev.txt` and `examples/requirements.txt` |

## Findings

| Severity | Check | Location | Note |
|---|---|---|---|
| high | `secret-string:url-credentials` | `tests/test_examples.py:106` | The test uses a fake URL to check that `normalize_base_url` rejects embedded credentials. The history scanner exempts only this fixture line and detector. |

## Verification scope

```mermaid
flowchart LR
    S[Source and tests] --> A[Static checks and Bandit]
    G[Tracked files and Git history] --> B[Secret scan]
    D[Development requirements] --> C[Dependency audit]
    P[Package advisories] --> C
```

*Each check covers a different input. Only the dependency audit relies on advisory data.*

The disposable clone of `f62dd3c` used Python 3.13.16 with loopback traffic only. All 309 tests and 45 subtests passed. The command checks used cached Mist API export `2610.1.0`. The clone skipped the live download, update check and tenant requests.

The dependency audit ran separately in the development checkout. The static documentation scan flagged the synthetic URL above. The test confirms that the client rejects a URL with embedded credentials. The scan found no other matches. These checks cover the reviewed source and package versions. Repeat the dependency audit when dependencies change.

## Network access by the project

| Code | Destination | When |
| --- | --- | --- |
| `scripts/refresh_openapi.py` | `https://networkingdocs.hpe.com` only. Redirects to other hosts are blocked. | Only when you run it without `--offline`. |
| `scripts/refresh_openapi.py` update check | `https://raw.githubusercontent.com` (`VERSION`, 64 bytes, no redirects) | After a successful download. `MIST_SKILL_UPDATE_CHECK=0` turns it off. |
| `examples/mist_client.py` | Official Mist API hosts over HTTPS. Other hosts need `--allow-custom-base-url`. | When a REST script makes an authenticated request. The explicit token takes precedence over session and `.netrc` logins. |
| `examples/webhook_receiver.py` | Listens on loopback. Other addresses need `--allow-non-loopback`. | Only when you run it. |

The optional SDK example in the [implementation guide](../references/choosing-tools.md) uses its own transport. Mock the session constructor in offline tests. It can contact Mist before an explicit login call.

## Reporting a vulnerability

See [SECURITY.md](../SECURITY.md). Do not open a public issue for a vulnerability.

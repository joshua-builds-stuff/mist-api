# Security audit data: mist-api

**TL;DR:** The static scan flagged one synthetic URL in a test. The history scan found no unexpected secret candidates. Cached PyPI data showed no known vulnerabilities in the 36 packages checked.

<!-- wtfm:revision -->
> Documents **v1.0.1** (`292c43f`) · Doc revision **1** · Updated 2026-12-11
> Latest change: Record the static scan, reviewed fixture, and offline dependency audit.
<!-- /wtfm:revision -->

These checks cover the source, tests, and installed packages. They do not assess a live Mist tenant.

## Summary

- High: **1** (reviewed: test data, not a credential)
- Medium: **0**
- Low: **0**

## Checks performed

| Check | Result |
| --- | --- |
| Text files scanned for secret-like strings (static scan) | 45 files, 1 finding (below) |
| `python tools/check_secrets.py` (tracked files and reachable Git history) | `no unexpected secret candidates` |
| `bandit -q -r scripts examples` | No issues reported |
| Dependency audit | 36 installed distributions checked against cached PyPI responses. See [verification scope](#verification-scope). |
| Security policy (`SECURITY.md`) | Present |
| GitHub Actions workflows reviewed | 1 (`ci.yml`): `permissions: contents: read`, actions pinned to commit SHAs |
| Lockfiles | No lockfile. Dependencies are version ranges in `requirements-dev.txt` and `examples/requirements.txt` |

## Findings

| Severity | Check | Location | Note |
|---|---|---|---|
| high | `secret-string:url-credentials` | `tests/test_examples.py:105` | The test uses a fake URL to check that `normalize_base_url` rejects embedded credentials. The history scanner exempts only this fixture line and detector. |

## Verification scope

```mermaid
flowchart LR
    S[Source and tests] --> A[Static checks and Bandit]
    G[Tracked files and Git history] --> B[Secret scan]
    D[Installed packages] --> C[Dependency audit]
    P[Cached PyPI responses] --> C
```

*Each check covers a different input. Only the dependency audit relies on advisory data.*

The disposable clone used Python 3.13.16 and allowed only loopback traffic. All 189 tests and 45 subtests passed. The query checks used cached Mist API export `2610.1.0`. The run skipped the live download, update check, and tenant requests.

The online `pip-audit --local` check could not refresh PyPI data under this network restriction. An offline run used the `pip-audit` library with cached responses for each exact package name and version, including pip 26.3.1. The responses date from 02:19–03:44 UTC on 12 December 2026. They do not cover later advisories. Run `pip-audit -r requirements-dev.txt` with network access for a current result.

## Network access by the project

| Code | Destination | When |
| --- | --- | --- |
| `scripts/refresh_openapi.py` | `https://networkingdocs.hpe.com` only. Redirects to other hosts are blocked. | Only when you run it without `--offline`. |
| `scripts/refresh_openapi.py` update check | `https://raw.githubusercontent.com` (`VERSION`, 64 bytes, no redirects) | After a successful download. `MIST_SKILL_UPDATE_CHECK=0` turns it off. |
| `examples/mist_client.py` | Official Mist API hosts over HTTPS. Other hosts need `--allow-custom-base-url`. | When a REST script makes an authenticated request. The explicit token takes precedence over session and `.netrc` logins. |
| `examples/webhook_receiver.py` | Listens on loopback. Other addresses need `--allow-non-loopback`. | Only when you run it. |

## Reporting a vulnerability

See [SECURITY.md](../SECURITY.md). Do not open a public issue for a vulnerability.

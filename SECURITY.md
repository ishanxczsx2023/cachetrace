# Security Policy

## Threat Model and Guarantees

`cachetrace` is designed as an offline, local-only diagnostic CLI:

1. **Zero network access:** The package declares zero runtime dependencies and makes no outbound network calls.
2. **Read-only log inspection:** `scan` and `explain` open JSONL transcript files strictly in read-only mode.
3. **Untrusted JSONL resilience:** Malformed lines, non-object JSON values, negative token counters, null fields, and truncated records are handled safely without executing code or crashing.
4. **Scoped write path:** Only `cachetrace doctor --fix` writes to disk, restricted to the specified ignore file (default `.claudeignore`).

## Supported Versions

Security fixes are applied to the latest `0.x` release on the `main` branch.

## Reporting a Vulnerability

Please do not open a public GitHub issue for security vulnerabilities. Instead, report privately via GitHub Security Advisories on `ishanxczsx2023/cachetrace` with:

- A minimal anonymized reproduction case (never include real API keys, tokens, or proprietary transcripts)
- Steps to reproduce and expected vs. actual behavior

Reports are acknowledged within 72 hours.

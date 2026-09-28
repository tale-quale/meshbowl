# Verification

Use the project's existing verification infrastructure before inventing new tests or procedures.

Prefer:

1. Existing automated tests and smoke suites.
2. Deterministic runtime checks.
3. Project-specific tooling documented in `CLAUDE.md` or `docs/epics/`.
4. Reproducible manual verification.

For every changed behavior, verify the behavior itself.

For bug fixes, reproduce the failure when practical and verify that it no longer occurs.

For measurable changes, record before/after measurements.

Never weaken or bypass verification to obtain a passing result.

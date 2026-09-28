# Recovery

When an implementation repeatedly fails verification:

1. Stop changing code blindly.
2. Inspect the failure and available evidence.
3. Determine whether the problem is local or architectural.
4. Fix the underlying cause when it is clear.
5. Re-run verification.

After two or three consecutive changes that trade equivalent gains for losses, treat the situation as a possible architectural deadlock.

Do not redesign the architecture speculatively.

If the correct solution requires a user decision, stop and report:

* the observed failure;
* the assumption causing the deadlock;
* a concrete example;
* the decision required.

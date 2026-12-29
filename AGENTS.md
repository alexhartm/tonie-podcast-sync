Read `SPEC.md` before every change and check the proposed change against it.
Resolve conflicts between the request, spec and existing behavior before editing.
If the intended behavior is unclear, ask the user first.

After every change, verify that code and spec agree. Update the spec and affected
tests in the same change for agreed behavior changes. Run `uv run pytest -m acceptance`
and any other relevant tests. Never weaken the spec to accommodate a regression.

Keep Cloud writes opt-in, including during troubleshooting. Never print `.tonie-credentials`, upload tickets or signed URLs.

# Rule review sign-off

Each rule is encoded by one teammate and reviewed by another against
`third_party/tau2-bench/data/tau2/domains/retail/policy.md` (tag v2.0.0).
Code: `src/planfix/model/rules.py`, `src/planfix/model/actions.py`; tests: `tests/test_rules.py`.

| Rule | Encoded by | Reviewed by | Date | Notes |
|---|---|---|---|---|
| R1 status gating | | | | |
| R2 one-shot item change | | | | Stricter than tau2: address/payment edits after item modification are rejected (policy.md) |
| R3 same-product replacement | | | | Exchange to the same option is rejected (policy.md); tau2 only checks this for modify |
| R4 payment | | | | |
| R5 authorization + confirmation | | | | Not enforced by tau2 at all |

## Documented differences from tau2

See the module docstring of `src/planfix/model/actions.py`. Every difference must be listed
there and covered by a test in `tests/test_tau2_agreement.py`.

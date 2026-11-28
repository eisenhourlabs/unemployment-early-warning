# Re-fit 2026: summary for review

Old model: 2026 (data known by 2026-01-01). New model: 2026 (data known by 2026-01-01), frozen 2026-11-28 23:25 UTC.
Nothing on the site changes until this pull request is merged.

## 1. Score weights (standardized inputs; weights >= 0)

**3-month model**

| Input | Old | New | Change |
| --- | --- | --- | --- |
| sahm | 0.459 | 0.459 | +0.000 |
| claims_low | 1.218 | 1.218 | +0.000 |
| claims_yoy | 0.145 | 0.145 | +0.000 |
| cont_yoy | 0.034 | 0.034 | +0.000 |
| temp_help | 0.407 | 0.407 | +0.000 |
| yield_curve | 0.000 | 0.000 | +0.000 |
| mfg | 0.403 | 0.403 | +0.000 |
| nfci | 0.600 | 0.600 | +0.000 |
| intercept | -3.759 | -3.759 | +0.000 |
| penalty C | 0.3 | 0.3 |  |
| training months | 493 | 493 | 0 |

**6-month model**

| Input | Old | New | Change |
| --- | --- | --- | --- |
| sahm | 0.458 | 0.458 | +0.000 |
| claims_low | 1.066 | 1.066 | +0.000 |
| claims_yoy | 0.000 | 0.000 | +0.000 |
| cont_yoy | 0.000 | 0.000 | +0.000 |
| temp_help | 0.654 | 0.654 | +0.000 |
| yield_curve | 0.000 | 0.000 | +0.000 |
| mfg | 0.408 | 0.408 | +0.000 |
| nfci | 0.995 | 0.995 | +0.000 |
| intercept | -2.483 | -2.483 | +0.000 |
| penalty C | 0.3 | 0.3 |  |
| training months | 490 | 490 | 0 |

**12-month model**

| Input | Old | New | Change |
| --- | --- | --- | --- |
| sahm | 0.145 | 0.145 | +0.000 |
| claims_low | 0.457 | 0.457 | +0.000 |
| claims_yoy | 0.000 | 0.000 | +0.000 |
| cont_yoy | 0.000 | 0.000 | +0.000 |
| temp_help | 0.542 | 0.542 | +0.000 |
| yield_curve | 0.651 | 0.651 | +0.000 |
| mfg | 0.000 | 0.000 | +0.000 |
| nfci | 0.794 | 0.794 | +0.000 |
| intercept | -0.904 | -0.904 | +0.000 |
| penalty C | 0.1 | 0.1 |  |
| training months | 484 | 484 | 0 |

## 2. Today (2026-11-28) under the old and the new model (same inputs, same seed)

|  | Old model | New model |
| --- | --- | --- |
| Score, 3 months | 0.7% | 0.7% |
| Score, 6 months | 3.2% | 3.2% |
| Score, 12 months | 35.3% | 35.3% |
| ur 3: middle (80% range) | 3.97 (3.73-4.22) | 3.97 (3.73-4.22) |
| ur 6: middle (80% range) | 3.87 (3.55-4.19) | 3.87 (3.55-4.19) |
| ur 12: middle (80% range) | 3.76 (3.23-4.89) | 3.76 (3.23-4.89) |
| cc 13: middle (80% range) | 1.09 (1.04-1.15) | 1.09 (1.04-1.15) |
| cc 26: middle (80% range) | 1.07 (0.99-1.17) | 1.07 (0.99-1.17) |

## 3. Backtest (2000 on): old vs. new

**Score**

| Measure | Old | New |
| --- | --- | --- |
| months_scored | 236 | 236 |
| skill_vs_base | 0.180 | 0.180 |
| amber_real | 5 | 5 |
| amber_false | 4 | 4 |
| red_real | 5 | 5 |
| red_false | 2 | 2 |

**Fans shown on the site**

| Target, horizon | Error vs. no change | Inside 50% range | Inside 80% range | Gate (new) |
| --- | --- | --- | --- | --- |
| ur 3 | 0.821 -> 0.823 | 49% -> 49% | 82% -> 81% | pass |
| ur 6 | 0.807 -> 0.809 | 51% -> 51% | 79% -> 79% | pass |
| ur 12 | 0.780 -> 0.779 | 51% -> 51% | 79% -> 79% | pass |
| cc 13 | 0.764 -> 0.764 | 51% -> 51% | 77% -> 76% | pass |
| cc 26 | 0.832 -> 0.834 | 44% -> 43% | 69% -> 71% | pass |

## 4. Gate

Every target and horizon shown on the site still passes.

## 5. Event list

No change to the event list.

## 6. Model card

**docs/model_card.md no longer matches the new files. Update the card (numbers, version line and its "What changed" table) in this pull request before merging, or the weekday refresh will fail its unit tests and skip the model step.**

- AssertionError: docs/model_card.md should contain '80% range held 81% / 79% / 79% of outcomes overall' (update the card)
- AssertionError: docs/model_card.md should contain 'frozen on 2026-11-28 on data known by 2026-01-01' (update the card)

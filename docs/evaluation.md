# How estimates are tested

Written on 11 Dec 2026, before training any further models.

**Development** (any model may be compared on these): learn from sales in Jan 2025-Apr 2026, set the
range on May-Jun 2026, score Jul-Aug 2026. September 2026 has been looked at too.

**Final test** (scored once, with the model already chosen): sales in **October and November 2026**,
using the Price Paid file released at the end of January 2027, so most will have been registered. The
code refuses to score these months unless told it's the final test. The chosen model's results are
reported whatever they are.

**Added 11 Dec 2026, before the final test.** Recent months flatter the results. In Jul-Aug 2025, 27% of
homes had no earlier sale; in Jul-Aug 2026 it's 14% so far, because homes new to the register take longer to
appear. So development now also scores **Jul-Aug 2025** (learning from Jan 2024-Apr 2025), which is the fairer
headline. The final test goes ahead as planned, then is scored again six months later and both are reported.

**Added 14 Dec 2026, before the final test.** The monthly [scorecard](scorecard.md) publishes how the live
model does on each month's new sales, so October and November 2026 sales will be scored before the final
test, as they are registered. The live model is the one already chosen, and no model will be trained, tuned
or put in use until the final test has been scored. The scorecard compares the estimates the site showed
(facts as of 15 Aug 2026) with later sales, which isn't the final test's method, so both are reported.

**Headline measures**

- *Typical miss*: the middle error, as a share of the real price. Half of estimates are closer.
- *Range right*: how often the real price fell inside the 80% range. It should be near 80%.
- *Range width*: the size of the range as a share of the estimate. Narrower is more useful.

**No seeing the future.** An estimate for a sale in month M uses a home's own sales only up to month
M-3, because sales take around two months to be registered, and never any after training ended.
`tests/test_leakage.py` changes later prices and checks that nothing moves.

**Limits**

- Existing homes only, sold normally: no new builds, repossessions or bulk sales.
- Today's file is used to recreate the past. Records corrected since then can't be undone.
- Local averages for *training* sales include other sales in the same period, some slightly later. Test
  sales never do.
- Data holds sale prices, not asking prices, and says nothing about condition or size.

## How the model was chosen

Ideas were compared on three older periods (Jul-Aug 2025, Nov-Dec 2025, Mar-Apr 2026). Jul-Aug 2026 was the
check. Typical miss; all scripts are in `spikes/model_search/`.

| Model | Three older periods | Jul-Aug 2026 |
|---|---:|---:|
| First model | 9.49% | 8.66% |
| + predict the gap from a simple guess | 9.38% | 8.57% |
| + closer local price trends | 9.20% | 8.44% |
| + what nearby homes sold for | 9.10% | 8.31% |
| + position on the map | 9.08% | 8.27% |
| + a bigger model | 9.00% | 8.21% |

Jul-Aug 2025 was used for choosing, so its score may be slightly kind.

## scikit-learn or Keras?

The rule was set before seeing any results: Keras had to cut the typical miss by at least 0.1 points on
the older periods, and Jul-Aug 2026 had to agree. It did, so **Keras is now the main model**.

| Model | Jul-Aug 2025 | Nov-Dec 2025 | Mar-Apr 2026 | Average | Check: Jul-Aug 2026 |
|---|---:|---:|---:|---:|---:|
| scikit-learn (gradient-boosted trees) | 8.92% | 9.15% | 8.93% | 9.00% | 8.21% |
| **Keras** | **8.79%** | **8.92%** | **8.78%** | **8.83%** | **8.09%** |
| Average of both | 8.74% | 8.94% | 8.76% | 8.81% | 8.04% |

- In all four periods, the 95% interval for the difference between Keras and scikit-learn excludes zero. A
  second random start gave the same answer in the two periods where it was tried.
- Averaging both was 0.02 points better than Keras alone. Not worth running two models.
- Eleven versions of Keras were tried on the older periods but only two sizes of scikit-learn model, so part of
  the gap may be extra tuning. Jul-Aug 2026 wasn't used to pick a version.
- What mattered most was limiting how much Keras memorises about each small area.

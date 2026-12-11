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

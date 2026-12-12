# Model card

**What it does.** Estimates what an existing home in England or Wales would sell for, as a middle estimate and
a range meant to hold the real price 80% of the time. Not a valuation, and not advice.

**Model.** A Keras neural network. It learns how far off a simple guess usually is: the home's last sale
brought up to date with local prices or, if it hasn't sold before, its postcode's average. It also learns a
short description of each district, postcode area and sector. The low, middle and high ends are its three
outputs. The low and high ends are then widened or narrowed by type of home, and by whether it has sold
before, until each group's range is right 80% of the time on two months of sales the network didn't learn from.
It replaced gradient-boosted trees ([comparison](evaluation.md#scikit-learn-or-keras)).

**Data.** HM Land Registry Price Paid Data, sales at full market value, plus postcode positions from Ordnance
Survey. Nothing about size, condition or asking prices. [Sources and credits](data.md).

**What it knows about a home**

- Its type, whether it's freehold, and whether it's a flat in a larger building.
- Its own earlier sales, brought up to date with local price trends.
- Averages for its postcode, street, sector, postcode area and district, and how many sales each is based on.
- Recent sales of similar nearby homes, and how far away they were.
- Where its postcode is.

**Results** on sales the model never saw ([how it's tested](evaluation.md)):

| Sales in | Homes | Typical miss | Range right | Range width |
|---|---|---:|---:|---:|
| Jul-Aug 2025 | All | 8.8% | 80.1% | 37% |
| | Sold before | 7.7% | 80.1% | 33% |
| | No earlier sale found | 12.9% | 80.2% | 53% |
| Jul-Aug 2026 | All | 8.1% | 80.4% | 35% |

The range was right 76-85% of the time in every county with at least 500 sales. Full results, including by
type and price: `results/development.json`.

**Where it does worse**

- Homes with no earlier sale on record: misses are about two-thirds bigger, and ranges wider.
- Cheaper homes (estimate under £150k: 11.6% typical miss) and expensive ones (over £600k: 10.3%).
- Detached homes (9.8%), which vary more.
- Anything the records can't see: an extension, a renovation, a home in poor repair.

**Not covered.** New builds, repossessions, bulk sales, and homes outside England and Wales.

**Files.** `houseprices export` saves:

- `model.onnx`: the network, which can be run without Python.
- `model.json`: everything needed to prepare its inputs and set the range.
- `parity.json`: 500 example homes and their expected answers, for checking a version written in another
  language.

The ONNX copy agrees with Keras to within 0.0002% of the price. Each run is recorded with MLflow in `mlruns/`.

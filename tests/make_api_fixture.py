"""Write a tiny model, trained on made-up sales, for the C# tests. Run after changing the bundle.

uv run python tests/make_api_fixture.py
"""

from pathlib import Path

from conftest import add_locations, made_up_sales

from houseprices.bundle import save
from houseprices.evaluate import DEVELOPMENT, dataset
from houseprices.neural import SETTINGS, NeuralModel
from houseprices.sales import add_keys

TARGET = Path(__file__).parents[1] / "api" / "HousePrices.Tests" / "fixture"

if __name__ == "__main__":
    sales = add_locations(add_keys(made_up_sales()))
    data = dataset(sales, DEVELOPMENT["Jul-Aug 2026"])
    tiny = SETTINGS | {"layers": (32,), "batch": 64, "rate": 3e-3, "max_epochs": 15}
    model = NeuralModel(settings=tiny).fit(data["learn"], data["adjust"])
    difference = save(model, TARGET, data["test"], {"note": "made-up sales, for tests only"})
    print(f"wrote {TARGET}, ONNX matches Keras within {difference:.1g}")

"""Hackathon-day rehearsal on data the model has never seen.

Builds a brand-new synthetic year (a different seed) and writes it in a different, messier
file layout (text ids, day-first dates, coordinates instead of distance, '(min) 24' labels),
split like the real day:
  history.csv       labelled orders before the test window (the "dev data")
  test.csv          the last two months WITHOUT labels (the "17:00 release")
  test_labels.csv   the true times, kept aside like the judges' labels

scripts/rehearsal.sh then runs the real pipeline on these files with
DATASET=datasets/example_kaggle_style.json and scores the predictions file once.

    python -m delivery.rehearsal <out_dir> [seed]
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

from delivery.config import settings
from delivery.generate import generate
from delivery.logs import get_logger

log = get_logger(__name__)

TEST_FROM = "2025-11-01"
WEATHER = {"sunny": "conditions Sunny", "cloudy": "conditions Cloudy", "foggy": "conditions Fog",
           "rainy": "conditions Windy", "stormy": "conditions Stormy"}
VEHICLE = {"bicycle": "bicycle ", "scooter": "scooter ", "motorcycle": "motorcycle ", "ev_scooter": "electric_scooter "}
CENTRE = (12.9716, 77.5946)


def to_kaggle_style(orders: pd.DataFrame, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    ts = pd.to_datetime(orders["order_ts"])
    rest = orders["restaurant_id"].to_numpy()
    rest_rng = np.random.default_rng(1)
    offsets = rest_rng.uniform(-0.08, 0.08, size=(rest.max() + 1, 2))
    r_lat, r_lon = CENTRE[0] + offsets[rest, 0], CENTRE[1] + offsets[rest, 1]
    dist = orders["distance_km"].abs().to_numpy()
    bearing = rng.uniform(0, 2 * np.pi, len(orders))
    d_lat = r_lat + dist / 111.0 * np.cos(bearing)
    d_lon = r_lon + dist / (111.0 * np.cos(np.radians(r_lat))) * np.sin(bearing)
    picked = ts + pd.to_timedelta(orders["prep_time_min"], unit="min")
    festival = (ts >= settings.festival_start) & (ts < settings.festival_end)

    def text(series: pd.Series, mapping: dict | None = None, suffix: str = "") -> pd.Series:
        out = series.map(lambda v: mapping.get(str(v).strip().lower(), str(v)) if mapping else f"{v}{suffix}")
        return out.where(series.notna(), "NaN ")

    return pd.DataFrame(
        {
            "ID": orders["order_id"].map(lambda i: f"0x{i:06x} "),
            "Delivery_person_ID": orders["rider_id"].map(lambda i: f"RID{i:05d} "),
            "Delivery_person_Ratings": text(orders["rider_rating"]),
            "Restaurant_latitude": r_lat.round(6),
            "Restaurant_longitude": r_lon.round(6),
            "Delivery_location_latitude": d_lat.round(6),
            "Delivery_location_longitude": d_lon.round(6),
            "Order_Date": ts.dt.strftime("%d-%m-%Y"),
            "Time_Orderd": ts.dt.strftime("%H:%M:%S"),
            "Time_Order_picked": picked.dt.strftime("%H:%M:%S").fillna("NaN"),
            "Weatherconditions": text(orders["weather"], WEATHER),
            "Road_traffic_density": text(orders["traffic"].str.title(), suffix=" "),
            "Type_of_vehicle": text(orders["vehicle_type"], VEHICLE),
            "multiple_deliveries": orders["active_orders"],
            "Festival": np.where(festival, "Yes ", "No "),
            "City": orders["zone"].str.replace("_", " ").str.title() + " ",
            "Time_taken(min)": orders["delivery_min"].map(lambda m: f"(min) {int(round(m))}"),
        }
    )


def main(out_dir: str, seed: int = 7) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    orders = generate(seed=seed)["orders"]
    styled = to_kaggle_style(orders, seed)
    is_test = pd.to_datetime(orders["order_ts"]) >= TEST_FROM
    styled[~is_test].to_csv(out / "history.csv", index=False)
    styled[is_test].drop(columns="Time_taken(min)").to_csv(out / "test.csv", index=False)
    labels = styled.loc[is_test, ["ID", "Time_taken(min)"]].copy()
    labels["Time_taken(min)"] = orders.loc[is_test, "delivery_min"].to_numpy()  # exact, for scoring
    labels.to_csv(out / "test_labels.csv", index=False)
    log.info("rehearsal files in %s: history %d rows, test %d rows (seed %d)", out, (~is_test).sum(),
             is_test.sum(), seed)


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 7)

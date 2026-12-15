"""Seeded synthetic order generator.

Every relationship below is an assumption we chose on purpose and is listed in DATA.md.
The same SEED and N_ORDERS always produce the same files.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from delivery.config import VEHICLES, ZONES, settings
from delivery.logs import get_logger

log = get_logger(__name__)

ZONE_CONGESTION = dict(zip(ZONES, [1.25, 1.0, 0.95, 1.05, 1.0, 0.9, 0.8, 1.35], strict=True))
ZONE_HANDOFF_EXTRA = dict(zip(ZONES, [0.5, 0.0, 0.0, 0.0, 0.0, 2.0, 1.0, 2.5], strict=True))
VEHICLE_SPEED_KMH = {"bicycle": 12.0, "scooter": 22.0, "motorcycle": 26.0, "ev_scooter": 20.0}
TRAFFIC_SPEED = {"low": 1.0, "medium": 0.85, "high": 0.65, "jam": 0.45}
WEATHER_SPEED = {"sunny": 1.0, "cloudy": 0.97, "rainy": 0.8, "stormy": 0.6, "foggy": 0.85}

# Relative order volume by hour of day (lunch and dinner peaks).
HOUR_WEIGHT = np.array(
    [0.6, 0.35, 0.2, 0.1, 0.05, 0.05, 0.15, 0.4, 0.8, 1.0, 1.1, 1.6,
     2.6, 2.8, 2.0, 1.2, 1.0, 1.3, 1.9, 2.8, 3.2, 2.9, 2.0, 1.2]
)


def _in_festival(ts: pd.Series) -> np.ndarray:
    return ((ts >= settings.festival_start) & (ts < settings.festival_end)).to_numpy()


def _city_weather(rng: np.random.Generator, slots: pd.DatetimeIndex) -> np.ndarray:
    """One weather value per hour for the whole city, persistent within a day."""
    month = slots.month.to_numpy()
    hour = slots.hour.to_numpy()
    n_days = len(slots) // 24
    # Draw a "day type" then let individual hours drift from it.
    day_month = month[::24]
    monsoon = np.isin(day_month, [6, 7, 8, 9])
    winter = np.isin(day_month, [12, 1])
    day_rain = rng.random(n_days) < np.where(monsoon, 0.45, 0.08)
    day_storm = day_rain & (rng.random(n_days) < np.where(monsoon, 0.25, 0.1))
    day_cloud = rng.random(n_days) < 0.3
    day_rain_h = np.repeat(day_rain, 24)
    day_storm_h = np.repeat(day_storm, 24)
    day_cloud_h = np.repeat(day_cloud, 24)
    drift = rng.random(len(slots))
    weather = np.full(len(slots), "sunny", dtype=object)
    weather[day_cloud_h] = "cloudy"
    weather[day_rain_h & (drift < 0.6)] = "rainy"
    weather[day_storm_h & (drift < 0.35)] = "stormy"
    fog_hours = np.isin(hour, [0, 1, 2, 3, 4, 5, 6, 7, 22, 23])
    fog = np.repeat(winter, 24) & fog_hours & (drift < 0.35)
    weather[fog] = "foggy"
    return weather


def generate(n_orders: int | None = None, seed: int | None = None) -> dict[str, pd.DataFrame]:
    n = n_orders or settings.n_orders
    rng = np.random.default_rng(seed if seed is not None else settings.seed)
    log.info("generating %d orders with seed %s", n, seed if seed is not None else settings.seed)

    # ---- dimensions -------------------------------------------------------
    zones = pd.DataFrame(
        {
            "zone": ZONES,
            "congestion_factor": [ZONE_CONGESTION[z] for z in ZONES],
        }
    )
    n_rest = max(40, n // 1250)
    restaurants = pd.DataFrame(
        {
            "restaurant_id": np.arange(1, n_rest + 1),
            "zone": rng.choice(ZONES, n_rest, p=[0.2, 0.14, 0.14, 0.12, 0.12, 0.06, 0.12, 0.1]),
            "prep_base_min": rng.uniform(8, 26, n_rest).round(1),
        }
    )
    popularity = rng.zipf(1.6, n_rest).astype(float)
    popularity = np.minimum(popularity, 50)
    popularity /= popularity.sum()

    n_riders = max(120, n // 330)
    skill = np.clip(rng.normal(1.0, 0.09, n_riders), 0.75, 1.25)
    riders = pd.DataFrame(
        {
            "rider_id": np.arange(1, n_riders + 1),
            "home_zone": rng.choice(ZONES, n_riders),
            "vehicle_type": rng.choice(VEHICLES, n_riders, p=[0.1, 0.45, 0.35, 0.1]),
            "skill": skill,
        }
    )

    # ---- timestamps -------------------------------------------------------
    slots = pd.date_range(settings.data_start, settings.data_end, freq="h", inclusive="left")
    ts_series = pd.Series(slots)
    w = HOUR_WEIGHT[slots.hour]
    w = w * np.where(slots.dayofweek >= 5, 1.25, 1.0)
    w = w * np.where(_in_festival(ts_series), 1.6, 1.0)
    w = w * np.linspace(0.9, 1.1, len(slots))  # slow growth through the year
    slot_idx = np.sort(rng.choice(len(slots), size=n, p=w / w.sum()))
    order_ts = slots[slot_idx] + pd.to_timedelta(rng.integers(0, 3600, n), unit="s")
    order_ts = pd.Series(order_ts).sort_values().reset_index(drop=True)
    slot_idx = np.sort(slot_idx)
    hour = order_ts.dt.hour.to_numpy()
    dow = order_ts.dt.dayofweek.to_numpy()
    festival = _in_festival(order_ts)
    peak = np.isin(hour, [12, 13, 19, 20, 21])

    # ---- who serves the order ----------------------------------------------
    rest_idx = rng.choice(n_rest, size=n, p=popularity)
    zone = restaurants["zone"].to_numpy()[rest_idx]
    rider_idx = rng.integers(0, n_riders, n)
    riders_by_zone = {z: np.flatnonzero(riders["home_zone"].to_numpy() == z) for z in ZONES}
    local = rng.random(n) < 0.85
    for z in ZONES:
        pool = riders_by_zone[z]
        mask = local & (zone == z)
        if len(pool) and mask.any():
            rider_idx[mask] = pool[rng.integers(0, len(pool), mask.sum())]
    vehicle = riders["vehicle_type"].to_numpy()[rider_idx]
    rider_skill = skill[rider_idx]

    # ---- order attributes known at order time --------------------------------
    distance = np.exp(rng.normal(np.log(3.2), 0.55, n))
    distance = np.where(vehicle == "bicycle", distance * 0.6, distance)
    distance = np.clip(distance, 0.3, 20).round(2)

    weather = _city_weather(rng, slots)[slot_idx]

    rush = np.isin(hour, [8, 9, 10, 17, 18, 19, 20, 21])
    congestion = np.array([ZONE_CONGESTION[z] for z in zone])
    traffic_score = (
        0.9 * rush
        + 0.5 * peak
        + 0.6 * np.isin(weather, ["rainy", "stormy"])
        + 0.7 * festival
        - 0.4 * ((dow >= 5) & (hour < 12))
        - 0.8 * np.isin(hour, [0, 1, 2, 3, 4, 5])
        + 1.2 * (congestion - 1.0)
        + rng.normal(0, 0.45, n)
    )
    traffic = np.select(
        [traffic_score < 0.3, traffic_score < 1.0, traffic_score < 1.7],
        ["low", "medium", "high"],
        default="jam",
    )

    active_orders = np.clip(
        rng.poisson(0.5 + 0.7 * peak + 0.5 * festival, n), 0, 4
    ).astype(int)

    prep_base = restaurants["prep_base_min"].to_numpy()[rest_idx]
    prep_quoted = prep_base * (1 + 0.25 * peak) * (1 + 0.2 * festival) + rng.normal(0, 2, n)
    prep_quoted = np.clip(prep_quoted, 3, 60).round().astype(int)

    rating = np.clip(4.0 + (rider_skill - 1.0) * 5 + rng.normal(0, 0.15, n), 2.5, 5.0).round(1)

    # ---- the outcome ----------------------------------------------------------
    actual_prep = prep_quoted * np.exp(rng.normal(0, 0.15, n)) + 3.0 * festival
    rider_to_restaurant = rng.uniform(3, 9, n) / np.array([TRAFFIC_SPEED[t] for t in traffic]) ** 0.5
    speed = (
        np.array([VEHICLE_SPEED_KMH[v] for v in vehicle])
        * np.array([TRAFFIC_SPEED[t] for t in traffic])
        * np.array([WEATHER_SPEED[x] for x in weather])
        * np.where((vehicle == "bicycle") & np.isin(weather, ["rainy", "stormy"]), 0.85, 1.0)
        * rider_skill
    )
    travel = distance / speed * 60
    stacking = active_orders * rng.uniform(2, 5, n)
    handoff = rng.uniform(2, 4, n) + np.array([ZONE_HANDOFF_EXTRA[z] for z in zone])
    incident = rng.random(n) < 0.03
    noise = rng.normal(0, 2.5, n) + incident * rng.exponential(15, n)
    delivery = np.maximum(actual_prep, rider_to_restaurant) + travel + stacking + handoff + noise
    delivery = np.clip(delivery, 8, 180).round(1)

    orders = pd.DataFrame(
        {
            "order_id": np.arange(1, n + 1),
            "order_ts": order_ts.dt.strftime("%Y-%m-%d %H:%M:%S"),
            "restaurant_id": rest_idx + 1,
            "rider_id": rider_idx + 1,
            "zone": zone,
            "distance_km": distance,
            "prep_time_min": prep_quoted.astype(float),
            "weather": weather,
            "traffic": traffic,
            "rider_rating": rating,
            "active_orders": active_orders,
            "vehicle_type": vehicle,
            "delivery_min": delivery,
        }
    )
    orders = _inject_mess(orders, rng)
    riders_out = riders[["rider_id", "home_zone", "vehicle_type"]]
    restaurants_out = restaurants[["restaurant_id", "zone"]]
    log.info("generated %d raw rows (including injected mess)", len(orders))
    return {
        "orders": orders,
        "riders": riders_out,
        "restaurants": restaurants_out,
        "zones": zones,
    }


def _inject_mess(df: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    """Add the kinds of problems real exports have. Rates are listed in DATA.md."""
    df = df.copy()
    n = len(df)

    def pick(rate: float) -> np.ndarray:
        return rng.random(n) < rate

    df["rider_rating"] = df["rider_rating"].astype(float)
    df.loc[pick(0.04), "rider_rating"] = np.nan
    df["weather"] = df["weather"].astype(object)
    df.loc[pick(0.015), "weather"] = None
    variants = pick(0.02) & df["weather"].notna().to_numpy()
    df.loc[variants, "weather"] = df.loc[variants, "weather"].map(
        lambda s: rng.choice([s.title(), f" {s.upper()} ", f"{s} "])
    )
    df["traffic"] = df["traffic"].astype(object)
    df.loc[pick(0.01), "traffic"] = None
    df.loc[pick(0.005), "prep_time_min"] = np.nan
    bad_dist = pick(0.0015)
    df.loc[bad_dist, "distance_km"] = -df.loc[bad_dist, "distance_km"]
    bad_target = pick(0.001)
    df.loc[bad_target, "delivery_min"] = rng.choice([0.5, 1.0, 2.0, 999.0], bad_target.sum())
    dupes = df.sample(frac=0.001, random_state=int(rng.integers(0, 2**31 - 1)))
    return pd.concat([df, dupes]).sort_values(["order_ts", "order_id"]).reset_index(drop=True)


def write_raw(frames: dict[str, pd.DataFrame]) -> None:
    """Only the orders export is written: like real data, rider skill and restaurant
    settings stay hidden inside the generator."""
    raw = settings.data_dir / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    path = raw / "orders.csv"
    frames["orders"].to_csv(path, index=False)
    log.info("wrote %s (%d rows)", path, len(frames["orders"]))


def main() -> None:
    write_raw(generate())


if __name__ == "__main__":
    main()

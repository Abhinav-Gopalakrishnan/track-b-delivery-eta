"""Mapping organiser-style files onto canonical columns (datasets/*.json)."""

from __future__ import annotations

import io

import pandas as pd
import pytest

from delivery.clean import clean_orders
from delivery.config import ROOT
from delivery.dataset import load_config, slug, standardise

KAGGLE_STYLE = """ID,Delivery_person_ID,Delivery_person_Ratings,Restaurant_latitude,Restaurant_longitude,\
Delivery_location_latitude,Delivery_location_longitude,Order_Date,Time_Orderd,Time_Order_picked,\
Weatherconditions,Road_traffic_density,Type_of_vehicle,multiple_deliveries,Festival,City,Time_taken(min)
0x4607 ,RIDER01 ,4.9,12.9716,77.5946,13.0016,77.5946,19-03-2022,11:30:00,11:45:00,conditions Sunny,High ,motorcycle ,1,No ,Urban ,(min) 24
0xb379 ,RIDER02 ,NaN ,12.9716,77.5946,12.9806,77.5946,25-03-2022,23:50:00,00:05:00,conditions Fog,Jam ,scooter ,NaN ,Yes ,Metropolitian ,(min) 33
0x5d6d ,RIDER01 ,4.4,12.9716,77.5946,12.9716,77.6046,19-03-2022,08:30:00,08:45:00,conditions Hail,Low ,bicycle ,0,No ,Semi-Urban ,(min) 26
"""


@pytest.fixture()
def kaggle_cfg():
    return load_config(ROOT / "datasets" / "example_kaggle_style.json")


@pytest.fixture()
def mapped(kaggle_cfg):
    return standardise(pd.read_csv(io.StringIO(KAGGLE_STYLE)), kaggle_cfg)


def test_dates_numbers_and_spellings_are_mapped(mapped):
    first = mapped.iloc[0]
    assert first["order_ts"] == pd.Timestamp("2022-03-19 11:30:00")  # day first
    assert first["delivery_min"] == 24.0  # from "(min) 24"
    assert first["weather"] == "sunny" and first["traffic"].strip().lower() == "high"
    assert first["is_festival"] == 0.0 and mapped.iloc[1]["is_festival"] == 1.0
    assert pd.isna(mapped.iloc[1]["rider_rating"])  # "NaN " text becomes missing


def test_distance_from_coordinates_and_prep_from_times(mapped):
    assert mapped.iloc[0]["distance_km"] == pytest.approx(3.34, abs=0.05)  # 0.03 degrees of latitude
    assert mapped.iloc[0]["prep_time_min"] == 15.0
    assert mapped.iloc[1]["prep_time_min"] == 15.0  # ready after midnight


def test_text_ids_hash_to_the_same_number_in_every_file(kaggle_cfg, mapped):
    assert mapped.iloc[0]["rider_id"] == mapped.iloc[2]["rider_id"]
    again = standardise(pd.read_csv(io.StringIO(KAGGLE_STYLE)).iloc[[2]], kaggle_cfg)
    assert again.iloc[0]["order_id"] == mapped.iloc[2]["order_id"]
    assert mapped.iloc[0]["source_id"] == "0x4607 "  # kept exactly as written
    assert mapped.iloc[0]["restaurant_id"] == mapped.iloc[1]["restaurant_id"]  # same coordinates


def test_cleaning_keeps_unknown_values_as_missing_and_slugs_zones(kaggle_cfg, mapped):
    clean, rejected = clean_orders(mapped.drop(columns="source_id"), kaggle_cfg["allowed"])
    assert len(rejected) == 0
    assert clean["zone"].tolist() == ["urban", "metropolitian", "semi_urban"]
    assert pd.isna(clean.loc[2, "weather"])  # "conditions Hail" is not an allowed value


def test_unlabelled_rows_are_kept_when_target_is_not_required(kaggle_cfg, mapped):
    unlabelled = mapped.drop(columns="source_id").assign(delivery_min=float("nan"))
    clean, rejected = clean_orders(unlabelled, kaggle_cfg["allowed"], require_target=False)
    assert len(clean) == 3 and len(rejected) == 0
    _, rejected = clean_orders(unlabelled, kaggle_cfg["allowed"], require_target=True)
    assert len(rejected) == 3


def test_test_file_without_the_label_column_is_accepted(kaggle_cfg):
    unlabelled = pd.read_csv(io.StringIO(KAGGLE_STYLE)).drop(columns="Time_taken(min)")
    mapped = standardise(unlabelled, kaggle_cfg)
    assert mapped["delivery_min"].isna().all() and len(mapped) == 3


def test_missing_config_column_gives_a_clear_error(kaggle_cfg):
    with pytest.raises(ValueError, match="not in the file"):
        standardise(pd.DataFrame({"ID": [1]}), kaggle_cfg)


@pytest.mark.parametrize("raw,expected", [("Old Town ", "old_town"), ("Semi-Urban", "semi_urban"), (None, None)])
def test_slug(raw, expected):
    assert slug(raw) == expected

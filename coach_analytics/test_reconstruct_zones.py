import datetime as dt

from coach_analytics.reconstruct_zones import POWER_RATIOS, effective_threshold, integrate_records, zone_index


def test_effective_threshold_never_uses_future_value():
    history = {("bike", "ftp"): [(dt.date(2024, 2, 1), 200), (dt.date(2024, 6, 1), 250)]}
    assert effective_threshold(history, "bike", "ftp", dt.date(2024, 1, 1)) is None
    assert effective_threshold(history, "bike", "ftp", dt.date(2024, 5, 1))[1] == 200


def test_zone_index_uses_coggan_boundaries():
    assert zone_index(100, 200, POWER_RATIOS) == 0
    assert zone_index(130, 200, POWER_RATIOS) == 1
    assert zone_index(400, 200, POWER_RATIOS) == 6


def test_record_integration_ignores_long_timestamp_gaps():
    records = [{"timestamp": 0, "power": 100}, {"timestamp": 1000, "power": 160}, {"timestamp": 2000, "power": 220}, {"timestamp": 100000, "power": 220}]
    zones, coverage = integrate_records(records, "power", 200, POWER_RATIOS, 10)
    assert sum(zones) == 2
    assert coverage == 0.2

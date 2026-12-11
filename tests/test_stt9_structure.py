"""Kiểm thử nhanh Bước 3.1 STT 9: Swing & Cấu trúc H4/M15/M5 và hàm get_h4_bias_at(t).

Cách chạy:
- Bộ kiểm thử nhanh (file này, chạy trong < 1 phút):
    python -m unittest tests/test_stt9_structure.py -v
- Bộ kiểm thử chậm (bất biến tiền tố toàn Development & cắt giữa nến M5 từ M1):
    $env:RUN_SLOW="1"; python -m unittest tests/test_stt9_structure_slow.py -v
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np
import pandas as pd

from src.backtest.data import load_h1
from src.backtest.resample_m1 import TIMEFRAME_CONFIG, resample_m1
from src.backtest.smc.stt9_structure import (
    STT9_K,
    _last_trend_from_structure,
    assert_unfiltered_candles,
    build_stt9_candles,
    detect_stt9_structure,
    get_h4_bias_at,
    get_h4_bias_series,
    load_m1_raw_for_stt9,
)


def _bars_to_synthetic_m1(
    start_utc: str,
    step: pd.Timedelta,
    ohlc_list: list[tuple[float, float, float, float]],
) -> pd.DataFrame:
    """Chuyển danh sách nến OHLC tổng hợp thành chuỗi M1 sạch (2 nến M1 đầu mỗi khung)."""
    t0 = pd.Timestamp(start_utc)
    rows = []
    for idx, (op, hi, lo, cl) in enumerate(ohlc_list):
        t_bar = t0 + idx * step
        rows.append({
            "time_utc": t_bar,
            "open": op, "high": hi, "low": lo, "close": op,
            "tick_volume": 10, "spread": 20,
        })
        rows.append({
            "time_utc": t_bar + pd.Timedelta(minutes=1),
            "open": op, "high": hi, "low": lo, "close": cl,
            "tick_volume": 10, "spread": 20,
        })
    return pd.DataFrame(rows)


class TestSTT9Structure(unittest.TestCase):
    """Bộ kiểm thử nhanh cho Bước 3.1 STT 9."""

    def setUp(self):
        self.hand_ohlc = [
            (100.0, 102.0, 98.0, 101.0),   # 0
            (101.0, 104.0, 99.0, 103.0),   # 1
            (103.0, 106.0, 97.0, 105.0),   # 2
            (105.0, 110.0, 96.0, 104.0),   # 3: Swing High 110.0
            (104.0, 105.0, 95.0, 102.0),   # 4
            (102.0, 108.0, 94.0, 101.0),   # 5: tie 108
            (101.0, 108.0, 93.0, 98.0),    # 6: tie 108
            (98.0, 103.0, 90.0, 95.0),     # 7: Swing Low 90.0
            (95.0, 104.0, 92.0, 102.0),    # 8
            (102.0, 107.0, 94.0, 106.0),   # 9
            (106.0, 109.0, 96.0, 108.0),   # 10
            (108.0, 115.0, 105.0, 112.0),  # 11: BULLISH_INIT_BREAK + Swing High 115.0
            (112.0, 113.0, 106.0, 110.0),  # 12
            (110.0, 111.0, 104.0, 109.0),  # 13
            (109.0, 110.0, 102.0, 107.0),  # 14
            (107.0, 117.0, 103.0, 116.0),  # 15: BULLISH_BOS
            (116.0, 116.0, 95.0, 96.0),    # 16
            (96.0, 97.0, 87.0, 88.0),      # 17: BEARISH_CHOCH
        ]

    def test_01_hand_calculated_h4_and_m5_swings_structure_bias(self):
        """3a. Ca tính tay H4 & M5 và kiểm chứng ranh giới chuyển bias H4 ngày 2024-06-28."""
        for tf, start_str in [("H4", "2024-01-01 00:00:00"), ("M5", "2024-01-02 08:00:00")]:
            dur = TIMEFRAME_CONFIG[tf]["duration"]
            m1_syn = _bars_to_synthetic_m1(start_str, dur, self.hand_ohlc)
            candles = build_stt9_candles(m1_syn, tf)
            self.assertEqual(len(candles), 18)

            swings, struct = detect_stt9_structure(candles, tf, k=3)

            self.assertEqual(len(swings), 3)
            self.assertEqual(list(swings["bar_index"]), [3, 7, 11])
            self.assertEqual(list(swings["swing_type"]), ["HIGH", "LOW", "HIGH"])
            self.assertEqual(list(swings["price"]), [110.0, 90.0, 115.0])
            expected_sw_avail = [
                pd.Timestamp(start_str) + (6 + 1) * dur,
                pd.Timestamp(start_str) + (10 + 1) * dur,
                pd.Timestamp(start_str) + (14 + 1) * dur,
            ]
            self.assertEqual(list(swings["time_available"]), expected_sw_avail)

            self.assertEqual(len(struct), 3)
            self.assertEqual(
                list(struct["event_type"]),
                ["BULLISH_INIT_BREAK", "BULLISH_BOS", "BEARISH_CHOCH"],
            )
            self.assertEqual(list(struct["bar_index"]), [11, 15, 17])
            self.assertEqual(list(struct["prior_trend"]), ["NEUTRAL", "BULLISH", "BULLISH"])
            self.assertEqual(list(struct["new_trend"]), ["BULLISH", "BULLISH", "BEARISH"])
            expected_st_avail = [
                pd.Timestamp(start_str) + 12 * dur,
                pd.Timestamp(start_str) + 16 * dur,
                pd.Timestamp(start_str) + 18 * dur,
            ]
            self.assertEqual(list(struct["time_available"]), expected_st_avail)

        # Kiểm tra get_h4_bias_at quanh ranh giới đóng nến H4 (3 chế độ gọi)
        h4_start = pd.Timestamp("2024-01-01 00:00:00")
        h4_dur = pd.Timedelta(hours=4)
        m1_h4 = _bars_to_synthetic_m1("2024-01-01 00:00:00", h4_dur, self.hand_ohlc)
        h4_df = build_stt9_candles(m1_h4, "H4")
        _, h4_struct = detect_stt9_structure(h4_df, "H4", k=3)

        t_init = h4_start + 12 * h4_dur
        t_choch = h4_start + 18 * h4_dur
        probes = [
            (t_init - pd.Timedelta(minutes=1), "NEUTRAL"),
            (t_init, "BULLISH"),
            (t_init + pd.Timedelta(minutes=1), "BULLISH"),
            (t_choch - pd.Timedelta(minutes=1), "BULLISH"),
            (t_choch, "BEARISH"),
            (t_choch + pd.Timedelta(minutes=1), "BEARISH"),
        ]
        for ts, expected in probes:
            self.assertEqual(get_h4_bias_at(ts, m1_data=m1_h4), expected)
            self.assertEqual(get_h4_bias_at(ts, h4_df=h4_df), expected)
            self.assertEqual(get_h4_bias_at(ts, h4_structure_df=h4_struct), expected)

        # Kiểm chứng ranh giới CHoCH H4 thật tuần 2024-06-25 -> 2024-07-02 (nến 08:00 đóng 12:00 UTC)
        m1_real_wk = load_m1_raw_for_stt9("2024-06-01", "2024-07-02")
        h4_real_wk = build_stt9_candles(m1_real_wk, "H4")
        _, st_real_wk = detect_stt9_structure(h4_real_wk, "H4", k=3)
        self.assertEqual(get_h4_bias_at("2024-06-28 08:00:00", m1_data=m1_real_wk), "BEARISH")
        self.assertEqual(get_h4_bias_at("2024-06-28 11:59:00", m1_data=m1_real_wk), "BEARISH")
        self.assertEqual(get_h4_bias_at("2024-06-28 12:00:00", m1_data=m1_real_wk), "BULLISH")
        self.assertEqual(get_h4_bias_at("2024-06-28 08:00:00", h4_structure_df=st_real_wk), "BEARISH")
        self.assertEqual(get_h4_bias_at("2024-06-28 11:59:00", h4_structure_df=st_real_wk), "BEARISH")
        self.assertEqual(get_h4_bias_at("2024-06-28 12:00:00", h4_structure_df=st_real_wk), "BULLISH")

    def test_02_assert_rejects_missing_or_dropped_sparse_and_unsorted_structure(self):
        """Mục 1, 3, 4: Chặn thiếu is_sparse, chặn drop_sparse=True, và chặn time_available không tăng."""
        m1_syn = _bars_to_synthetic_m1("2024-01-15 08:00:00", pd.Timedelta(minutes=5), self.hand_ohlc)
        m5_ok = build_stt9_candles(m1_syn, "M5")

        # 1. Thiếu cột is_sparse -> raise AssertionError
        with self.assertRaises(AssertionError):
            detect_stt9_structure(m5_ok.drop(columns=["is_sparse"]), "M5")

        # 2. Build với drop_sparse=True (kể cả trên chuỗi không có nến sparse nào) -> attrs['drop_sparse']=True -> raise
        t_clean = pd.date_range("2024-01-15 08:00:00", periods=25, freq="1min")
        m1_clean = pd.DataFrame({
            "time_utc": t_clean,
            "open": 2000.0, "high": 2005.0, "low": 1995.0, "close": 2002.0,
            "tick_volume": 10, "spread": 20,
        })
        m5_drop_clean = resample_m1(m1_clean, "M5", drop_sparse=True)
        self.assertIs(m5_drop_clean.attrs.get("drop_sparse"), True)
        with self.assertRaises(AssertionError):
            assert_unfiltered_candles(m5_drop_clean, "M5")

        # 3. Nếu mất attrs['drop_sparse'], vẫn phát hiện được khi nến thưa ở giữa (08:10) bị xóa
        t_sparse = t_clean[~t_clean.isin(pd.date_range("2024-01-15 08:12:00", periods=3, freq="1min"))]
        m5_sp_dropped = resample_m1(
            m1_clean[m1_clean["time_utc"].isin(t_sparse)], "M5", drop_sparse=True
        )
        m5_sp_dropped.attrs.clear()
        with self.assertRaises(AssertionError):
            assert_unfiltered_candles(m5_sp_dropped, "M5")

        # 4. Assert time_available tăng dần trong _last_trend_from_structure và get_h4_bias_series
        bad_struct = pd.DataFrame({
            "time_available": [pd.Timestamp("2024-01-02 12:00:00"), pd.Timestamp("2024-01-02 08:00:00")],
            "new_trend": ["BULLISH", "BEARISH"],
        })
        with self.assertRaises(AssertionError):
            _last_trend_from_structure(bad_struct, pd.Timestamp("2024-01-02 16:00:00"))
        with self.assertRaises(AssertionError):
            get_h4_bias_series([pd.Timestamp("2024-01-02 16:00:00")], bad_struct)

    def test_03_h4_2000_utc_friday_sunday_present_in_swing_chain(self):
        """3b. Nến H4 20:00 UTC (gồm 1 Thứ Sáu và 1 Chủ Nhật thật) có mặt trong chuỗi tính swing H4."""
        m1_wk = load_m1_raw_for_stt9("2024-06-10", "2024-06-21")
        h4_df = build_stt9_candles(m1_wk, "H4")

        fri_20 = pd.Timestamp("2024-06-14 20:00:00")
        sun_20 = pd.Timestamp("2024-06-16 20:00:00")

        fri_row = h4_df[h4_df["time_utc"] == fri_20]
        sun_row = h4_df[h4_df["time_utc"] == sun_20]
        self.assertEqual(len(fri_row), 1)
        self.assertEqual(len(sun_row), 1)
        self.assertTrue(bool(fri_row.iloc[0]["is_sparse"]))
        self.assertTrue(bool(sun_row.iloc[0]["is_sparse"]))

        m1_h1_2024 = load_m1_raw_for_stt9("2024-01-01", "2024-06-30")
        h4_2024 = build_stt9_candles(m1_h1_2024, "H4")
        swings_2024, _ = detect_stt9_structure(h4_2024, "H4", k=3)
        sw_2000 = swings_2024[swings_2024["time_candle"].dt.hour == 20]
        self.assertGreater(len(sw_2000), 0)
        for _, sw in sw_2000.iterrows():
            b = int(sw["bar_index"])
            self.assertEqual(sw["time_available"], h4_2024.iloc[b + 3]["time_available"])

        fri_idx = int(h4_df.index[h4_df["time_utc"] == fri_20][0])
        sun_idx = int(h4_df.index[h4_df["time_utc"] == sun_20][0])
        self.assertEqual(sun_idx, fri_idx + 1)
        swings_wk, _ = detect_stt9_structure(h4_df, "H4", k=3)
        sw_near_wknd = swings_wk[
            (swings_wk["bar_index"] >= fri_idx - 3) & (swings_wk["bar_index"] <= sun_idx + 3)
        ]
        self.assertGreater(len(sw_near_wknd), 0)

    def test_04_synthetic_leak_test_h4_bias(self):
        """3d. Leak test tổng hợp: sửa giá tương lai (±500 USD cho time_available > t), bias H4 không đổi."""
        m1_orig = load_m1_raw_for_stt9("2024-05-01", "2024-06-30")
        h4_orig = build_stt9_candles(m1_orig, "H4")

        test_times = [
            pd.Timestamp("2024-06-12 10:15:00"),
            pd.Timestamp("2024-06-12 12:00:00"),
            pd.Timestamp("2024-06-12 13:45:00"),
            pd.Timestamp("2024-06-12 15:59:00"),
            pd.Timestamp("2024-06-14 21:30:00"),
        ]

        for idx, t in enumerate(test_times):
            bias_orig_m1 = get_h4_bias_at(t, m1_data=m1_orig)
            bias_orig_h4 = get_h4_bias_at(t, h4_df=h4_orig)
            self.assertEqual(bias_orig_m1, bias_orig_h4)

            m1_mut = m1_orig.copy()
            mask_future_m1 = m1_mut["time_utc"] >= t
            shift = 500.0 if idx % 2 == 0 else -500.0
            for col in ["open", "high", "low", "close"]:
                m1_mut.loc[mask_future_m1, col] = m1_mut.loc[mask_future_m1, col] + shift

            self.assertEqual(get_h4_bias_at(t, m1_data=m1_mut), bias_orig_m1)

            h4_mut = h4_orig.copy()
            mask_future_h4 = h4_mut["time_available"] > t
            for col in ["open", "high", "low", "close"]:
                h4_mut.loc[mask_future_h4, col] = h4_mut.loc[mask_future_h4, col] + shift

            self.assertEqual(get_h4_bias_at(t, h4_df=h4_mut), bias_orig_h4)

    def test_05_state_machine_determinism(self):
        """3e. Tính xác định: chạy 2 lần cùng dữ liệu cho kết quả giống hệt."""
        m1_sample = load_m1_raw_for_stt9("2024-01-01", "2024-03-31")
        for tf in ["H4", "M15", "M5"]:
            c1 = build_stt9_candles(m1_sample, tf)
            c2 = build_stt9_candles(m1_sample, tf)
            pd.testing.assert_frame_equal(c1, c2)

            sw1, st1 = detect_stt9_structure(c1, tf, k=3)
            sw2, st2 = detect_stt9_structure(c2, tf, k=3)
            pd.testing.assert_frame_equal(sw1, sw2)
            pd.testing.assert_frame_equal(st1, st2)

            if tf == "H4":
                grid = pd.date_range("2024-02-01", "2024-03-31", freq="1h")
                b1 = get_h4_bias_series(grid, st1)
                b2 = get_h4_bias_series(grid, st2)
                self.assertTrue(np.array_equal(b1, b2))

    def test_06_h4_development_consistency(self):
        """Kiểm tra nhất quán H4 trên Development (2018-01 -> 2025-06): CHoCH == flips và 0 NEUTRAL."""
        m1_all = load_m1_raw_for_stt9(start_date=None, end_date="2025-06-30")
        h4_all = build_stt9_candles(m1_all, "H4")
        _, st_all = detect_stt9_structure(h4_all, "H4", k=STT9_K)

        dev_start = pd.Timestamp("2018-01-01 00:00:00")
        dev_end = pd.Timestamp("2025-06-30 23:59:59")
        st_dev = st_all[
            (pd.to_datetime(st_all["time_available"]) >= dev_start)
            & (pd.to_datetime(st_all["time_candle"]) <= dev_end)
        ].copy()
        st_dev["year"] = pd.to_datetime(st_dev["time_available"]).dt.year
        st_dev["is_choch"] = st_dev["event_type"].str.contains("CHOCH")
        st_dev["is_flip"] = st_dev["new_trend"] != st_dev["prior_trend"]

        for yr in range(2018, 2026):
            sub = st_dev[st_dev["year"] == yr]
            n_choch = int(sub["is_choch"].sum())
            n_flips = int(sub["is_flip"].sum())
            self.assertEqual(
                n_choch,
                n_flips,
                f"Năm {yr}: số CHoCH H4 ({n_choch}) != số lần đổi bias ({n_flips})",
            )

        h1_dev = load_h1(start_date="2018-01-01", end_date="2025-06-30", allow_robustness=False)
        h1_times = pd.to_datetime(h1_dev["time_utc"])
        biases = get_h4_bias_series(h1_times, st_all)
        neutral_mask = biases == "NEUTRAL"
        if np.any(neutral_mask):
            bad_ts = h1_times[neutral_mask].iloc[:10].tolist()
            self.fail(f"Phát hiện {int(neutral_mask.sum())} hàng NEUTRAL sau warm-up, ví dụ: {bad_ts}")


if __name__ == "__main__":
    unittest.main()

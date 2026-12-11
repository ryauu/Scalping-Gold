"""Bộ kiểm thử chậm (Prefix Invariance toàn Development & cắt giữa nến M5 từ M1) cho Bước 3.1 STT 9.

Mặc định bị skip khi chạy discovery thông thường để bộ test nhanh hoàn tất trong < 3 phút.
Cách chạy bộ chậm:
    PowerShell: $env:RUN_SLOW="1"; python -m unittest tests/test_stt9_structure_slow.py -v
    CMD:        set RUN_SLOW=1 && python -m unittest tests/test_stt9_structure_slow.py -v
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import pandas as pd

from src.backtest.smc.stt9_structure import (
    STT9_K,
    build_stt9_candles,
    detect_stt9_structure,
    get_h4_bias_at,
    load_m1_raw_for_stt9,
)


@unittest.skipUnless(
    os.environ.get("RUN_SLOW") == "1",
    "Bộ test chậm bất biến tiền tố toàn Development. Đặt biến môi trường RUN_SLOW=1 để chạy.",
)
class TestSTT9StructureSlow(unittest.TestCase):
    """Kiểm thử bất biến tiền tố nặng trên Development và cắt giữa nến M5."""

    def test_01_prefix_invariance_development_full(self):
        """Bất biến tiền tố toàn Development (2014-06-13 -> 2025-06-30) tại 2023-12-31 và 2024-06-30."""
        m1_dev = load_m1_raw_for_stt9(start_date=None, end_date="2025-06-30")

        # 1. H4 end-to-end từ M1
        h4_full = build_stt9_candles(m1_dev, "H4")
        sw_h4_full, st_h4_full = detect_stt9_structure(h4_full, "H4", k=STT9_K)
        for cut_str in ["2023-12-31 23:59:59", "2024-06-30 23:59:59"]:
            cut_ts = pd.Timestamp(cut_str)
            m1_sub = m1_dev[m1_dev["time_utc"] <= cut_ts]
            h4_sub = build_stt9_candles(m1_sub, "H4", as_of=cut_ts)
            sw_sub, st_sub = detect_stt9_structure(h4_sub, "H4", k=STT9_K)

            sw_exp = sw_h4_full[sw_h4_full["time_available"] <= cut_ts].reset_index(drop=True)
            st_exp = st_h4_full[st_h4_full["time_available"] <= cut_ts].reset_index(drop=True)
            pd.testing.assert_frame_equal(sw_sub, sw_exp)
            pd.testing.assert_frame_equal(st_sub, st_exp)
            self.assertEqual(
                get_h4_bias_at(cut_ts, m1_data=m1_sub),
                get_h4_bias_at(cut_ts, h4_structure_df=st_h4_full),
            )

        # 2. M15 và M5 trên toàn tập Development
        for tf in ["M15", "M5"]:
            df_full = build_stt9_candles(m1_dev, tf)
            sw_full, st_full = detect_stt9_structure(df_full, tf, k=STT9_K)
            for cut_str in ["2023-12-31 23:59:59", "2024-06-30 23:59:59"]:
                cut_ts = pd.Timestamp(cut_str)
                df_sub = df_full[df_full["time_available"] <= cut_ts].copy().reset_index(drop=True)
                sw_sub, st_sub = detect_stt9_structure(df_sub, tf, k=STT9_K)

                sw_exp = sw_full[sw_full["time_available"] <= cut_ts].reset_index(drop=True)
                st_exp = st_full[st_full["time_available"] <= cut_ts].reset_index(drop=True)
                pd.testing.assert_frame_equal(sw_sub, sw_exp)
                pd.testing.assert_frame_equal(st_sub, st_exp)

    def test_02_prefix_invariance_mid_m5_odd_minutes(self):
        """Bất biến tiền tố cắt GIỮA nến M5 tại phút lẻ (:07 và :12), dựng lại từ M1 cắt trên 2 ngày."""
        cases = [
            # (start_load, end_load, ngày phiên Âu, các mốc cắt phút lẻ :07 và :12)
            ("2024-03-15", "2024-03-22", ["2024-03-20 09:07:00", "2024-03-20 09:12:00"]),
            # Ngày sát giờ nghỉ 17:00 NY (mùa đông EST 17:00 NY = 22:00 UTC)
            ("2024-01-12", "2024-01-19", ["2024-01-17 21:07:00", "2024-01-17 21:12:00"]),
        ]

        for w_start, w_end, cut_strs in cases:
            m1_win = load_m1_raw_for_stt9(w_start, w_end)
            h4_full = build_stt9_candles(m1_win, "H4")
            _, st_h4_full = detect_stt9_structure(h4_full, "H4", k=STT9_K)

            m5_full = build_stt9_candles(m1_win, "M5")
            sw_m5_full, st_m5_full = detect_stt9_structure(m5_full, "M5", k=STT9_K)

            m15_full = build_stt9_candles(m1_win, "M15")
            sw_m15_full, st_m15_full = detect_stt9_structure(m15_full, "M15", k=STT9_K)

            for cut_str in cut_strs:
                t_cut = pd.Timestamp(cut_str)
                # Cắt M1 chặt tại < t_cut rồi dựng lại hoàn toàn từ M1 (không slice bảng nến full)
                m1_cut = m1_win[m1_win["time_utc"] < t_cut]
                self.assertGreater(len(m1_cut), 0)

                # Kiểm tra nến M5 dở dang (floor 5min) và M15 dở dang (floor 15min) không lọt vào chuỗi
                m5_cut = build_stt9_candles(m1_cut, "M5", as_of=t_cut)
                m15_cut = build_stt9_candles(m1_cut, "M15", as_of=t_cut)
                unfinished_m5_open = t_cut.floor("5min")
                unfinished_m15_open = t_cut.floor("15min")
                self.assertNotIn(unfinished_m5_open, m5_cut["time_utc"].values)
                self.assertNotIn(unfinished_m15_open, m15_cut["time_utc"].values)
                self.assertTrue((m5_cut["time_available"] <= t_cut).all())
                self.assertTrue((m15_cut["time_available"] <= t_cut).all())

                sw_m5_cut, st_m5_cut = detect_stt9_structure(m5_cut, "M5", k=STT9_K)
                sw_m15_cut, st_m15_cut = detect_stt9_structure(m15_cut, "M15", k=STT9_K)

                self.assertTrue((sw_m5_cut["time_available"] <= t_cut).all())
                self.assertTrue((st_m5_cut["time_available"] <= t_cut).all())
                self.assertTrue((sw_m15_cut["time_available"] <= t_cut).all())
                self.assertTrue((st_m15_cut["time_available"] <= t_cut).all())

                pd.testing.assert_frame_equal(
                    sw_m5_cut, sw_m5_full[sw_m5_full["time_available"] <= t_cut].reset_index(drop=True)
                )
                pd.testing.assert_frame_equal(
                    st_m5_cut, st_m5_full[st_m5_full["time_available"] <= t_cut].reset_index(drop=True)
                )
                pd.testing.assert_frame_equal(
                    sw_m15_cut, sw_m15_full[sw_m15_full["time_available"] <= t_cut].reset_index(drop=True)
                )
                pd.testing.assert_frame_equal(
                    st_m15_cut, st_m15_full[st_m15_full["time_available"] <= t_cut].reset_index(drop=True)
                )
                self.assertEqual(
                    get_h4_bias_at(t_cut, m1_data=m1_cut),
                    get_h4_bias_at(t_cut, h4_structure_df=st_h4_full),
                )


if __name__ == "__main__":
    unittest.main()

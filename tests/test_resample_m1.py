"""Bộ kiểm thử cho mô-đun resample_m1.py — Dựng nến đa khung thời gian từ M1 UTC.

Bao gồm:
1. Giá O/H/L/C/V/Spread tính đúng với tính tay (Unit test).
2. Lưới thời gian cố định UTC chuẩn xác cho H4, H1, M15, M5.
3. Chống look-ahead tuyệt đối: nến chưa đóng không xuất hiện.
4. Nhận diện nến vắt giờ nghỉ bảo trì 17:00–18:00 New York (spans_break) cho cả mùa hè (EDT) và mùa đông (EST).
5. Nhận diện nến vắt hoặc tiếp giáp ranh giới cuối tuần (spans_weekend).
6. Ca nến thưa 2014–2015 (sparse candles): đánh dấu is_sparse và tùy chọn drop_sparse.
7. Đối chiếu H1 dựng lại từ M1 khớp 100% với H1 hiện có trong DuckDB view h1_utc.
8. Tương thích đầu vào M1Data dataclass từ load_m1.
"""

import unittest
from pathlib import Path
import duckdb
import numpy as np
import pandas as pd

from src.backtest.data import load_m1, load_h1, M1Data
from src.backtest.resample_m1 import (
    resample_m1,
    filter_available_candles,
    is_ny_break_span,
    is_weekend_span,
    normalize_timeframe,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestResampleM1(unittest.TestCase):
    """Kiểm thử toàn diện mô-đun resample_m1."""

    def setUp(self):
        # Tạo dữ liệu giả lập 15 phút M1 (08:00 -> 08:14 UTC)
        times = pd.date_range("2024-01-15 08:00:00", periods=15, freq="1min")
        self.m1_hand = pd.DataFrame(
            {
                "time_utc": times,
                "open": [100.0, 101.0, 102.0, 101.5, 103.0,
                         102.5, 104.0, 103.5, 105.0, 104.5,
                         106.0, 105.5, 107.0, 106.5, 108.0],
                "high": [101.5, 102.5, 103.5, 103.0, 104.5,
                         104.0, 105.5, 105.0, 106.5, 106.0,
                         107.5, 107.0, 108.5, 108.0, 109.5],
                "low": [99.5, 100.5, 101.5, 101.0, 102.5,
                        102.0, 103.5, 103.0, 104.5, 104.0,
                        105.5, 105.0, 106.5, 106.0, 107.5],
                "close": [101.0, 102.0, 101.5, 103.0, 102.5,
                          104.0, 103.5, 105.0, 104.5, 106.0,
                          105.5, 107.0, 106.5, 108.0, 109.0],
                "tick_volume": [10, 20, 30, 40, 50,
                                15, 25, 35, 45, 55,
                                12, 22, 32, 42, 52],
                "spread": [20, 22, 21, 23, 20,
                           25, 24, 26, 25, 24,
                           21, 22, 23, 22, 21],
            }
        )

    def test_01_hand_calculated_ohlcv(self):
        """1. Giá O/H/L/C/V/Spread đúng với tính tay trên nến M15 và M5."""
        # --- Khung M15 (gồm trọn vẹn 15 nến M1) ---
        m15_df = resample_m1(self.m1_hand, "M15")
        self.assertEqual(len(m15_df), 1)
        row15 = m15_df.iloc[0]

        # Kiểm tra tính tay M15:
        self.assertEqual(row15["time_utc"], pd.Timestamp("2024-01-15 08:00:00"))
        self.assertEqual(row15["time_available"], pd.Timestamp("2024-01-15 08:15:00"))
        self.assertAlmostEqual(row15["open"], 100.0)  # Open nến M1 đầu tiên
        self.assertAlmostEqual(row15["high"], 109.5)  # Max high (ở phút 14)
        self.assertAlmostEqual(row15["low"], 99.5)    # Min low (ở phút 0)
        self.assertAlmostEqual(row15["close"], 109.0) # Close nến M1 cuối cùng
        self.assertEqual(row15["tick_volume"], sum([10, 20, 30, 40, 50, 15, 25, 35, 45, 55, 12, 22, 32, 42, 52]))
        self.assertEqual(row15["n_m1"], 15)
        self.assertEqual(row15["nominal_m1"], 15)
        self.assertAlmostEqual(row15["fill_ratio"], 1.0)
        self.assertFalse(row15["is_sparse"])

        # --- Khung M5 (gồm 3 nến M5) ---
        m5_df = resample_m1(self.m1_hand, "M5")
        self.assertEqual(len(m5_df), 3)

        # Nến 1: [08:00, 08:05)
        r0 = m5_df.iloc[0]
        self.assertEqual(r0["time_utc"], pd.Timestamp("2024-01-15 08:00:00"))
        self.assertEqual(r0["time_available"], pd.Timestamp("2024-01-15 08:05:00"))
        self.assertAlmostEqual(r0["open"], 100.0)
        self.assertAlmostEqual(r0["high"], max([101.5, 102.5, 103.5, 103.0, 104.5]))
        self.assertAlmostEqual(r0["low"], min([99.5, 100.5, 101.5, 101.0, 102.5]))
        self.assertAlmostEqual(r0["close"], 102.5)
        self.assertEqual(r0["n_m1"], 5)
        self.assertEqual(r0["nominal_m1"], 5)

        # Nến 3: [08:10, 08:15)
        r2 = m5_df.iloc[2]
        self.assertEqual(r2["time_utc"], pd.Timestamp("2024-01-15 08:10:00"))
        self.assertEqual(r2["time_available"], pd.Timestamp("2024-01-15 08:15:00"))
        self.assertAlmostEqual(r2["open"], 106.0)
        self.assertAlmostEqual(r2["close"], 109.0)
        self.assertEqual(r2["n_m1"], 5)

    def test_02_fixed_utc_grid_alignment(self):
        """2. Lưới nến cố định chuẩn UTC cho cả H4, H1, M15, M5."""
        # Tạo chuỗi M1 trải dài từ 03:30 đến 09:30 UTC
        times = pd.date_range("2024-01-15 03:30:00", "2024-01-15 09:30:00", freq="1min")
        df_long = pd.DataFrame({
            "time_utc": times,
            "open": 2000.0, "high": 2005.0, "low": 1995.0, "close": 2002.0,
            "tick_volume": 10, "spread": 20
        })

        # H4: Lưới [00:00, 04:00), [04:00, 08:00), [08:00, 12:00)
        h4_df = resample_m1(df_long, "H4")
        h4_hours = [t.hour for t in h4_df["time_utc"]]
        self.assertEqual(h4_hours, [0, 4, 8])
        # Nến 00:00 chỉ có dữ liệu từ 03:30 -> 03:59 (30 nến M1 < 240)
        self.assertEqual(h4_df.iloc[0]["n_m1"], 30)
        self.assertTrue(h4_df.iloc[0]["is_sparse"])
        # Nến 04:00 có đủ 240 nến M1 (04:00 -> 07:59)
        self.assertEqual(h4_df.iloc[1]["n_m1"], 240)
        self.assertFalse(h4_df.iloc[1]["is_sparse"])

        # M15: Phút bắt đầu phải là 0, 15, 30, 45
        m15_df = resample_m1(df_long, "M15")
        for t in m15_df["time_utc"]:
            self.assertIn(t.minute, [0, 15, 30, 45])

        # M5: Phút bắt đầu phải chia hết cho 5
        m5_df = resample_m1(df_long, "M5")
        for t in m5_df["time_utc"]:
            self.assertEqual(t.minute % 5, 0)

    def test_03_no_lookahead_time_available(self):
        """3. Chống look-ahead tuyệt đối: nến chưa đóng không được phép xuất hiện."""
        # Giả lập tại thời điểm t = 08:35:00
        as_of = pd.Timestamp("2024-01-15 08:35:00")
        times = pd.date_range("2024-01-15 08:00:00", "2024-01-15 09:30:00", freq="1min")
        df_stream = pd.DataFrame({
            "time_utc": times,
            "open": 2000.0, "high": 2005.0, "low": 1995.0, "close": 2002.0,
            "tick_volume": 10, "spread": 20
        })

        # --- Khung H1 với as_of = 08:35:00 ---
        # Nến H1 08:00 đóng lúc 09:00 (> 08:35). Do đó KHÔNG nến H1 nào được xuất hiện!
        h1_as_of = resample_m1(df_stream, "H1", as_of=as_of)
        self.assertEqual(len(h1_as_of), 0, "Nến H1 chưa đóng (đóng 09:00) không được xuất hiện lúc 08:35!")

        # --- Khung M15 với as_of = 08:35:00 ---
        # Nến [08:00, 08:15) và [08:15, 08:30) đã đóng. Nến [08:30, 08:45) chưa đóng!
        m15_as_of = resample_m1(df_stream, "M15", as_of=as_of)
        self.assertEqual(len(m15_as_of), 2)
        self.assertEqual(m15_as_of.iloc[0]["time_utc"], pd.Timestamp("2024-01-15 08:00:00"))
        self.assertEqual(m15_as_of.iloc[1]["time_utc"], pd.Timestamp("2024-01-15 08:15:00"))
        # time_available của nến cuối cùng phải <= as_of
        self.assertLessEqual(m15_as_of["time_available"].max(), as_of)

        # --- Khung M5 với as_of = 08:35:00 ---
        # Nến [08:30, 08:35) đóng đúng lúc 08:35 (được nhận). Nến [08:35, 08:40) chưa đóng!
        m5_as_of = resample_m1(df_stream, "M5", as_of=as_of)
        self.assertEqual(len(m5_as_of), 7) # 08:00, 08:05, 08:10, 08:15, 08:20, 08:25, 08:30
        self.assertEqual(m5_as_of.iloc[-1]["time_utc"], pd.Timestamp("2024-01-15 08:30:00"))
        self.assertEqual(m5_as_of.iloc[-1]["time_available"], as_of)

        # Test hàm lọc phụ trợ filter_available_candles
        m5_full = resample_m1(df_stream, "M5")
        m5_filtered = filter_available_candles(m5_full, as_of)
        pd.testing.assert_frame_equal(m5_as_of, m5_filtered)

    def test_04_ny_daily_break_spans(self):
        """4. Nhận diện nến giao thoa giờ nghỉ 17:00–18:00 New York (spans_break)."""
        # A. Mùa hè (EDT: UTC-4): 17:00 NY tương ứng 21:00 UTC
        # Ngày Thứ Tư 12/06/2024:
        # H1 21:00 UTC đóng lúc 22:00 UTC -> đúng giờ nghỉ 17:00 NY -> spans_break = True
        self.assertTrue(is_ny_break_span(pd.Timestamp("2024-06-12 21:00:00"), pd.Timestamp("2024-06-12 22:00:00")))
        # H1 20:00 UTC đóng lúc 21:00 UTC -> trước giờ nghỉ -> spans_break = False
        self.assertFalse(is_ny_break_span(pd.Timestamp("2024-06-12 20:00:00"), pd.Timestamp("2024-06-12 21:00:00")))
        # H4 20:00 UTC đóng lúc 24:00 UTC -> bao trọn 21:00 UTC -> spans_break = True
        self.assertTrue(is_ny_break_span(pd.Timestamp("2024-06-12 20:00:00"), pd.Timestamp("2024-06-13 00:00:00")))
        # M15 21:15 UTC đóng 21:30 UTC -> spans_break = True
        self.assertTrue(is_ny_break_span(pd.Timestamp("2024-06-12 21:15:00"), pd.Timestamp("2024-06-12 21:30:00")))

        # B. Mùa đông (EST: UTC-5): 17:00 NY tương ứng 22:00 UTC
        # Ngày Thứ Tư 17/01/2024:
        # H1 22:00 UTC đóng lúc 23:00 UTC -> đúng giờ nghỉ 17:00 NY -> spans_break = True
        self.assertTrue(is_ny_break_span(pd.Timestamp("2024-01-17 22:00:00"), pd.Timestamp("2024-01-17 23:00:00")))
        # H1 21:00 UTC đóng lúc 22:00 UTC -> trước giờ nghỉ -> spans_break = False
        self.assertFalse(is_ny_break_span(pd.Timestamp("2024-01-17 21:00:00"), pd.Timestamp("2024-01-17 22:00:00")))
        # H4 20:00 UTC đóng lúc 24:00 UTC -> bao trọn 22:00 UTC -> spans_break = True
        self.assertTrue(is_ny_break_span(pd.Timestamp("2024-01-17 20:00:00"), pd.Timestamp("2024-01-18 00:00:00")))

    def test_05_weekend_spans(self):
        """5. Nhận diện nến vắt hoặc tiếp giáp ranh giới cuối tuần (spans_weekend)."""
        # Thứ Sáu mùa hè 14/06/2024:
        # H4 20:00 UTC mở lúc 16:00 EDT, đóng lúc 20:00 EDT (sau mốc 17:00 đóng cửa tuần) -> spans_weekend = True
        self.assertTrue(is_weekend_span(pd.Timestamp("2024-06-14 20:00:00"), pd.Timestamp("2024-06-15 00:00:00")))
        # Chủ Nhật mở phiên 16/06/2024 22:00 UTC -> spans_weekend = True
        self.assertTrue(is_weekend_span(pd.Timestamp("2024-06-16 22:00:00"), pd.Timestamp("2024-06-16 23:00:00")))
        # Thứ Tư giữa tuần 12/06/2024 12:00 UTC -> spans_weekend = False
        self.assertFalse(is_weekend_span(pd.Timestamp("2024-06-12 12:00:00"), pd.Timestamp("2024-06-12 16:00:00")))

    def test_06_sparse_candles_2014_2015_case(self):
        """6. Xử lý chính xác ca nến thưa 2014–2015 (giờ nghỉ 17:15 NY của broker cũ)."""
        db_path = REPO_ROOT / "data" / "meta.duckdb"
        if not db_path.exists():
            self.skipTest("Không tìm thấy data/meta.duckdb, bỏ qua kiểm thử với dữ liệu thật 2014-2015.")

        with duckdb.connect(str(db_path), read_only=True) as con:
            # Lấy ngày 2014-06-13 (ngày đầu tiên của dữ liệu sạch)
            # Nến đầu tiên mở lúc 00:22 UTC -> nến H1 00:00 chỉ có 38 nến M1
            m1_df = con.execute("""
                SELECT time_utc, open, high, low, close, tick_volume, spread
                FROM m1_utc
                WHERE time_utc >= '2014-06-13 00:00:00' AND time_utc < '2014-06-13 04:00:00'
                ORDER BY time_utc
            """).df()

        if m1_df.empty:
            self.skipTest("Không có dữ liệu 2014-06-13 trong DuckDB.")

        # Resample sang H1
        h1_res = resample_m1(m1_df, "H1")
        # Nến đầu tiên 00:00 UTC có n_m1 = 38 (38/60 = 63.3% < 80%)
        row0 = h1_res.iloc[0]
        self.assertEqual(row0["time_utc"], pd.Timestamp("2014-06-13 00:00:00"))
        self.assertEqual(row0["n_m1"], 38)
        self.assertTrue(row0["is_sparse"], "Nến H1 đầu tiên 2014 chỉ có 38 nến M1, bắt buộc phải là is_sparse!")

        # Khi drop_sparse=True, nến 00:00 này bị loại bỏ
        h1_clean = resample_m1(m1_df, "H1", drop_sparse=True)
        self.assertNotIn(pd.Timestamp("2014-06-13 00:00:00"), h1_clean["time_utc"].values)

    def test_07_h1_reconstruction_matches_official_h1_exact(self):
        """7. Đối chiếu H1 dựng lại từ M1 khớp 100% với H1 chính thức (DuckDB h1_utc)."""
        db_path = REPO_ROOT / "data" / "meta.duckdb"
        if not db_path.exists():
            self.skipTest("Không tìm thấy data/meta.duckdb.")

        # Lấy dữ liệu 1 tháng trọn vẹn của lớp Development (tháng 01/2024)
        start_date = "2024-01-01"
        end_date = "2024-01-31 23:59:59"

        with duckdb.connect(str(db_path), read_only=True) as con:
            m1_df = con.execute("""
                SELECT time_utc, open, high, low, close, tick_volume, spread
                FROM m1_utc
                WHERE time_utc >= ? AND time_utc <= ?
                ORDER BY time_utc
            """, [pd.to_datetime(start_date), pd.to_datetime(end_date)]).df()

            h1_official = con.execute("""
                SELECT time_utc, open, high, low, close, tick_volume, spread, n_m1
                FROM h1_utc
                WHERE time_utc >= ? AND time_utc <= ?
                ORDER BY time_utc
            """, [pd.to_datetime(start_date), pd.to_datetime(end_date)]).df()

        if m1_df.empty or h1_official.empty:
            self.skipTest("Không có dữ liệu tháng 01/2024 để đối chiếu.")

        # Dựng lại H1 bằng module resample_m1
        h1_reconstructed = resample_m1(m1_df, "H1")

        # So khớp số lượng nến
        self.assertEqual(
            len(h1_reconstructed), len(h1_official),
            f"Số lượng nến H1 dựng lại ({len(h1_reconstructed)}) lệch với H1 chính thức ({len(h1_official)})!"
        )

        # So khớp từng cột cốt lõi
        h1_official["time_utc"] = pd.to_datetime(h1_official["time_utc"])
        for col in ["open", "high", "low", "close", "tick_volume", "spread", "n_m1"]:
            diff = (h1_reconstructed[col] - h1_official[col]).abs().max()
            self.assertAlmostEqual(
                diff, 0.0, places=5,
                msg=f"Cột {col} của H1 dựng lại không khớp với h1_utc chính thức (lệch tối đa {diff})!"
            )

    def test_08_m1data_dataclass_input(self):
        """8. Module resample_m1 chấp nhận trực tiếp đầu vào M1Data từ load_m1."""
        times = pd.date_range("2024-01-15 08:00:00", periods=10, freq="1min").to_numpy()
        m1_obj = M1Data(
            time=times,
            open=np.full(10, 2000.0),
            high=np.full(10, 2005.0),
            low=np.full(10, 1995.0),
            close=np.full(10, 2002.0),
            spread=np.full(10, 25, dtype=np.int32),
        )
        res_m5 = resample_m1(m1_obj, "M5")
        self.assertEqual(len(res_m5), 2)
        self.assertEqual(res_m5.iloc[0]["nominal_m1"], 5)
        self.assertEqual(res_m5.iloc[0]["n_m1"], 5)


if __name__ == "__main__":
    unittest.main()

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

        # Ca tính tay M5 qua ranh giới cuối tuần mùa hè (2024-06-14 Thứ Sáu -> 2024-06-16/17 Chủ Nhật/Thứ Hai):
        # Thứ Sáu: 20:50 UTC (16:50 EDT -> đóng 16:55 EDT) và 20:55 UTC (16:55 EDT -> đóng 17:00 EDT)
        # Chủ Nhật: 22:00 UTC (18:00 EDT) đến 03:55 UTC Thứ Hai (23:55 EDT) = 6 giờ = 72 nến M5
        # Thứ Hai: 04:00 UTC (00:00 EDT -> đóng 00:05 EDT)
        fri_m1 = pd.date_range("2024-06-14 20:50:00", "2024-06-14 20:59:00", freq="1min")
        sun_mon_m1 = pd.date_range("2024-06-16 22:00:00", "2024-06-17 04:04:00", freq="1min")
        all_m1 = fri_m1.append(sun_mon_m1)
        df_wk = pd.DataFrame({
            "time_utc": all_m1,
            "open": 2300.0, "high": 2305.0, "low": 2295.0, "close": 2302.0,
            "tick_volume": 10, "spread": 20,
        })
        m5_wk = resample_m1(df_wk, "M5")
        self.assertEqual(len(m5_wk), 2 + 72 + 1)
        # 2 nến Thứ Sáu (20:50, 20:55 UTC): đóng đúng hoặc trước 17:00 NY -> False
        self.assertEqual(list(m5_wk.iloc[:2]["time_utc"]), [
            pd.Timestamp("2024-06-14 20:50:00"),
            pd.Timestamp("2024-06-14 20:55:00"),
        ])
        self.assertTrue((~m5_wk.iloc[:2]["spans_weekend"]).all())
        # 72 nến phiên Chủ Nhật NY (2024-06-16 22:00 UTC .. 2024-06-17 03:55 UTC): toàn bộ True
        self.assertEqual(m5_wk.iloc[2]["time_utc"], pd.Timestamp("2024-06-16 22:00:00"))
        self.assertEqual(m5_wk.iloc[73]["time_utc"], pd.Timestamp("2024-06-17 03:55:00"))
        self.assertTrue(m5_wk.iloc[2:74]["spans_weekend"].all())
        # Nến Thứ Hai NY đầu tiên (2024-06-17 04:00 UTC = 00:00 EDT): False
        self.assertEqual(m5_wk.iloc[74]["time_utc"], pd.Timestamp("2024-06-17 04:00:00"))
        self.assertFalse(m5_wk.iloc[74]["spans_weekend"])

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

    def test_09_spans_gap_fvg_level_definition(self):
        """9. Kiểm tra cờ spans_gap theo định nghĩa mức FVG của SMC_SPEC (3 nến liên tiếp [i-2, i-1, i])."""
        # Tạo 4 nến M5: 08:00, 08:05, rồi nhảy gap qua 08:10 đến 08:15 và 08:20, 08:25
        t_block1 = pd.date_range("2024-01-15 08:00:00", "2024-01-15 08:09:00", freq="1min")
        t_block2 = pd.date_range("2024-01-15 08:15:00", "2024-01-15 08:29:00", freq="1min")
        times = t_block1.append(t_block2)
        df_gap = pd.DataFrame({
            "time_utc": times,
            "open": 2000.0, "high": 2005.0, "low": 1995.0, "close": 2002.0,
            "tick_volume": 10, "spread": 20,
        })
        m5 = resample_m1(df_gap, "M5")
        # Các nến M5 sinh ra:
        # i=0: 08:00 -> spans_gap = False (mặc định 2 nến đầu)
        # i=1: 08:05 -> spans_gap = False (mặc định 2 nến đầu)
        # i=2: 08:15 -> dt1 = 08:05 - 08:00 = 5m, dt2 = 08:15 - 08:05 = 10m (> 5m) -> True
        # i=3: 08:20 -> dt1 = 08:15 - 08:05 = 10m (> 5m), dt2 = 08:20 - 08:15 = 5m -> True
        # i=4: 08:25 -> dt1 = 08:20 - 08:15 = 5m, dt2 = 08:25 - 08:20 = 5m -> False
        self.assertEqual(len(m5), 5)
        self.assertEqual(list(m5["spans_gap"]), [False, False, True, True, False])
        # Tách biệt với spans_break / spans_weekend (lúc 08:xx UTC không phải giờ nghỉ NY hay cuối tuần)
        self.assertTrue((~m5["spans_break"]).all())
        self.assertTrue((~m5["spans_weekend"]).all())

    def test_10_h1_reconstruction_full_development_exact(self):
        """10. Đối chiếu H1 dựng lại từ M1 khớp 100% với h1_utc trên TOÀN BỘ lớp Development (2018-01 -> 2025-06)."""
        db_path = REPO_ROOT / "data" / "meta.duckdb"
        if not db_path.exists():
            self.skipTest("Không tìm thấy data/meta.duckdb.")

        start_date = "2018-01-01 00:00:00"
        end_date = "2025-06-30 23:59:59"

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

        h1_reconstructed = resample_m1(m1_df, "H1")
        self.assertEqual(len(h1_reconstructed), len(h1_official))

        h1_official["time_utc"] = pd.to_datetime(h1_official["time_utc"])
        self.assertTrue((h1_reconstructed["time_utc"].values == h1_official["time_utc"].values).all())

        for col in ["open", "high", "low", "close", "tick_volume", "spread", "n_m1"]:
            diff = (h1_reconstructed[col] - h1_official[col]).abs().max()
            self.assertAlmostEqual(
                diff, 0.0, places=5,
                msg=f"Toàn bộ Development: Cột {col} lệch {diff} so với h1_utc!"
            )

    def test_11_dst_transition_weeks_grid_alignment(self):
        """11. Kiểm tra căn chỉnh lưới H4, M15, M5 với H1 quanh các tuần chuyển DST (Tháng 3 & Tháng 10-11)."""
        db_path = REPO_ROOT / "data" / "meta.duckdb"
        if not db_path.exists():
            self.skipTest("Không tìm thấy data/meta.duckdb.")

        # Kiểm tra 3 giai đoạn chuyển DST trong năm 2024:
        # 1. US Spring Forward (10/03/2024) -> EU Spring Forward (31/03/2024)
        # 2. EU Fall Back (27/10/2024) -> US Fall Back (03/11/2024)
        windows = [
            ("2024-03-08 00:00:00", "2024-04-03 23:59:59"),
            ("2024-10-25 00:00:00", "2024-11-06 23:59:59"),
        ]

        with duckdb.connect(str(db_path), read_only=True) as con:
            for w_start, w_end in windows:
                m1_df = con.execute("""
                    SELECT time_utc, open, high, low, close, tick_volume, spread
                    FROM m1_utc
                    WHERE time_utc >= ? AND time_utc <= ?
                    ORDER BY time_utc
                """, [pd.to_datetime(w_start), pd.to_datetime(w_end)]).df()

                h1_df = resample_m1(m1_df, "H1")
                h4_df = resample_m1(m1_df, "H4")
                m15_df = resample_m1(m1_df, "M15")
                m5_df = resample_m1(m1_df, "M5")

                # A. Mọi nến H4 có giờ mở thuộc {0, 4, 8, 12, 16, 20}
                self.assertTrue(set(h4_df["time_utc"].dt.hour).issubset({0, 4, 8, 12, 16, 20}))

                # B. Tổng n_m1 của M5, M15, H1, H4 phải bằng đúng len(m1_df)
                self.assertEqual(m5_df["n_m1"].sum(), len(m1_df))
                self.assertEqual(m15_df["n_m1"].sum(), len(m1_df))
                self.assertEqual(h1_df["n_m1"].sum(), len(m1_df))
                self.assertEqual(h4_df["n_m1"].sum(), len(m1_df))

                # C. Tổng hợp từ M5 lên M15, M15 lên H1, H1 lên H4 khớp 100% OHLC và n_m1
                for parent_df, child_df, rule in [
                    (m15_df, m5_df, "15min"),
                    (h1_df, m15_df, "1h"),
                    (h4_df, h1_df, "4h"),
                ]:
                    re_agg = (
                        child_df.set_index("time_utc")
                        .resample(rule, label="left", closed="left", origin="start_day")
                        .agg({
                            "open": "first",
                            "high": "max",
                            "low": "min",
                            "close": "last",
                            "n_m1": "sum",
                        })
                    )
                    re_agg = re_agg[re_agg["n_m1"] > 0].reset_index()
                    self.assertEqual(len(re_agg), len(parent_df))
                    self.assertTrue((re_agg["time_utc"].values == parent_df["time_utc"].values).all())
                    for col in ["open", "high", "low", "close", "n_m1"]:
                        max_d = (re_agg[col] - parent_df[col]).abs().max()
                        self.assertAlmostEqual(max_d, 0.0, places=5)

        # Kiểm tra cụ thể giờ nghỉ bảo trì NY dịch chuyển đúng theo US DST:
        # Trước 10/03/2024 (EST, UTC-5): giờ nghỉ là 22:00-23:00 UTC (không có nến H1 22:00)
        # Sau 10/03/2024 (EDT, UTC-4): giờ nghỉ là 21:00-22:00 UTC (không có nến H1 21:00)
        with duckdb.connect(str(db_path), read_only=True) as con:
            m1_est = con.execute(
                "SELECT * FROM m1_utc WHERE time_utc >= '2024-03-06' AND time_utc < '2024-03-07' ORDER BY time_utc"
            ).df()
            m1_edt = con.execute(
                "SELECT * FROM m1_utc WHERE time_utc >= '2024-03-13' AND time_utc < '2024-03-14' ORDER BY time_utc"
            ).df()

        h1_est = resample_m1(m1_est, "H1")
        h1_edt = resample_m1(m1_edt, "H1")
        self.assertNotIn(22, h1_est["time_utc"].dt.hour.values)
        self.assertIn(21, h1_est["time_utc"].dt.hour.values)
        self.assertNotIn(21, h1_edt["time_utc"].dt.hour.values)
        self.assertIn(22, h1_edt["time_utc"].dt.hour.values)

    def test_12_drop_sparse_no_fake_spans_gap_and_tz_aware(self):
        """12. Chứng minh drop_sparse=True không tạo spans_gap giả và tz-aware UTC xử lý chuẩn datetime64[ns]."""
        # Tạo 5 nến M5 liên tiếp: 08:00, 08:05, 08:10 (chỉ 2 nến M1 -> is_sparse=True), 08:15, 08:20
        t0 = pd.date_range("2024-01-15 08:00:00", "2024-01-15 08:09:00", freq="1min")
        t1 = pd.date_range("2024-01-15 08:10:00", periods=2, freq="1min")  # nến 08:10 thưa (2/5 = 0.4 < 0.8)
        t2 = pd.date_range("2024-01-15 08:15:00", "2024-01-15 08:24:00", freq="1min")
        times = t0.append(t1).append(t2)

        df_in = pd.DataFrame({
            "time_utc": times,
            "open": 2000.0, "high": 2005.0, "low": 1995.0, "close": 2002.0,
            "tick_volume": 10, "spread": 20,
        })

        m5_keep = resample_m1(df_in, "M5", drop_sparse=False)
        self.assertEqual(len(m5_keep), 5)
        self.assertEqual(list(m5_keep["is_sparse"]), [False, False, True, False, False])
        self.assertTrue((~m5_keep["spans_gap"]).all())

        # Khi drop_sparse=True, nến 08:10 bị loại nhưng spans_gap phải được tính TRƯỚC khi drop
        m5_drop = resample_m1(df_in, "M5", drop_sparse=True)
        self.assertEqual(len(m5_drop), 4)
        self.assertEqual(list(m5_drop["time_utc"]), [
            pd.Timestamp("2024-01-15 08:00:00"),
            pd.Timestamp("2024-01-15 08:05:00"),
            pd.Timestamp("2024-01-15 08:15:00"),
            pd.Timestamp("2024-01-15 08:20:00"),
        ])
        self.assertTrue((~m5_drop["spans_gap"]).all(), "drop_sparse=True không được tạo spans_gap giả ở 08:15/08:20!")

        # Kiểm tra đầu vào time_utc tz-aware UTC không lỗi dtype object và cho cùng kết quả spans_gap
        df_tz = df_in.copy()
        df_tz["time_utc"] = pd.to_datetime(df_tz["time_utc"]).dt.tz_localize("UTC")
        m5_tz = resample_m1(df_tz, "M5", drop_sparse=True)
        self.assertEqual(list(m5_tz["spans_gap"]), list(m5_drop["spans_gap"]))
        self.assertEqual(list(m5_tz["is_sparse"]), list(m5_drop["is_sparse"]))

        # Kiểm tra attrs['drop_sparse'] được gán chính xác ở cả nhánh có dữ liệu lẫn DataFrame rỗng
        self.assertIs(m5_keep.attrs.get("drop_sparse"), False)
        self.assertIs(m5_drop.attrs.get("drop_sparse"), True)
        empty_in = df_in.iloc[0:0].copy()
        self.assertIs(resample_m1(empty_in, "M5", drop_sparse=False).attrs.get("drop_sparse"), False)
        self.assertIs(resample_m1(empty_in, "M5", drop_sparse=True).attrs.get("drop_sparse"), True)


if __name__ == "__main__":
    unittest.main()

"""Mô-đun resample_m1.py — Dựng nến đa khung thời gian (H4, H1, M15, M5) từ M1 UTC.

Nguyên tắc:
1. Nguồn sự thật duy nhất: Nến M1 UTC sạch (data/clean/GOLD_M1_utc).
2. Lưới cố định UTC (Fixed UTC Grid):
   - H4: [00:00, 04:00), [04:00, 08:00), [08:00, 12:00), [12:00, 16:00), [16:00, 20:00), [20:00, 24:00).
   - H1: [00:00, 01:00), [01:00, 02:00), ...
   - M15: [:00, :15), [:15, :30), [:30, :45), [:45, :60).
   - M5: [:00, :05), [:05, :10), ..., [:55, :60).
3. Chống look-ahead tuyệt đối:
   - time_utc: Thời điểm MỞ nến.
   - time_available: Thời điểm ĐÓNG nến = time_utc + bar_duration.
   - Tại thời điểm t, chỉ nến có time_available <= t mới được phép nhìn thấy.
4. Đánh dấu chất lượng:
   - n_m1: Số nến M1 thực tế.
   - nominal_m1: Số nến M1 danh định (5 cho M5, 15 cho M15, 60 cho H1, 240 cho H4).
   - is_sparse: True nếu n_m1 / nominal_m1 < min_fill_ratio (mặc định 0.80).
   - spans_break: True nếu nến giao thoa giờ nghỉ hàng ngày 17:00–18:00 New York (cờ mức nến).
   - spans_weekend: True nếu nến mở vào Thứ Sáu NY và đóng sau 17:00 NY, hoặc mở vào Thứ Bảy/Chủ Nhật theo giờ New York (gồm toàn bộ phiên mở cửa Chủ Nhật 18:00–24:00 NY).
   - spans_gap: True nếu bộ 3 nến liên tiếp [i-2, i-1, i] có khoảng cách thời gian > bar_duration
                (định nghĩa mức FVG theo SMC_SPEC §4.1: dt1 > duration hoặc dt2 > duration; 2 hàng đầu là False).
"""

from __future__ import annotations

from typing import Any
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd

from src.backtest.data import M1Data

# Bảng cấu hình khung thời gian
TIMEFRAME_CONFIG: dict[str, dict[str, Any]] = {
    "M5": {
        "rule": "5min",
        "duration": pd.Timedelta(minutes=5),
        "nominal_m1": 5,
    },
    "M15": {
        "rule": "15min",
        "duration": pd.Timedelta(minutes=15),
        "nominal_m1": 15,
    },
    "H1": {
        "rule": "1h",
        "duration": pd.Timedelta(hours=1),
        "nominal_m1": 60,
    },
    "H4": {
        "rule": "4h",
        "duration": pd.Timedelta(hours=4),
        "nominal_m1": 240,
    },
}

# Ánh xạ alias linh hoạt
TIMEFRAME_ALIASES: dict[str, str] = {
    "5m": "M5",
    "5min": "M5",
    "m5": "M5",
    "15m": "M15",
    "15min": "M15",
    "m15": "M15",
    "1h": "H1",
    "h1": "H1",
    "60m": "H1",
    "60min": "H1",
    "4h": "H4",
    "h4": "H4",
    "240m": "H4",
}

NY_TZ = ZoneInfo("America/New_York")


def normalize_timeframe(tf: str) -> str:
    """Chuẩn hóa chuỗi khung thời gian về dạng chuẩn 'M5', 'M15', 'H1', 'H4'."""
    key = tf.strip().upper()
    if key in TIMEFRAME_CONFIG:
        return key
    lower_key = tf.strip().lower()
    if lower_key in TIMEFRAME_ALIASES:
        return TIMEFRAME_ALIASES[lower_key]
    raise ValueError(
        f"Khung thời gian không hợp lệ: '{tf}'. "
        f"Hỗ trợ: {list(TIMEFRAME_CONFIG.keys())} hoặc {list(TIMEFRAME_ALIASES.keys())}."
    )


def is_ny_break_span(t_open: pd.Timestamp, t_close: pd.Timestamp) -> bool:
    """Kiểm tra khoảng thời gian [t_open, t_close) có giao thoa với giờ nghỉ 17:00–18:00 New York.

    Giờ nghỉ danh định là từ 17:00:00 đến 18:00:00 New York vào các ngày trong tuần (Thứ Hai -> Thứ Sáu).
    """
    ts1_utc = t_open if t_open.tzinfo is not None else t_open.tz_localize("UTC")
    ts2_utc = t_close if t_close.tzinfo is not None else t_close.tz_localize("UTC")

    t1_ny = ts1_utc.tz_convert(NY_TZ)
    t2_ny = ts2_utc.tz_convert(NY_TZ)

    # Nếu cùng ngày NY
    if t1_ny.date() == t2_ny.date():
        if t1_ny.dayofweek in range(5):  # Thứ Hai đến Thứ Sáu
            b_start = t1_ny.replace(hour=17, minute=0, second=0, microsecond=0)
            b_end = t1_ny.replace(hour=18, minute=0, second=0, microsecond=0)
            return bool(max(t1_ny, b_start) < min(t2_ny, b_end))
        return False

    # Nếu khác ngày NY (ví dụ vắt qua nửa đêm NY)
    # Kiểm tra xem có bất kỳ mốc 17:00-18:00 NY nào nằm trong khoảng [t1_ny, t2_ny)
    for day_offset in range(2):
        day_ny = t1_ny + pd.Timedelta(days=day_offset)
        if day_ny.dayofweek in range(5):
            b_start = day_ny.replace(hour=17, minute=0, second=0, microsecond=0)
            b_end = day_ny.replace(hour=18, minute=0, second=0, microsecond=0)
            if max(t1_ny, b_start) < min(t2_ny, b_end):
                return True
    return False


def is_weekend_span(t_open: pd.Timestamp, t_close: pd.Timestamp) -> bool:
    """Kiểm tra khoảng thời gian [t_open, t_close) có tiếp giáp hoặc vắt qua cuối tuần.

    Thị trường vàng đóng cửa Thứ Sáu lúc 17:00 NY và mở lại Chủ Nhật lúc 18:00 NY.
    - Bất kỳ nến nào mở vào Thứ Sáu nhưng đóng cửa sau 17:00 NY hoặc sang Thứ Bảy/Chủ Nhật.
    - Bất kỳ nến nào mở vào Thứ Bảy.
    - Bất kỳ nến nào mở vào Chủ Nhật.
    """
    ts1_utc = t_open if t_open.tzinfo is not None else t_open.tz_localize("UTC")
    ts2_utc = t_close if t_close.tzinfo is not None else t_close.tz_localize("UTC")

    t1_ny = ts1_utc.tz_convert(NY_TZ)
    t2_ny = ts2_utc.tz_convert(NY_TZ)

    if t1_ny.dayofweek == 4:  # Thứ Sáu
        # Đóng cửa sau 17:00 NY hoặc sang ngày khác
        if t2_ny.dayofweek != 4:
            return True
        if t2_ny.hour > 17 or (t2_ny.hour == 17 and (t2_ny.minute > 0 or t2_ny.second > 0)):
            return True
    elif t1_ny.dayofweek in (5, 6):  # Thứ Bảy hoặc Chủ Nhật
        return True

    return False


def resample_m1(
    m1_data: pd.DataFrame | M1Data,
    timeframe: str,
    min_fill_ratio: float = 0.80,
    as_of: pd.Timestamp | str | None = None,
    drop_sparse: bool = False,
) -> pd.DataFrame:
    """Dựng nến cấp cao (H4, H1, M15, M5) từ nến M1 UTC theo lưới cố định.

    Tham số:
        m1_data: Nguồn nến M1, có thể là pd.DataFrame hoặc M1Data dataclass.
        timeframe: 'M5', 'M15', 'H1', 'H4' (hoặc alias '5m', '15m', '1h', '4h').
        min_fill_ratio: Ngưỡng tỷ lệ lấp đầy tối thiểu để không bị coi là nến thưa (mặc định 0.80).
        as_of: Mốc thời gian mô phỏng (tùy chọn). Nếu truyền vào, chỉ trả về các nến đã đóng
               hoàn tất trước hoặc tại thời điểm này (time_available <= as_of), chống look-ahead.
        drop_sparse: Nếu True, tự động loại bỏ các nến bị đánh dấu is_sparse (mặc định False).

    Trả về:
        DataFrame chứa các nến tổng hợp với các cột:
        - time_utc: Giờ mở nến (UTC naive).
        - time_available: Giờ đóng nến (time_utc + duration, UTC naive).
        - open, high, low, close: Giá OHLC.
        - tick_volume: Tổng volume nến M1.
        - spread: Trung vị spread của nến M1 (nếu có cột spread).
        - n_m1: Số nến M1 thực tế.
        - nominal_m1: Số nến M1 danh định.
        - fill_ratio: Tỷ lệ lấp đầy (n_m1 / nominal_m1).
        - is_sparse: Cờ nến thưa.
        - spans_break: Cờ nến giao thoa giờ nghỉ 17:00-18:00 New York (mức nến).
        - spans_weekend: True nếu nến mở vào Thứ Sáu NY và đóng sau 17:00 NY, hoặc mở vào Thứ Bảy/Chủ Nhật theo giờ New York (gồm toàn bộ phiên mở cửa Chủ Nhật 18:00–24:00 NY).
        - spans_gap: Cờ bộ 3 nến [i-2, i-1, i] vắt qua khoảng trống thời gian > duration (mức FVG theo SMC_SPEC).
    """
    tf = normalize_timeframe(timeframe)
    cfg = TIMEFRAME_CONFIG[tf]
    rule: str = cfg["rule"]
    duration: pd.Timedelta = cfg["duration"]
    nominal_m1: int = cfg["nominal_m1"]

    # 1. Chuẩn hóa DataFrame đầu vào
    if isinstance(m1_data, M1Data):
        df_m1 = m1_data.to_dataframe()
    elif isinstance(m1_data, pd.DataFrame):
        df_m1 = m1_data.copy()
    else:
        raise TypeError(f"m1_data phải là DataFrame hoặc M1Data, nhận được: {type(m1_data)}")

    if df_m1.empty:
        # Trả về DataFrame rỗng chuẩn schema
        empty_cols = [
            "time_utc", "time_available", "open", "high", "low", "close",
            "tick_volume", "spread", "n_m1", "nominal_m1", "fill_ratio",
            "is_sparse", "spans_break", "spans_weekend", "spans_gap"
        ]
        empty_df = pd.DataFrame(columns=empty_cols)
        empty_df.attrs["drop_sparse"] = bool(drop_sparse)
        return empty_df

    # Đảm bảo time_utc là datetime index
    if "time_utc" in df_m1.columns:
        df_m1["time_utc"] = pd.to_datetime(df_m1["time_utc"])
        df_indexed = df_m1.set_index("time_utc").sort_index()
    elif isinstance(df_m1.index, pd.DatetimeIndex):
        df_indexed = df_m1.sort_index()
    else:
        raise ValueError("m1_data bắt buộc phải có cột 'time_utc' hoặc DatetimeIndex.")

    # 2. Xây dựng dictionary tổng hợp các trường
    agg_dict: dict[str, Any] = {
        "open": "first",
        "high": "max",
        "low": "min",
        "close": "last",
    }
    has_vol = "tick_volume" in df_indexed.columns or "volume" in df_indexed.columns
    vol_col = "tick_volume" if "tick_volume" in df_indexed.columns else ("volume" if "volume" in df_indexed.columns else None)
    if vol_col is not None:
        agg_dict[vol_col] = "sum"

    has_spread = "spread" in df_indexed.columns
    if has_spread:
        agg_dict["spread"] = "median"

    # 3. Resample theo lưới cố định UTC
    # label='left' và closed='left': nhãn thời gian là thời điểm mở nến
    resampled = df_indexed.resample(rule, label="left", closed="left", origin="start_day").agg(agg_dict)
    counts = df_indexed["close"].resample(rule, label="left", closed="left", origin="start_day").count()

    # 4. Chỉ giữ lại các nến có dữ liệu thực tế (n_m1 > 0)
    valid_mask = counts > 0
    resampled = resampled[valid_mask].copy()
    resampled["n_m1"] = counts[valid_mask].astype(int)

    if vol_col is not None and vol_col != "tick_volume":
        resampled.rename(columns={vol_col: "tick_volume"}, inplace=True)
    elif vol_col is None:
        resampled["tick_volume"] = resampled["n_m1"]

    if not has_spread:
        resampled["spread"] = np.nan

    # 5. Thiết lập các trường thời gian và cờ chất lượng
    open_times = resampled.index
    available_times = open_times + duration

    resampled["time_available"] = available_times
    resampled["nominal_m1"] = nominal_m1
    resampled["fill_ratio"] = resampled["n_m1"] / float(nominal_m1)
    resampled["is_sparse"] = resampled["fill_ratio"] < min_fill_ratio

    # Vector hóa / List comprehension đánh dấu cờ spans_break và spans_weekend
    spans_break_arr = np.fromiter(
        (is_ny_break_span(t1, t2) for t1, t2 in zip(open_times, available_times)),
        dtype=bool,
        count=len(resampled),
    )
    spans_weekend_arr = np.fromiter(
        (is_weekend_span(t1, t2) for t1, t2 in zip(open_times, available_times)),
        dtype=bool,
        count=len(resampled),
    )
    resampled["spans_break"] = spans_break_arr
    resampled["spans_weekend"] = spans_weekend_arr

    resampled.reset_index(inplace=True)
    resampled.rename(columns={"index": "time_utc"}, inplace=True)

    # 6. Tính cờ spans_gap TRƯỚC khi lọc as_of và drop_sparse theo định nghĩa mức FVG của SMC_SPEC §4.1:
    # Xét bộ 3 nến liên tiếp [i-2, i-1, i]:
    # dt1 = time_utc[i-1] - time_utc[i-2], dt2 = time_utc[i] - time_utc[i-1]
    # spans_gap = True nếu dt1 > duration hoặc dt2 > duration (2 hàng đầu i=0, 1 mặc định False)
    n_rows = len(resampled)
    spans_gap_arr = np.zeros(n_rows, dtype=bool)
    if n_rows >= 3:
        t_series = resampled["time_utc"]
        if t_series.dt.tz is not None:
            t_series = t_series.dt.tz_convert("UTC").dt.tz_localize(None)
        t_vals = t_series.to_numpy(dtype="datetime64[ns]")
        dur_ns = np.timedelta64(duration.value, "ns")
        dt1 = t_vals[1:-1] - t_vals[:-2]
        dt2 = t_vals[2:] - t_vals[1:-1]
        spans_gap_arr[2:] = (dt1 > dur_ns) | (dt2 > dur_ns)
    resampled["spans_gap"] = spans_gap_arr

    # 7. Lọc look-ahead nếu as_of được cung cấp
    if as_of is not None:
        as_of_ts = pd.to_datetime(as_of)
        if resampled["time_available"].dt.tz is not None:
            if as_of_ts.tzinfo is None:
                as_of_ts = as_of_ts.tz_localize("UTC")
            else:
                as_of_ts = as_of_ts.tz_convert("UTC")
        resampled = resampled[resampled["time_available"] <= as_of_ts]

    # 8. Lọc nến thưa nếu drop_sparse=True
    if drop_sparse:
        resampled = resampled[~resampled["is_sparse"]]

    resampled.reset_index(drop=True, inplace=True)

    # Sắp xếp các cột theo thứ tự chuẩn
    desired_cols = [
        "time_utc", "time_available", "open", "high", "low", "close",
        "tick_volume", "spread", "n_m1", "nominal_m1", "fill_ratio",
        "is_sparse", "spans_break", "spans_weekend", "spans_gap"
    ]
    result = resampled[desired_cols]
    result.attrs["drop_sparse"] = bool(drop_sparse)
    return result


def filter_available_candles(candles_df: pd.DataFrame, as_of: pd.Timestamp | str) -> pd.DataFrame:
    """Lọc danh sách nến đã đóng hoàn tất tại mốc thời gian as_of (time_available <= as_of).

    Bảo đảm 100% không look-ahead trong mọi thuật toán quét tín hiệu hay backtest.
    """
    if "time_available" not in candles_df.columns:
        raise ValueError("DataFrame nến bắt buộc phải có cột 'time_available'.")
    as_of_ts = pd.to_datetime(as_of)
    return candles_df[candles_df["time_available"] <= as_of_ts].reset_index(drop=True)

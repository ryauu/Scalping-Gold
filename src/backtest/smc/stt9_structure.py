"""Mô-đun stt9_structure.py — Swing, Cấu trúc (BOS/CHoCH) cho H4/M15/M5 và Bias H4 (STT 9 Bước 3.1).

Tuân thủ SPEC_STT9_v0.1.md (tags stt9-v0.1-frozen, stt9-v0.1.1, stt9-v0.1.2):
- Tái sử dụng trực tiếp `detect_swings` và `detect_structure` của STT 8 với `k = 3`.
- Mọi chuỗi nến H4/M15/M5 phải được dựng từ `resample_m1(..., drop_sparse=False)` (giữ nguyên nến thưa
  và nến 20:00 UTC Thứ Sáu / Chủ Nhật).
- Chống look-ahead tuyệt đối: chỉ đọc nến và sự kiện có `time_available <= t`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

import duckdb
import numpy as np
import pandas as pd

from ..data import DEFAULT_DB_PATH, M1Data, get_development_end_date, normalize_end_date
from ..resample_m1 import TIMEFRAME_CONFIG, normalize_timeframe, resample_m1
from .structure import detect_structure
from .swings import detect_swings

STT9_K: int = 3
VALID_TRENDS = ("NEUTRAL", "BULLISH", "BEARISH")


def _to_utc_naive(ts: pd.Timestamp | str) -> pd.Timestamp:
    """Chuẩn hóa mốc thời gian bất kỳ sang pd.Timestamp UTC naive."""
    t = pd.to_datetime(ts)
    if t.tzinfo is not None:
        t = t.tz_convert("UTC").tz_localize(None)
    return t


def _series_to_utc_naive(series: pd.Series) -> pd.Series:
    """Chuẩn hóa Series thời gian sang UTC naive."""
    s = pd.to_datetime(series)
    if s.dt.tz is not None:
        s = s.dt.tz_convert("UTC").dt.tz_localize(None)
    return s


def assert_unfiltered_candles(candles_df: pd.DataFrame, timeframe: str) -> None:
    """Kiểm tra DataFrame nến hợp lệ và không bị lọc mất nến sparse (`drop_sparse=False`)."""
    tf = normalize_timeframe(timeframe)
    req_cols = {"time_utc", "time_available", "open", "high", "low", "close", "is_sparse"}
    missing = req_cols - set(candles_df.columns)
    assert not missing, f"DataFrame nến {tf} thiếu các cột bắt buộc: {sorted(missing)}"

    assert candles_df.attrs.get("drop_sparse") is not True, (
        f"DataFrame nến {tf} có attrs['drop_sparse']=True; STT 9 bắt buộc drop_sparse=False."
    )

    if candles_df.empty:
        return

    t_utc = _series_to_utc_naive(candles_df["time_utc"])
    duration = TIMEFRAME_CONFIG[tf]["duration"]

    if "spans_gap" in candles_df.columns and len(candles_df) >= 3:
        t_vals = t_utc.to_numpy(dtype="datetime64[ns]")
        dur_ns = np.timedelta64(duration.value, "ns")
        dt1 = t_vals[1:-1] - t_vals[:-2]
        dt2 = t_vals[2:] - t_vals[1:-1]
        expected_gap = np.zeros(len(candles_df), dtype=bool)
        expected_gap[2:] = (dt1 > dur_ns) | (dt2 > dur_ns)
        actual_gap = candles_df["spans_gap"].to_numpy(dtype=bool)
        inconsistent = expected_gap & (~actual_gap)
        assert not inconsistent.any(), (
            f"Phát hiện {int(inconsistent.sum())} nến {tf} có khoảng trống dt > {duration} nhưng "
            "spans_gap=False (dấu hiệu đã bị lọc drop_sparse sau khi resample)."
        )

    if tf == "H4" and (t_utc.iloc[-1] - t_utc.iloc[0]) >= pd.Timedelta(days=7):
        assert int(candles_df["is_sparse"].sum()) > 0, (
            "Chuỗi H4 kéo dài >= 7 ngày nhưng không có nến is_sparse nào; "
            "dấu hiệu đã lọc drop_sparse=True."
        )


def build_stt9_candles(
    m1_data: pd.DataFrame | M1Data,
    timeframe: str,
    as_of: pd.Timestamp | str | None = None,
) -> pd.DataFrame:
    """Dựng nến H4/M15/M5 từ M1 với drop_sparse=False và xác thực không lọc sparse."""
    tf = normalize_timeframe(timeframe)
    df = resample_m1(m1_data, tf, as_of=as_of, drop_sparse=False)
    assert_unfiltered_candles(df, tf)
    return df


def detect_stt9_structure(
    candles_df: pd.DataFrame,
    timeframe: str,
    k: int = STT9_K,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Phát hiện Swing (k=3) và Cấu trúc (BOS/CHoCH/INIT_BREAK) cho khung H4, M15, hoặc M5."""
    tf = normalize_timeframe(timeframe)
    assert_unfiltered_candles(candles_df, tf)
    duration = TIMEFRAME_CONFIG[tf]["duration"]
    swings_df = detect_swings(candles_df, k=k, bar_duration=duration)
    structure_df = detect_structure(candles_df, swings_df=swings_df, k=k, bar_duration=duration)
    return swings_df, structure_df


def get_h4_bias_at(
    t: pd.Timestamp | str,
    m1_data: pd.DataFrame | M1Data | None = None,
    *,
    h4_df: pd.DataFrame | None = None,
    h4_structure_df: pd.DataFrame | None = None,
    k: int = STT9_K,
) -> str:
    """Trả về H4 bias ('NEUTRAL', 'BULLISH', hoặc 'BEARISH') tại mốc thời gian t.

    Quy tắc (SPEC_STT9_v0.1.md Mục 3):
    - Chỉ đọc các nến H4 đã đóng hoàn tất tại t (time_available <= t).
    - Trả về `new_trend` sau nến H4 đã đóng gần nhất có sự kiện cấu trúc; nếu chưa có phá vỡ
      cấu trúc nào (trước INIT_BREAK đầu tiên) trả về 'NEUTRAL'.

    Sau warm-up từ 2014, Development không có giai đoạn NEUTRAL; bias chỉ lọc hướng, không lọc thời điểm.
    """
    t_ts = _to_utc_naive(t)

    if m1_data is not None:
        m1_df = m1_data.to_dataframe() if isinstance(m1_data, M1Data) else m1_data.copy()
        if m1_df.empty:
            return "NEUTRAL"
        m1_times = _series_to_utc_naive(m1_df["time_utc"])
        m1_df = m1_df.assign(time_utc=m1_times)
        m1_cut = m1_df[m1_df["time_utc"] < t_ts]
        if m1_cut.empty:
            return "NEUTRAL"
        h4_closed = build_stt9_candles(m1_cut, "H4", as_of=t_ts)
        if h4_closed.empty:
            return "NEUTRAL"
        assert (_series_to_utc_naive(h4_closed["time_available"]) <= t_ts).all()
        _, struct_df = detect_stt9_structure(h4_closed, "H4", k=k)
        return _last_trend_from_structure(struct_df, t_ts)

    if h4_df is not None:
        assert_unfiltered_candles(h4_df, "H4")
        if h4_df.empty:
            return "NEUTRAL"
        avail_h4 = _series_to_utc_naive(h4_df["time_available"])
        h4_closed = h4_df[avail_h4 <= t_ts].copy()
        if h4_closed.empty:
            return "NEUTRAL"
        _, struct_df = detect_stt9_structure(h4_closed, "H4", k=k)
        return _last_trend_from_structure(struct_df, t_ts)

    if h4_structure_df is not None:
        return _last_trend_from_structure(h4_structure_df, t_ts)

    raise ValueError("Cần truyền một trong các tham số: m1_data, h4_df, hoặc h4_structure_df.")


def _last_trend_from_structure(structure_df: pd.DataFrame, t_ts: pd.Timestamp) -> str:
    """Tra cứu new_trend của sự kiện cấu trúc gần nhất có time_available <= t_ts."""
    if structure_df.empty:
        return "NEUTRAL"
    avail_ns = _series_to_utc_naive(structure_df["time_available"]).to_numpy(dtype="datetime64[ns]")
    if len(avail_ns) > 1:
        assert bool((avail_ns[1:] >= avail_ns[:-1]).all()), (
            "Cột time_available phải tăng dần (không giảm) trước khi gọi searchsorted."
        )
    t_ns = np.datetime64(t_ts.to_datetime64(), "ns")
    idx = int(np.searchsorted(avail_ns, t_ns, side="right")) - 1
    if idx < 0:
        return "NEUTRAL"
    return str(structure_df["new_trend"].iloc[idx])


def get_h4_bias_series(
    timestamps: Sequence[pd.Timestamp | str] | pd.Series | pd.DatetimeIndex,
    h4_structure_df: pd.DataFrame,
) -> np.ndarray:
    """Tra cứu vector hóa H4 bias tại danh sách mốc thời gian `timestamps`."""
    ts_series = _series_to_utc_naive(pd.Series(timestamps))
    n = len(ts_series)
    if n == 0:
        return np.array([], dtype=object)
    if h4_structure_df.empty:
        return np.full(n, "NEUTRAL", dtype=object)

    avail_ns = _series_to_utc_naive(h4_structure_df["time_available"]).to_numpy(dtype="datetime64[ns]")
    if len(avail_ns) > 1:
        assert bool((avail_ns[1:] >= avail_ns[:-1]).all()), (
            "Cột time_available phải tăng dần (không giảm) trước khi gọi searchsorted."
        )
    trends = h4_structure_df["new_trend"].to_numpy(dtype=object)
    q_ns = ts_series.to_numpy(dtype="datetime64[ns]")

    idxs = np.searchsorted(avail_ns, q_ns, side="right") - 1
    out = np.full(n, "NEUTRAL", dtype=object)
    valid = idxs >= 0
    out[valid] = trends[idxs[valid]]
    return out


def load_m1_raw_for_stt9(
    start_date: str | pd.Timestamp | None = None,
    end_date: str | pd.Timestamp | None = None,
    db_path: Path | str | None = None,
    allow_holdout: bool = False,
) -> pd.DataFrame:
    """Nạp M1 UTC thô từ DuckDB cho STT 9 (hỗ trợ nạp warm-up từ đầu kho khi start_date=None).

    Mặc định khóa ranh giới kết thúc tại Development End (2025-06-30 23:59:59.999999)
    trừ khi allow_holdout=True.
    """
    resolved_db = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
    if not resolved_db.exists():
        alt = Path("data/meta.duckdb")
        if alt.exists():
            resolved_db = alt
        else:
            raise FileNotFoundError(f"Không tìm thấy file DuckDB tại: {resolved_db}")

    dev_end_ts = get_development_end_date()
    if end_date is None:
        end_ts = None if allow_holdout else dev_end_ts
    else:
        end_ts = normalize_end_date(end_date)
        if end_ts > dev_end_ts and not allow_holdout:
            raise ValueError(
                f"end_date ({end_date}) vượt quá lớp Development ({dev_end_ts.date()}). "
                "Yêu cầu allow_holdout=True để đọc Holdout."
            )

    clauses: list[str] = []
    params: list[object] = []
    if start_date is not None:
        start_ts = _to_utc_naive(start_date)
        if end_ts is not None and start_ts > end_ts:
            raise ValueError(f"start_date ({start_ts}) > end_date ({end_ts})")
        clauses.append("time_utc >= ?")
        params.append(start_ts.to_pydatetime())
    if end_ts is not None:
        clauses.append("time_utc <= ?")
        params.append(end_ts.to_pydatetime())

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    query = f"""
        SELECT time_utc, open, high, low, close, tick_volume, spread
        FROM m1_utc
        {where_sql}
        ORDER BY time_utc
    """
    with duckdb.connect(str(resolved_db), read_only=True) as con:
        return con.execute(query, params).df()

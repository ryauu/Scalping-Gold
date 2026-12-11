"""Script đối chiếu BOS/CHoCH M5 Bước 3.1 (Mục 1c & 1d):
- Xuất logs/stt9_m5_events_20240102.csv cho M5 ngày 2024-01-02 06:00–14:00 UTC.
- Thống kê trên M5 Development (2018-01-01 -> 2025-06-30, warm-up từ 2014-06-13):
  1. Số cặp BOS cùng hướng liên tiếp xảy ra cách nhau <= 3 nến M5.
  2. Số BOS có ref_swing cũ hơn swing cùng loại gần nhất đã xác nhận tính đến open_time nến phá.
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np
import pandas as pd

from src.backtest.smc.stt9_structure import (
    STT9_K,
    build_stt9_candles,
    detect_stt9_structure,
    load_m1_raw_for_stt9,
)

DEV_START = pd.Timestamp("2018-01-01 00:00:00")
DEV_END = pd.Timestamp("2025-06-30 23:59:59")


def main() -> None:
    print("Loading M1 (2014-06-13 -> 2025-06-30)...", flush=True)
    m1_all = load_m1_raw_for_stt9(start_date=None, end_date="2025-06-30")
    m5_all = build_stt9_candles(m1_all, "M5")
    sw_all, st_all = detect_stt9_structure(m5_all, "M5", k=STT9_K)

    # 1c. Xuất logs/stt9_m5_events_20240102.csv cho 2024-01-02 06:00-14:00 UTC
    sw_time_by_id = dict(zip(sw_all["swing_id"], sw_all["time_candle"]))
    st_times = pd.to_datetime(st_all["time_candle"])
    mask_0102 = (st_times >= pd.Timestamp("2024-01-02 06:00:00")) & (
        st_times <= pd.Timestamp("2024-01-02 14:00:00")
    )
    sub_0102 = st_all[mask_0102].copy()
    rows_csv = []
    for _, r in sub_0102.iterrows():
        et = str(r["event_type"])
        direction = "BULLISH" if et.startswith("BULLISH") else "BEARISH"
        short_et = et.replace("BULLISH_", "").replace("BEARISH_", "")
        rows_csv.append({
            "event_time_utc": r["time_candle"],
            "time_available": r["time_available"],
            "event_type": short_et,
            "direction": direction,
            "ref_swing_time_utc": sw_time_by_id[int(r["broken_swing_id"])],
            "ref_swing_price": r["price_broken"],
            "close_of_break_candle": r["close_price"],
            "prev_trend": r["prior_trend"],
            "new_trend": r["new_trend"],
        })
    csv_df = pd.DataFrame(rows_csv)
    csv_path = _REPO_ROOT / "logs" / "stt9_m5_events_20240102.csv"
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    csv_df.to_csv(csv_path, index=False)
    print(f"\n=== CSV WRITTEN: {csv_path} ({len(csv_df)} rows) ===")
    print(csv_df.to_csv(index=False).strip())

    # 1d. Thống kê trên M5 Development
    st_avail = pd.to_datetime(st_all["time_available"])
    st_dev = st_all[(st_avail >= DEV_START) & (st_times <= DEV_END)].copy().reset_index(drop=True)

    # Đếm cặp BOS cùng hướng cách nhau <= 3 nến M5
    # (a) Cặp liên tiếp trong danh sách sự kiện: cùng loại BULLISH_BOS/BEARISH_BOS và bar_index[i] - bar_index[i-1] <= 3
    ev_types = st_dev["event_type"].to_numpy()
    ev_bars = st_dev["bar_index"].to_numpy(dtype=np.int64)
    consec_pairs_le3 = 0
    for i in range(1, len(st_dev)):
        if ev_types[i] in ("BULLISH_BOS", "BEARISH_BOS") and ev_types[i] == ev_types[i - 1]:
            if (ev_bars[i] - ev_bars[i - 1]) <= 3:
                consec_pairs_le3 += 1

    # (b) Đếm cặp BOS cùng hướng bất kỳ cách nhau <= 3 nến (gồm cả trường hợp xen CHoCH? Thực tế nếu khác hướng chen giữa thì đổi trend)
    total_bos = int(np.isin(ev_types, ["BULLISH_BOS", "BEARISH_BOS"]).sum())

    # Đếm BOS có ref_swing cũ hơn swing cùng loại gần nhất đã xác nhận tính đến open_time nến phá
    # Lưu ý: với BULLISH_BOS kiểm tra trên HIGH swings (time_available <= open_time[t]);
    #        với BEARISH_BOS kiểm tra trên LOW swings (time_available <= open_time[t]).
    sw_high = sw_all[sw_all["swing_type"] == "HIGH"].sort_values(
        ["time_available", "bar_index"], kind="stable"
    ).reset_index(drop=True)
    sw_low = sw_all[sw_all["swing_type"] == "LOW"].sort_values(
        ["time_available", "bar_index"], kind="stable"
    ).reset_index(drop=True)

    sh_avail_ns = pd.to_datetime(sw_high["time_available"]).to_numpy(dtype="datetime64[ns]")
    sh_bar_idx = sw_high["bar_index"].to_numpy(dtype=np.int64)
    sl_avail_ns = pd.to_datetime(sw_low["time_available"]).to_numpy(dtype="datetime64[ns]")
    sl_bar_idx = sw_low["bar_index"].to_numpy(dtype=np.int64)

    older_ref_bos = 0
    older_ref_bull_bos = 0
    older_ref_bear_bos = 0
    for _, r in st_dev.iterrows():
        et = str(r["event_type"])
        if et not in ("BULLISH_BOS", "BEARISH_BOS"):
            continue
        t_open_ns = np.datetime64(pd.to_datetime(r["time_candle"]).to_datetime64(), "ns")
        ref_sw_bar = int(r["broken_swing_bar_index"])
        if et == "BULLISH_BOS":
            pos = int(np.searchsorted(sh_avail_ns, t_open_ns, side="right")) - 1
            assert pos >= 0
            latest_bar = int(sh_bar_idx[pos])
            if ref_sw_bar < latest_bar:
                older_ref_bos += 1
                older_ref_bull_bos += 1
        else:
            pos = int(np.searchsorted(sl_avail_ns, t_open_ns, side="right")) - 1
            assert pos >= 0
            latest_bar = int(sl_bar_idx[pos])
            if ref_sw_bar < latest_bar:
                older_ref_bos += 1
                older_ref_bear_bos += 1

    print("\n=== M5 DEVELOPMENT BOS AUDIT (1d) ===")
    print(f"Total M5 Development events: {len(st_dev)} | Total BOS: {total_bos}")
    print(f"Same-direction BOS pairs within <= 3 M5 bars: {consec_pairs_le3} ({consec_pairs_le3 / total_bos * 100:.2f}% of BOS)")
    print(
        f"BOS with ref_swing older than latest confirmed same-type swing: "
        f"{older_ref_bos} / {total_bos} ({older_ref_bos / total_bos * 100:.2f}%) "
        f"[BULLISH={older_ref_bull_bos}, BEARISH={older_ref_bear_bos}]"
    )


if __name__ == "__main__":
    main()

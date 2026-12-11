"""Script thống kê mô tả và vẽ 3 biểu đồ kiểm tra trực quan Bước 3.1 STT 9.

Lưu ý:
- Chỉ tính thống kê mô tả (swings, structure events, H4 bias % giờ mở cửa) trên Development
  (warm-up từ đầu kho 2014-06-13 đến hết 2025-06-30).
- Tuyệt đối không tính toán hay in bất kỳ chỉ số P&L nào.
- Không chỉnh sửa bất kỳ tham số nào (k = 3 cố định, drop_sparse = False).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

os.environ.setdefault("MPLBACKEND", "Agg")

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import matplotlib.pyplot as plt
from matplotlib.patches import Patch, Rectangle
import numpy as np
import pandas as pd

from src.backtest.data import load_h1
from src.backtest.smc.stt9_structure import (
    STT9_K,
    build_stt9_candles,
    detect_stt9_structure,
    get_h4_bias_at,
    get_h4_bias_series,
    load_m1_raw_for_stt9,
)

DEV_START = pd.Timestamp("2018-01-01 00:00:00")
DEV_END = pd.Timestamp("2025-06-30 23:59:59")
YEARS = list(range(2018, 2026))


def _filter_dev_events(df: pd.DataFrame) -> pd.DataFrame:
    """Lọc sự kiện thuộc giai đoạn Development theo time_available >= DEV_START."""
    if df.empty:
        return df.copy()
    avail = pd.to_datetime(df["time_available"])
    candle_t = pd.to_datetime(df["time_candle"])
    mask = (avail >= DEV_START) & (candle_t <= DEV_END)
    return df[mask].copy().reset_index(drop=True)


def _print_swing_table(tf: str, sw_dev: pd.DataFrame) -> None:
    sw_dev["year"] = pd.to_datetime(sw_dev["time_available"]).dt.year
    piv = sw_dev.pivot_table(
        index="year", columns="swing_type", values="swing_id", aggfunc="count", fill_value=0
    ).reindex(YEARS, fill_value=0)
    for col in ("HIGH", "LOW"):
        if col not in piv.columns:
            piv[col] = 0
    piv = piv[["HIGH", "LOW"]]
    piv["TOTAL"] = piv["HIGH"] + piv["LOW"]
    print(f"\n=== SWINGS {tf} (k={STT9_K}, drop_sparse=False) ===")
    print(piv.to_string())
    print("TOTALS:", piv.sum().to_dict())


def _print_structure_table(tf: str, st_dev: pd.DataFrame) -> None:
    st_dev["year"] = pd.to_datetime(st_dev["time_available"]).dt.year
    cols = [
        "BULLISH_BOS",
        "BEARISH_BOS",
        "BULLISH_CHOCH",
        "BEARISH_CHOCH",
        "BULLISH_INIT_BREAK",
        "BEARISH_INIT_BREAK",
    ]
    piv = st_dev.pivot_table(
        index="year", columns="event_type", values="structure_id", aggfunc="count", fill_value=0
    ).reindex(YEARS, fill_value=0)
    for c in cols:
        if c not in piv.columns:
            piv[c] = 0
    piv = piv[cols]
    piv["TOTAL_BOS"] = piv["BULLISH_BOS"] + piv["BEARISH_BOS"]
    piv["TOTAL_CHOCH"] = piv["BULLISH_CHOCH"] + piv["BEARISH_CHOCH"]
    piv["TOTAL_INIT"] = piv["BULLISH_INIT_BREAK"] + piv["BEARISH_INIT_BREAK"]
    piv["TOTAL"] = piv["TOTAL_BOS"] + piv["TOTAL_CHOCH"] + piv["TOTAL_INIT"]
    print(f"\n=== STRUCTURE {tf} (k={STT9_K}, drop_sparse=False) ===")
    print(piv.to_string())
    print("TOTALS:", piv.sum().to_dict())


def _plot_ohlc_with_smc(
    candles_df: pd.DataFrame,
    swings_df: pd.DataFrame,
    struct_df: pd.DataFrame,
    t_start: pd.Timestamp,
    t_end: pd.Timestamp,
    title: str,
    out_path: Path,
    h4_struct_all: pd.DataFrame | None = None,
) -> None:
    """Vẽ biểu đồ nến OHLC kèm swing và sự kiện cấu trúc trong [t_start, t_end]."""
    sub = candles_df[
        (candles_df["time_utc"] >= t_start) & (candles_df["time_utc"] <= t_end)
    ].copy().reset_index(drop=True)
    if sub.empty:
        raise ValueError(f"Không có nến nào trong khoảng {t_start} .. {t_end}")

    time_to_x = {t: i for i, t in enumerate(sub["time_utc"])}
    fig, ax = plt.subplots(figsize=(15, 7), dpi=150)

    # Tô nền theo H4 bias nếu có (dùng time_utc để màu nền đổi đúng tại time_available = mép phải x + 0.5)
    if h4_struct_all is not None:
        biases = get_h4_bias_series(sub["time_utc"], h4_struct_all)
        for x, b in enumerate(biases):
            if b == "BULLISH":
                ax.axvspan(x - 0.5, x + 0.5, color="#d4f4dd", alpha=0.35, zorder=0)
            elif b == "BEARISH":
                ax.axvspan(x - 0.5, x + 0.5, color="#fadbd8", alpha=0.35, zorder=0)

    # Vẽ nến OHLC
    price_span = float(sub["high"].max() - sub["low"].min())
    offset = max(price_span * 0.025, 0.2)

    for x, row in sub.iterrows():
        op = float(row["open"])
        hi = float(row["high"])
        lo = float(row["low"])
        cl = float(row["close"])
        color = "#1b8a5a" if cl >= op else "#c0392b"
        ax.plot([x, x], [lo, hi], color=color, linewidth=1.0, zorder=2)
        body_lo = min(op, cl)
        body_h = max(abs(cl - op), price_span * 0.002)
        rect = Rectangle((x - 0.32, body_lo), 0.64, body_h, facecolor=color, edgecolor=color, zorder=3)
        ax.add_patch(rect)

    # Đánh dấu Swings
    sw_sub = swings_df[
        (swings_df["time_candle"] >= t_start) & (swings_df["time_candle"] <= t_end)
    ]
    for _, sw in sw_sub.iterrows():
        x = time_to_x.get(sw["time_candle"])
        if x is None:
            continue
        p = float(sw["price"])
        if sw["swing_type"] == "HIGH":
            ax.scatter([x], [p + offset * 0.6], marker="v", color="#8e44ad", s=55, zorder=5)
        else:
            ax.scatter([x], [p - offset * 0.6], marker="^", color="#2980b9", s=55, zorder=5)

    # Đánh dấu Structure BOS/CHoCH và nối từ Swing bị phá
    st_sub = struct_df[
        (struct_df["time_candle"] >= t_start) & (struct_df["time_candle"] <= t_end)
    ]
    swing_time_by_id = dict(zip(swings_df["swing_id"], swings_df["time_candle"]))

    for idx_ev, (_, ev) in enumerate(st_sub.iterrows()):
        x_brk = time_to_x.get(ev["time_candle"])
        if x_brk is None:
            continue
        p_brk = float(ev["price_broken"])
        sw_t = swing_time_by_id.get(int(ev["broken_swing_id"]))
        x_sw = time_to_x.get(sw_t, 0) if sw_t is not None else 0

        ev_type = str(ev["event_type"])
        is_choch = "CHOCH" in ev_type
        is_bull = "BULLISH" in ev_type
        line_col = "#e67e22" if is_choch else ("#145a32" if is_bull else "#78281f")
        ls = "-" if is_choch else "--"
        ax.plot([x_sw, x_brk], [p_brk, p_brk], color=line_col, linestyle=ls, linewidth=1.3, zorder=4)
        if is_choch and h4_struct_all is not None:
            ax.axvline(x_brk + 0.5, color="#e67e22", linestyle=":", linewidth=1.2, alpha=0.9, zorder=4)

        short_lbl = ev_type.replace("BULLISH_", "B_").replace("BEARISH_", "S_")
        y_txt = p_brk + (offset * (1.2 if is_bull else -1.4))
        va = "bottom" if is_bull else "top"
        ax.annotate(
            short_lbl,
            xy=(x_brk, p_brk),
            xytext=(x_brk, y_txt),
            fontsize=8,
            fontweight="bold" if is_choch else "normal",
            color=line_col,
            ha="center",
            va=va,
            bbox=dict(boxstyle="round,pad=0.18", facecolor="white", edgecolor=line_col, alpha=0.85),
            zorder=6,
        )

    # Trục thời gian gọn
    step = max(len(sub) // 10, 1)
    xticks = list(range(0, len(sub), step))
    xlabels = [sub["time_utc"].iloc[i].strftime("%m-%d %H:%M") for i in xticks]
    ax.set_xticks(xticks)
    ax.set_xticklabels(xlabels, rotation=25, ha="right", fontsize=8)
    ax.set_xlim(-1, len(sub))
    ax.set_ylim(float(sub["low"].min()) - offset * 2.5, float(sub["high"].max()) + offset * 2.5)
    ax.set_ylabel("Price (USD)")
    ax.set_title(title, fontsize=11, fontweight="bold")
    ax.grid(True, linestyle=":", alpha=0.45)

    handles = [
        plt.Line2D([0], [0], marker="v", color="w", markerfacecolor="#8e44ad", markersize=8, label="Swing High"),
        plt.Line2D([0], [0], marker="^", color="w", markerfacecolor="#2980b9", markersize=8, label="Swing Low"),
        plt.Line2D([0], [0], color="#e67e22", linewidth=1.5, label="CHoCH"),
        plt.Line2D([0], [0], color="#145a32", linestyle="--", linewidth=1.3, label="BOS"),
    ]
    if h4_struct_all is not None:
        handles.extend([
            Patch(facecolor="#d4f4dd", alpha=0.5, label="H4 Bias BULLISH"),
            Patch(facecolor="#fadbd8", alpha=0.5, label="H4 Bias BEARISH"),
            plt.Line2D([0], [0], color="#e67e22", linestyle=":", linewidth=1.2, label="CHoCH time_available"),
        ])
    ax.legend(handles=handles, loc="upper left", ncol=4, fontsize=8, framealpha=0.9)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(out_path)
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only-h4-plot", action="store_true", help="Chỉ vẽ lại ảnh H4 tuần 2024-06-25 -> 2024-07-02")
    args = parser.parse_args()

    logs_dir = _REPO_ROOT / "logs"

    if args.only_h4_plot:
        m1_h4 = load_m1_raw_for_stt9(start_date=None, end_date="2024-07-05")
        h4_candles = build_stt9_candles(m1_h4, "H4")
        h4_swings, h4_struct = detect_stt9_structure(h4_candles, "H4", k=STT9_K)
        h4_t0 = pd.Timestamp("2024-06-25 00:00:00")
        h4_t1 = pd.Timestamp("2024-07-02 00:00:00")
        p_h4 = logs_dir / "stt9_step31_h4_week.png"
        _plot_ohlc_with_smc(
            h4_candles,
            h4_swings,
            h4_struct,
            h4_t0,
            h4_t1,
            f"STT 9 Step 3.1 — H4 1-Week Context & Bias Flip ({h4_t0.date()} -> {h4_t1.date()})",
            p_h4,
            h4_struct_all=h4_struct,
        )
        print(f"Saved H4 plot: {p_h4} ({p_h4.stat().st_size:,} bytes)")
        return

    print("Loading M1 (2014-06-13 -> 2025-06-30)...")
    m1_all = load_m1_raw_for_stt9(start_date=None, end_date="2025-06-30")
    print(f"Loaded {len(m1_all):,} M1 bars.")

    data_by_tf = {}
    for tf in ("H4", "M15", "M5"):
        candles = build_stt9_candles(m1_all, tf)
        swings, struct = detect_stt9_structure(candles, tf, k=STT9_K)
        sw_dev = _filter_dev_events(swings)
        st_dev = _filter_dev_events(struct)
        data_by_tf[tf] = (candles, swings, struct, sw_dev, st_dev)
        _print_swing_table(tf, sw_dev)
        _print_structure_table(tf, st_dev)

    # Thống kê H4 Bias theo giờ đồng hồ thị trường mở (h1_utc trên Development)
    h4_candles, _, h4_struct, _, h4_st_dev = data_by_tf["H4"]
    h1_dev = load_h1(start_date="2018-01-01", end_date="2025-06-30", allow_robustness=False)
    h1_times = pd.to_datetime(h1_dev["time_utc"])
    h4_biases = get_h4_bias_series(h1_times, h4_struct)

    # Đối chiếu chéo 10 mốc ngẫu nhiên (seed cố định) với get_h4_bias_at(..., h4_df=h4_candles)
    rng = np.random.default_rng(42)
    sample_idxs = rng.choice(len(h1_times), size=10, replace=False)
    for idx in sample_idxs:
        ts = h1_times.iloc[int(idx)]
        expected = str(h4_biases[int(idx)])
        actual = get_h4_bias_at(ts, h4_df=h4_candles)
        assert actual == expected, f"Mismatch get_h4_bias_at vs series at {ts}: {actual} != {expected}"

    bias_df = pd.DataFrame({
        "time_utc": h1_times,
        "year": h1_times.dt.year,
        "bias": h4_biases,
    })

    h4_st_dev["year"] = pd.to_datetime(h4_st_dev["time_available"]).dt.year
    h4_st_dev["is_flip"] = h4_st_dev["new_trend"] != h4_st_dev["prior_trend"]
    flips_by_year = h4_st_dev.groupby("year")["is_flip"].sum().reindex(YEARS, fill_value=0)

    bias_rows = []
    for yr in YEARS:
        sub_b = bias_df[bias_df["year"] == yr]
        n_hrs = len(sub_b)
        pct_bull = (sub_b["bias"] == "BULLISH").mean() * 100.0
        pct_bear = (sub_b["bias"] == "BEARISH").mean() * 100.0
        pct_neut = (sub_b["bias"] == "NEUTRAL").mean() * 100.0
        bias_rows.append({
            "year": yr,
            "open_hours": n_hrs,
            "pct_BULLISH": round(pct_bull, 2),
            "pct_BEARISH": round(pct_bear, 2),
            "pct_NEUTRAL": round(pct_neut, 2),
            "bias_flips": int(flips_by_year.loc[yr]),
        })
    bias_summary = pd.DataFrame(bias_rows).set_index("year")
    total_hrs = len(bias_df)
    print("\n=== H4 BIAS DISTRIBUTION (% OPEN MARKET HOURS) & FLIPS ===")
    print(bias_summary.to_string())
    print(
        f"TOTAL: open_hours={total_hrs}, "
        f"BULLISH={(bias_df['bias']=='BULLISH').mean()*100:.2f}%, "
        f"BEARISH={(bias_df['bias']=='BEARISH').mean()*100:.2f}%, "
        f"NEUTRAL={(bias_df['bias']=='NEUTRAL').mean()*100:.2f}%, "
        f"flips={int(flips_by_year.sum())}"
    )

    # Vẽ 3 biểu đồ PNG kiểm tra trực quan
    logs_dir = _REPO_ROOT / "logs"

    # 1. H4: 1 tuần có đổi bias (CHoCH) trong năm 2024
    h4_choch_2024 = h4_st_dev[
        (h4_st_dev["year"] == 2024) & (h4_st_dev["event_type"].str.contains("CHOCH"))
    ]
    anchor_h4 = pd.to_datetime(h4_choch_2024.iloc[len(h4_choch_2024) // 2]["time_candle"])
    h4_t0 = anchor_h4.floor("D") - pd.Timedelta(days=3)
    h4_t1 = h4_t0 + pd.Timedelta(days=7)
    p_h4 = logs_dir / "stt9_step31_h4_week.png"
    _plot_ohlc_with_smc(
        h4_candles,
        data_by_tf["H4"][1],
        h4_struct,
        h4_t0,
        h4_t1,
        f"STT 9 Step 3.1 — H4 1-Week Context & Bias Flip ({h4_t0.date()} -> {h4_t1.date()})",
        p_h4,
        h4_struct_all=h4_struct,
    )

    # 2. M15: 1 ngày trong năm 2024 có cấu trúc rõ (chọn ngày gần anchor_h4 có nhiều sự kiện)
    m15_candles, m15_sw, m15_st, _, m15_st_dev = data_by_tf["M15"]
    m15_2024 = m15_st_dev[m15_st_dev["year"] == 2024].copy()
    m15_2024["day"] = pd.to_datetime(m15_2024["time_candle"]).dt.floor("D")
    day_counts = m15_2024.groupby("day").size()
    m15_day = pd.Timestamp(day_counts[day_counts >= 4].index[0])
    p_m15 = logs_dir / "stt9_step31_m15_day.png"
    _plot_ohlc_with_smc(
        m15_candles,
        m15_sw,
        m15_st,
        m15_day,
        m15_day + pd.Timedelta(hours=23, minutes=45),
        f"STT 9 Step 3.1 — M15 1-Day Swings & Structure ({m15_day.date()})",
        p_m15,
    )

    # 3. M5: 1 phiên (6 giờ) trên M5 trong năm 2024
    m5_candles, m5_sw, m5_st, _, m5_st_dev = data_by_tf["M5"]
    m5_2024 = m5_st_dev[
        (m5_st_dev["year"] == 2024)
        & (pd.to_datetime(m5_st_dev["time_candle"]).dt.hour >= 8)
        & (pd.to_datetime(m5_st_dev["time_candle"]).dt.hour < 14)
    ].copy()
    m5_2024["day"] = pd.to_datetime(m5_2024["time_candle"]).dt.floor("D")
    sess_counts = m5_2024.groupby("day").size()
    m5_day = pd.Timestamp(sess_counts[sess_counts >= 5].index[0])
    p_m5 = logs_dir / "stt9_step31_m5_session.png"
    _plot_ohlc_with_smc(
        m5_candles,
        m5_sw,
        m5_st,
        m5_day + pd.Timedelta(hours=8),
        m5_day + pd.Timedelta(hours=14),
        f"STT 9 Step 3.1 — M5 London/NY-Overlap Session ({m5_day.date()} 08:00-14:00 UTC)",
        p_m5,
    )

    print("\nSaved PNGs:")
    for p in (p_h4, p_m15, p_m5):
        print(f" - {p} ({p.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()

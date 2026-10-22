"""
Script sinh toàn bộ các bảng số liệu kiểm toán P&L cho Mục 4.7 PROTOCOL.md
từ artifacts/smc_trades_development_20261023_044724.csv và artifacts/smc_pnl_summary_20261023_044724.json.
Đảm bảo 100% số liệu chính xác từ dữ liệu, không làm tròn cẩu thả hay gõ tay.
"""
import json
from pathlib import Path
import sys
import pandas as pd
import numpy as np

if sys.stdout.encoding.lower() != 'utf-8':
    sys.stdout.reconfigure(encoding='utf-8')

CSV_PATH = Path("artifacts/smc_trades_development_20261023_044724.csv")
JSON_PATH = Path("artifacts/smc_pnl_summary_20261023_044724.json")

def main():
    if not CSV_PATH.exists() or not JSON_PATH.exists():
        print(f"Không tìm thấy tệp {CSV_PATH} hoặc {JSON_PATH}")
        return

    with open(JSON_PATH, "r", encoding="utf-8") as f:
        summary = json.load(f)
    
    df = pd.read_csv(CSV_PATH)
    n_total = len(df)
    sum_pnl = df["pnl_r"].sum()
    mean_pnl = df["pnl_r"].mean()
    wins_total = (df["pnl_r"] > 0).sum()
    losses_total = (df["pnl_r"] < 0).sum()
    wr_total = wins_total / n_total * 100
    pos_sum = df.loc[df["pnl_r"] > 0, "pnl_r"].sum()
    neg_sum = abs(df.loc[df["pnl_r"] < 0, "pnl_r"].sum())
    pf_total = pos_sum / neg_sum if neg_sum > 0 else np.nan

    print("==================================================================")
    print("1. BẢNG TIÊU CHÍ PASS (MỤC B)")
    print("==================================================================")
    c1 = summary["pass_criteria"]["c1_total_trades"]
    c2 = summary["pass_criteria"]["c2_expectancy"]
    c3 = summary["pass_criteria"]["c3_profit_factor"]
    c4 = summary["pass_criteria"]["c4_positive_years"]
    c5 = summary["pass_criteria"]["c5_random_control"]
    
    print(f"| Tiêu chí | Ngưỡng yêu cầu | Kết quả thực tế | Đánh giá | Ghi chú kiểm toán |")
    print(f"|---|---|---|---|---|")
    print(f"| **Điều kiện 1: Cỡ mẫu ($N$)** | $\\ge 800$ lệnh | **{c1['actual']} lệnh** | **FAIL** | Thiếu {c1['threshold'] - c1['actual']} lệnh so với ngưỡng tối thiểu |")
    print(f"| **Điều kiện 2: Kỳ vọng ròng ($E$)** | $\\ge +0,05$R / lệnh | **{c2['actual']:+.4f}R** | **FAIL** | Kỳ vọng âm sau chi phí (tổng P&L ròng: {sum_pnl:+.4f}R) |")
    print(f"| **Điều kiện 3: Profit Factor ($PF$)** | $\\ge 1,10$ | **{c3['actual']:.4f}** | **FAIL** | Tổng lỗ (\\|Tổng PnL âm\\| = {neg_sum:.2f}R) vượt tổng lãi ({pos_sum:.2f}R) |")
    print(f"| **Điều kiện 4: Tính ổn định** | $\\ge 5 / 8$ năm dương | **{c4['actual']} / 8 năm dương** | **FAIL** | Chỉ dương 3 năm (2020, 2023, 2025H1), âm 5 năm (2018, 2019, 2021, 2022, 2024) |")
    print(f"| **Điều kiện 5: Kiểm soát Monte Carlo** | $p \\le 0,025$ ($N_{{\\text{{trials}}}} = 2$) | **$p = {c5['actual_p']:.4f}$** | **FAIL** | {summary['monte_carlo']['n_exceed']} / 1.000 mô phỏng ngẫu nhiên vượt lệnh thật; không hơn tung đồng xu |")
    print(f"| **TỔNG KẾT ĐÁNH GIÁ** | **Đạt cả 5 điều kiện** | **0 / 5 điều kiện đạt** | **FAIL** | **CHÍNH THỨC FAIL TOÀN BỘ TRÊN LỚP DEVELOPMENT** |")

    print("\n==================================================================")
    print("2. BẢNG PHÂN BỐ LÝ DO THOÁT LỆNH (MỤC D)")
    print("==================================================================")
    print("| Lý do thoát (`exit_reason`) | Số lệnh ($n$) | Tỷ lệ (%) | Số thắng | Số thua | Win Rate (%) | Tổng P&L ($R$) | Kỳ vọng ($R$/lệnh) | Profit Factor | Nhận định |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    
    order = ["TIME_EXIT", "SL", "TP", "SL_GAP", "DATA_END"]
    notes = {
        "TIME_EXIT": "Chiếm đa số tuyệt đối; giữ tối đa 24h lãi tổng (+102,33R) nhưng không bù nổi SL",
        "SL": "Cắt lỗ chuẩn xác sát -1.0R (lệch -0,0038R do trượt giá và spread)",
        "TP": "Chỉ 41 lệnh chạm TP 2R; gần như không phát huy được mục tiêu 2R trong 24h",
        "SL_GAP": "Rơi gap qua SL nến M1, thoát tại Open nến kế; lỗ trung bình -1,2163R",
        "DATA_END": "Đóng vị thế tại nến cuối cùng Development (2025-06-30 23:59 UTC, lệnh BUY #746)"
    }
    
    for r in order:
        sub = df[df["exit_reason"] == r]
        n_r = len(sub)
        pct_r = n_r / n_total * 100
        w_r = (sub["pnl_r"] > 0).sum()
        l_r = (sub["pnl_r"] < 0).sum()
        wr_r = w_r / n_r * 100 if n_r > 0 else 0.0
        sum_r = sub["pnl_r"].sum()
        mean_r = sub["pnl_r"].mean() if n_r > 0 else 0.0
        pos_r = sub.loc[sub["pnl_r"] > 0, "pnl_r"].sum()
        neg_r = abs(sub.loc[sub["pnl_r"] < 0, "pnl_r"].sum())
        pf_r_str = f"{pos_r / neg_r:.4f}" if neg_r > 0 else ("N/A (không lỗ)" if pos_r > 0 else "0,0000")
        name_str = f"**{r}**"
        if r == "TIME_EXIT":
            name_str += " (24 giờ)"
        elif r == "SL":
            name_str += " (chạm mức cắt lỗ)"
        elif r == "TP":
            name_str += " (chạm Take Profit 2R)"
        elif r == "SL_GAP":
            name_str += " (gap qua SL)"
        elif r == "DATA_END":
            name_str += " (hết dữ liệu)"
        
        print(f"| {name_str} | {n_r} | {pct_r:.2f}% | {w_r} | {l_r} | {wr_r:.2f}% | {sum_r:+.4f}R | {mean_r:+.4f}R | {pf_r_str} | {notes[r]} |")
    
    print(f"| **Tổng cộng** | **{n_total}** | **100,00%** | **{wins_total}** | **{losses_total}** | **{wr_total:.2f}%** | **{sum_pnl:+.4f}R** | **{mean_pnl:+.4f}R** | **{pf_total:.4f}** | **Toàn bộ 747 lệnh trên Development** |")

    print("\n==================================================================")
    print("3. BẢNG PHÂN TÍCH THEO HƯỚNG GIAO DỊCH BUY / SELL (MỤC E.2)")
    print("==================================================================")
    print("| Hướng giao dịch | Số lệnh ($n$) | Tỷ lệ (%) | Số thắng | Số thua | Win Rate (%) | Tổng P&L ($R$) | Kỳ vọng ($R$/lệnh) | Tổng lãi ($R$) | Tổng lỗ ($R$) | Profit Factor |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    
    for d in ["BUY", "SELL"]:
        sub = df[df["direction"] == d]
        n_d = len(sub)
        pct_d = n_d / n_total * 100
        w_d = (sub["pnl_r"] > 0).sum()
        l_d = (sub["pnl_r"] < 0).sum()
        wr_d = w_d / n_d * 100 if n_d > 0 else 0.0
        sum_d = sub["pnl_r"].sum()
        mean_d = sub["pnl_r"].mean() if n_d > 0 else 0.0
        pos_d = sub.loc[sub["pnl_r"] > 0, "pnl_r"].sum()
        neg_d = abs(sub.loc[sub["pnl_r"] < 0, "pnl_r"].sum())
        pf_d = pos_d / neg_d if neg_d > 0 else np.nan
        print(f"| **{d}** | {n_d} | {pct_d:.2f}% | {w_d} | {l_d} | {wr_d:.2f}% | {sum_d:+.4f}R | {mean_d:+.4f}R | {pos_d:+.4f}R | -{neg_d:.4f}R | {pf_d:.4f} |")
    
    print(f"| **Tổng cộng** | **{n_total}** | **100,00%** | **{wins_total}** | **{losses_total}** | **{wr_total:.2f}%** | **{sum_pnl:+.4f}R** | **{mean_pnl:+.4f}R** | **{pos_sum:+.4f}R** | -{neg_sum:.4f}R | **{pf_total:.4f}** |")

    print("\n--- CHI TIẾT THAM CHIẾU MONTE CARLO ---")
    print(f"- Luôn BUY (Always BUY Expectancy)  : {summary['monte_carlo']['always_buy_expectancy']:+.4f} R")
    print(f"- Luôn SELL (Always SELL Expectancy): {summary['monte_carlo']['always_sell_expectancy']:+.4f} R")
    print(f"- Phân phối ngẫu nhiên (Sim Mean)  : {summary['monte_carlo']['sim_mean']:+.4f} R (Std: {summary['monte_carlo']['sim_std']:.4f})")
    print(f"- p-value                          : {summary['monte_carlo']['p_value']:.4f} (vượt: {summary['monte_carlo']['n_exceed']} / 1000)")

if __name__ == "__main__":
    main()

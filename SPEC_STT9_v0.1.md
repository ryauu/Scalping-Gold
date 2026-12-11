# SPEC_STT9_v0.1 — SMC Top-Down: Sweep M15 + Limit tại CE FVG M5

**Trạng thái:** ĐÃ ĐÓNG BĂNG (Git tag gốc: `stt9-v0.1-frozen`; bản làm rõ trước khi code: `stt9-v0.1.1`; bản làm rõ trước Bước 3.1: `stt9-v0.1.2`; bản làm rõ trước Bước 3.2: `stt9-v0.1.3`). Sau khi tag, không sửa tại chỗ: mọi thay đổi đi kèm tag mới.

## 0. Phạm vi và thống kê

- STT 9 là thử nghiệm đăng ký trước thứ 3 (baseline phiên Á, STT 8, STT 9). **N_trials = 3**, ngưỡng $p \le 0{,}05 / 3 \approx \mathbf{0{,}0167}$.
- Một thử nghiệm duy nhất: cả phễu (H4 bias → sweep M15 → setup M5 → Limit CE) là một quy tắc. Không chạy biến thể nào khác để chọn tham số.
- Điều kiện PASS (Development), cần cả 5, giữ nguyên [`PROTOCOL.md`](PROTOCOL.md):
  1. `ENTERED` ≥ 800 lệnh
  2. Kỳ vọng ròng ≥ +0,05R
  3. PF ≥ 1,10
  4. ≥ 5/8 năm dương
  5. $p \le 0{,}0167$ so với kiểm soát ngẫu nhiên (seed 42)
- Chia dữ liệu như `PROTOCOL.md`: Development 2018-01-01 → 2025-06-30; Robustness 2014-07-01 → 2017-12-31; Holdout 2025-07-01 → 2026-10-13. Robustness và Holdout chỉ mở nếu Development PASS. Ghi nhận trung thực: Robustness đã bị quét 282 tín hiệu (chỉ đếm, không P&L) ở lần chạy kiểm tra của STT 8.
- STT 9 khác STT 8 đồng thời ở khung thời gian, bias H4 và cơ chế vào lệnh (Limit). Báo cáo không được diễn giải kết quả như phân tích từng thành phần (ablation) của STT 8.

## 1. Khung thời gian và toàn vẹn thời điểm (point-in-time)

- H4, M15, M5 dựng từ M1 sạch (data v2, UTC, `data/clean/GOLD_M1_utc`). H4 neo 00:00 UTC (00/04/08/12/16/20). Nến thiếu M1 hoặc rơi vào giờ nghỉ đánh dấu `is_sparse` và `spans_gap`. H1 chỉ dùng cho `TIME_EXIT`.
- Mọi quyết định chỉ dùng nến **đã đóng** tại thời điểm quyết định. `time_available` của swing = giờ đóng nến $i+k$.
- Nến chưa đóng (ví dụ nến M15 chứa thời điểm M5 xác nhận) chỉ được đọc qua các M1 đã xảy ra tính đến thời điểm quyết định. Không dùng High/Low/Close của cả nến.
- Warm-up mặc định nạp từ đầu kho dữ liệu (`warmup_months=None`, bao hàm > 24 tháng trước Development) và quy ước dựng lại từ lịch sử kế thừa [`SMC_SPEC.md`](SMC_SPEC.md).

## 2. Tham số PRIMARY (đóng băng)

| Tham số | Giá trị |
|---|---|
| $k$ (swing, cả H4, M15, M5) | 3 |
| $\gamma$ (size FVG M5) | $0{,}15 \times \text{ATR}(14, \text{M5})[i-1]$ |
| $\varepsilon$ (dung sai EQH/EQL M15) | 0,08 |
| $\delta_{\text{SL}}$ (đệm SL) | $0{,}08 \times \text{ATR}(14, \text{M15})$ |
| Hạn pool M15 ($M_{\text{M15}}$) | 24 giờ (96 hàng nến M15) |
| Hạn FVG M5 ($M_{\text{FVG,M5}}$) | 24 giờ (288 hàng nến M5) |
| $N_{\text{window}}$ (sweep M15 → setup M5) | 24 giờ theo đồng hồ ($\text{Timedelta(hours=24)}$) |
| Hiệu lực lệnh Limit | 12 nến M5 (60 phút theo đồng hồ) |
| TP | $2R$ |
| `TIME_EXIT` | 24 hàng H1 kể từ lúc khớp |
| Hệ số sàn chi phí | 12,5 |

v0.1 không định nghĩa bộ EXPLORATORY. Nếu muốn kiểm độ nhạy thì khai báo riêng, không dùng để chọn tham số.

## 3. Tầng 1: Bias H4

- Cấu trúc H4: swing $k=3$, trạng thái `NEUTRAL` / `BULLISH` / `BEARISH` và `INIT_BREAK` theo [`SMC_SPEC.md`](SMC_SPEC.md) (phá đầu tiên từ `NEUTRAL` xác lập trạng thái xu hướng `BULLISH`/`BEARISH` nhưng không phải tín hiệu giao dịch).
- Bias tại thời điểm quyết định $t$ = trạng thái `new_trend` sau nến H4 đã đóng gần nhất ($\text{time\_available} \le t$).
- `BULLISH` → chỉ BUY. `BEARISH` → chỉ SELL. `NEUTRAL` → không giao dịch.

## 4. Tầng 2: Sweep pool M15

- Pool (kế thừa `SMC_SPEC.md`, áp dụng trên M15): swing M15 đã xác nhận ($k=3$), EQH/EQL ($\varepsilon=0{,}08$), PDH/PDL (cắt 17:00 NY), biên vùng Á (00:00–07:00 UTC, khả dụng lúc 07:00 UTC). Hết hạn sau 96 hàng nến M15 ($M=96$).
- Sweep = nến M15 có râu vượt pool và **đóng cửa quay lại** phía trong ($\text{High} > \text{Pool}$ và $\text{Close} \le \text{Pool}$ với High pool; $\text{Low} < \text{Pool}$ và $\text{Close} \ge \text{Pool}$ với Low pool). Sweep chỉ có hiệu lực từ lúc nến đó đóng (gọi nến này là `s`, thời điểm mở là `s_open`, thời điểm đóng là `t_close(s)`).
- Xung đột hai đầu tại `s` (`DROP_CONFLICT_SWEEP`): nếu cùng một nến M15 `s` vừa quét High pool vừa quét Low pool thì hủy cả hai hướng tại `s`, không mở sweep. Nhiều pool cùng hướng bị quét tại `s` thì gộp thành một sweep duy nhất theo hướng đó tại `s`.
- Hướng: sweep phía **ngược** bias H4 đang có hiệu lực. `BULLISH` → sweep pool phía dưới (Low pool) → BUY. `BEARISH` → sweep pool phía trên (High pool) → SELL.
- Tiêu thụ: sweep bị đánh dấu `CONSUMED` ngay khi sinh tín hiệu tại `c5` (xem mục 5), không hoàn lại bất kể kết cục lệnh. Mỗi sweep sinh tối đa một setup. Nhiều sweep cùng hướng còn hiệu lực tại `c5` thì dùng sweep có `t_close(s)` gần nhất tính đến `t_close(c5)` (và đồng thời tiêu thụ các sweep hợp lệ cũ hơn $\le s$, kế thừa C6.3 của STT 8).

## 5. Tầng 3: Setup M5

Setup được xác nhận tại nến M5 `c5` (khi nến đóng tại `t_close(c5)`) nếu tại `t_close(c5)` Bias H4 khác `NEUTRAL` và đồng thời thỏa:

1. `c5` đóng cửa phá swing M5 đã xác nhận ($k=3$), cùng hướng Bias H4: `CHoCH` hoặc `BOS`. Loại `INIT_BREAK`.
2. Tồn tại FVG M5 cùng hướng với Bias H4, có nến thứ ba hoàn tất **sau** thời điểm đóng nến `s` ($\text{fvg.time\_available} > t_{\text{close}}(s)$ và $\text{fvg.time\_available} \le t_{\text{close}}(c5)$), còn hiệu lực (`ACTIVE`: đã `CREATED` hoặc `TESTED`, chưa `INVALIDATED` hay `EXPIRED` với hạn $M_{\text{FVG,M5}} = 288$ nến M5) tại `t_close(c5)`, có `spans_gap == False`, và $\text{gap\_size} \ge \gamma \times \text{ATR}(14, \text{M5})[i-1]$ (ATR chỉ gồm các nến M5 đóng **trước** nến thứ ba của FVG, như `SMC_SPEC.md`). Nhiều FVG thỏa điều kiện thì lấy cái tạo gần nhất ($\max(\text{fvg.time\_available})$).
3. Khoảng cách thời gian từ lúc `s` đóng đến lúc `c5` đóng không quá 24 giờ: $0 < t_{\text{close}}(c5) - t_{\text{close}}(s) \le \text{Timedelta(hours=24)}$.

Tín hiệu sinh ra tại thời điểm đóng của `c5` (`t_signal = t_close(c5)`). Từ đây sweep tương ứng (và các sweep cùng hướng cũ hơn trong cửa sổ) là `CONSUMED`.

## 6. Hình học lệnh

```
FVG bullish: bottom = High[i-2], top = Low[i]    -> CE = (bottom + top) / 2
FVG bearish: top = Low[i-2],  bottom = High[i]   -> CE = (bottom + top) / 2

SL (BUY)  = min Low  của M1 trong [s_open, t_close(c5)) - δ_SL
SL (SELL) = max High của M1 trong [s_open, t_close(c5)) + δ_SL
R_dist    = |CE - SL|
TP (BUY)  = CE + 2 * R_dist ; TP (SELL) = CE - 2 * R_dist
```

- Cực trị SL chỉ quét các nến M1 có $\text{time\_utc} \in [s_{\text{open}}, t_{\text{close}}(c5))$ (tức các nến M1 đã đóng tính đến đúng `t_close(c5)`). Không lấy phần tương lai của nến M15 đang chạy.
- $\delta_{\text{SL}} = 0{,}08 \times \text{ATR}(14, \text{M15})$, tính trên chuỗi nến M15 **đã đóng** tính đến `t_close(c5)` ($\text{time\_available} \le t_{\text{close}}(c5)$).
- Mức SL, CE, $R_{\text{dist}}$, TP được chốt cố định tại `t_close(c5)`.

## 7. Thác nước xử lý tín hiệu

Thứ tự tại `t_signal = t_close(c5)` (dừng ở nhãn đầu tiên thỏa, sweep vẫn bị `CONSUMED`):

1. `SPLIT_END`, `MARKET_CLOSED`, `DAILY_BREAK`: kế thừa quy ước STT 8 (kiểm tra tại `t_signal`: `t_signal >= split_end`; không có nến M1/H1 mở phiên tại `t_signal` hoặc rơi vào giờ nghỉ bảo trì 17:00–18:00 NY).
2. `POSITION_BUSY`: tại `t_signal` đang có vị thế mở **hoặc** đang có lệnh Limit chờ chưa kết thúc. Tín hiệu mới bị loại, sweep vẫn `CONSUMED`.
3. Tính CE, SL, $R_{\text{dist}}$.
4. `INVALID_RDIST`: $(R_{\text{dist}} \le 0)$ hoặc $(\text{BUY và } \text{SL} \ge \text{CE})$ hoặc $(\text{SELL và } \text{SL} \le \text{CE})$ hoặc $R_{\text{dist}} < 12{,}5 \times \text{friction\_year}(t_{\text{signal}})$, hoặc $R_{\text{dist}} > 0{,}10 \times \text{CE}$. Không đặt Limit. (Không áp sàn $\alpha_{\text{ATR}} \times \text{ATR}$).
5. Phát lệnh Limit (`N_placed`) tại CE, hiệu lực 60 phút theo đồng hồ (12 nến M5: trong khoảng $(t_{\text{signal}}, t_{\text{signal}} + 60\text{ phút}]$).
   - Nếu ngay khi tạo lệnh tại `t_signal`, CE đã nằm phía "đã khớp" so với giá đóng cửa nến `c5` (BUY: $\text{CE} \ge \text{Close\_bid}(c5) + \text{spread\_year}(t_{\text{signal}})$; SELL: $\text{CE} \le \text{Close\_bid}(c5)$), lệnh được ghi nhận hủy ngay lập tức với nhãn `CE_REACHED`.

`friction_year = spread_price_year + 2 * slip_price` (với `spread_price_year = spread_median_points * 1.25 * 0.01`, `slip_price = 5 points = 0.05 USD`, đọc từ `config/spreads.json`, như `SMC_SPEC.md`).

## 8. Vòng đời lệnh Limit và khớp

Giá M1 là Bid. `spread_year` (đơn vị USD = `spread_median_points * 1.25 * 0.01`) lấy theo năm của nến M1 đang xét. Quét tuần tự từng nến M1 có thời điểm mở $t_{\text{m1}} \in [t_{\text{signal}}, t_{\text{signal}} + 60\text{ phút})$ (tức đóng cửa trong $(t_{\text{signal}}, t_{\text{signal}} + 60\text{ phút}]$):

- **Kiểm tra đổi Bias H4 trước khi xét nến M1 (`CANCEL_BIAS`):** Nếu tại thời điểm mở $t_{\text{m1}}$ của nến M1 đang xét, có một nến H4 vừa đóng cửa ($\text{time\_available} == t_{\text{m1}}$) làm Bias H4 đổi khác với hướng của lệnh Limit chờ (kể cả sang `NEUTRAL`), lệnh Limit chờ bị hủy ngay lập tức với nhãn `CANCEL_BIAS` trước khi xét giá của nến M1 đó. Chỉ hủy lệnh chờ, **không** đóng vị thế đã khớp.
- **Gap mở cửa vượt cả CE lẫn SL (`SL_GAP`):**
  - Với BUY Limit: nếu $\text{Open\_bid} + \text{spread\_year} < \text{CE}$ và $\text{Open\_bid} \le \text{SL}$.
  - Với SELL Limit: nếu $\text{Open\_bid} > \text{CE}$ và $\text{Open\_bid} + \text{spread\_year} \ge \text{SL}$.
  - Khi đó: lệnh được tính là **đã khớp (`ENTERED`) tại đúng giá `CE`** (không hưởng giá tốt hơn) và **thoát ngay lập tức tại Open** của chính nến M1 đó với nhãn `SL_GAP` (BUY thoát tại $\text{Open\_bid} - \text{slip}$; SELL thoát tại $\text{Open\_bid} + \text{spread\_year} + \text{slip}$; lỗ $> 1R$).
- **Khớp lệnh Limit thông thường:**
  - **Buy Limit khớp** khi $\text{Low\_bid} + \text{spread\_year} < \text{CE}$ (xuyên nghiêm ngặt).
  - **Sell Limit khớp** khi $\text{High\_bid} > \text{CE}$ (xuyên nghiêm ngặt).
  - Giá khớp (`entry_exec`) là đúng **CE** (không cộng thêm slip lúc khớp Limit).
- **Quy tắc tại chính nến M1 khớp Limit:**
  - Nến M1 khớp Limit **không** được chạm TP trong chính nó.
  - SL của vị thế được xét ngay từ chính nến M1 khớp: nếu trong nến M1 khớp lệnh cũng chạm SL (BUY: $\text{Low\_bid} \le \text{SL}$; SELL: $\text{High\_bid} + \text{spread\_year} \ge \text{SL}$), vị thế thoát ngay trong nến đó tại mức SL (BUY: $\text{SL} - \text{slip}$; SELL: $\text{SL} + \text{slip}$) và ghi nhãn thoát là `HIT_SL` (tương đương lỗ $-1R$ cộng trượt giá thoát).
  - Từ nến M1 kế tiếp sau nến khớp trở đi, vị thế được quét SL / TP / `TIME_EXIT` / `DATA_END` bình thường theo Mục 9.
- **Hết hạn lệnh chờ (`EXPIRED_LIMIT`):**
  - Nếu hết cửa sổ 60 phút theo đồng hồ (đến mốc $t_{\text{signal}} + 60\text{ phút}$) hoặc chạm `split_end` mà lệnh Limit vẫn chưa khớp và chưa bị `CANCEL_BIAS`, lệnh chờ bị hủy với nhãn `EXPIRED_LIMIT`.
- *(Ghi chú về `CANCEL_SL`)*: Vì SL luôn nằm phía sau CE (BUY: $\text{SL} < \text{CE}$; SELL: $\text{SL} > \text{CE}$), mọi trường hợp giá đi từ ngoài chạm tới SL đều phải đi qua CE trước (hoặc nhảy gap qua cả CE lẫn SL và đã xử lý ở quy tắc `SL_GAP` trên). Nhãn `CANCEL_SL` được giữ trong bộ đếm phễu với giá trị lý thuyết bằng 0 để minh bạch kiểm toán.

## 9. Thoát lệnh và chi phí

- Kế thừa quy ước C5–C11 của STT 8 cho các nến M1 **sau** nến khớp Limit:
  - Thứ tự ưu tiên: `SL_GAP` > `TIME_EXIT` (tại mốc mở nến đạt 24 hàng H1) > `SL` > `TP` > `DATA_END`.
  - Trong cùng 1 nến M1 nếu chạm cả SL và TP thì ưu tiên xử thua `SL`.
  - Gap vượt TP chỉ khớp tại đúng mức TP (BUY: $\text{TP} - \text{slip}$; SELL: $\text{TP} + \text{slip}$).
  - `DATA_END` ở mốc `end` của `config/splits.json` (`2025-06-30 23:59:00 UTC` cho Development).
  - `swap = 0` (hạn chế đã biết, lạc quan).
- `TIME_EXIT` sau **24 hàng dữ liệu H1** kể từ lúc khớp (`t_fill`): tìm hàng H1 chứa thời điểm khớp `t_fill` làm hàng thứ nhất ($h_1$), giữ tối đa đến khi hàng H1 thứ 24 ($h_{24} = h_1 + 23$) đóng cửa; thoát tại giá Open của nến M1 đầu tiên tại hoặc sau thời điểm đóng cửa của $h_{24}$.
- Chi phí hạch toán khi quản lý và thoát vị thế dùng `spread_year(t_fill)` (năm của thời điểm khớp Limit). Sàn `INVALID_RDIST` ở Mục 7 dùng `friction_year(t_signal)` (năm của thời điểm sinh tín hiệu). Hai mốc có thể khác năm quanh 31/12 và cố ý tách riêng.
- $R_{\text{dist}} = |\text{CE} - \text{SL}|$ đo từ giá khớp thực (= CE). Công thức R của lệnh:
  $$\text{BUY: } R = \frac{\text{exit\_price} - \text{CE}}{R_{\text{dist}}} \quad ; \quad \text{SELL: } R = \frac{\text{CE} - \text{exit\_price}}{R_{\text{dist}}}$$
- Kiểm soát ngẫu nhiên Monte Carlo C4(c): Với mỗi lệnh thật (`ENTERED`), tạo cặp mô phỏng đối xứng BUY và SELL tại cùng thời điểm vào lệnh `t_fill`, cùng giá vào `entry_exec = CE`, cùng khoảng cách dừng lỗ $d = R_{\text{dist}}$ ($\text{SL}_{\text{BUY}} = \text{CE} - d, \text{TP}_{\text{BUY}} = \text{CE} + 2d$; $\text{SL}_{\text{SELL}} = \text{CE} + d, \text{TP}_{\text{SELL}} = \text{CE} - 2d$), cùng quy tắc xét nến khớp và thoát lệnh trên M1. Chạy 1.000 hoán vị ngẫu nhiên với `seed = 42`.

## 10. Kiểm tra theo thành phần

Mỗi thành phần (dựng H4/M15/M5, bias H4, pool/sweep M15, FVG M5, setup M5, mô phỏng Limit) qua 4 kiểm tra: bất biến tiền tố (prefix invariance), ca tính tay, thống kê tần suất theo năm (không nới tham số), kiểm tra trực quan. Thêm:

1. Unit test hình học: FVG, CE, sweep, cực trị M1 trên $[s_{\text{open}}, t_{\text{close}}(c5))$.
2. Prefix invariance có ca **cắt giữa nến M15** (phút thứ 5 và 10): setup, CE, SL và quyết định đặt Limit phải khớp 100% so với chạy toàn bộ dữ liệu.
3. Synthetic leak test (chèn dữ liệu tương lai vào nến chưa đóng, kết quả không được đổi).
4. State machine determinism: chạy lại cùng dữ liệu cho cùng log trạng thái.
5. Căn chỉnh nến H4/M15/M5 với H1 quanh các tuần chuyển DST.

## 11. Quy trình và điều kiện dừng trước

1. Commit đặc tả, tag `stt9-v0.1-frozen`.
2. Mã hóa mô-đun, qua các kiểm tra mục 10.
3. Duyệt mắt 30–50 lệnh trên biểu đồ với checklist kiểm toán tự động (như v1.7 của STT 8), ẩn hoàn toàn tổng P&L.
4. Chạy **đếm phễu độc lập, chưa xem P&L**, chỉ trên Development, báo cáo theo năm:
   `N_sweep (đúng hướng bias) → N_setup → các nhãn thác nước → N_placed → ENTERED / EXPIRED_LIMIT / CANCEL_BIAS / CANCEL_SL / CE_REACHED`
5. **Dừng trước:** nếu tỷ lệ `INVALID_RDIST > 15%` (so với số tín hiệu đến được bước tính hình học, tức bước 3 của thác nước Mục 7) **hoặc** `ENTERED < 800` → tuyên bố STT 9 không khả thi về cỡ mẫu, bác bỏ, **không nới tham số**.
6. Nếu qua: chạy P&L Development đúng một lần.

## 12. Hạn chế đã biết

- `swap = 0` (lạc quan). Dữ liệu Bid, Ask suy ra từ `spread_year` (trung vị theo năm).
- Spread trung vị theo năm không phản ánh spread giãn lúc tin tức hoặc sát giờ nghỉ.
- Không tách được đóng góp từng thành phần so với STT 8 (mục 0).
- **Điều kiện FVG M5 lỏng hơn C9.2 của STT 8:** Điều kiện `fvg.time_available > t_close(s)` chỉ yêu cầu nến thứ ba ($i$) của FVG M5 đóng cửa sau khi nến sweep M15 `s` đóng cửa. Vì nến M15 bằng 3 nến M5, khi FVG M5 hoàn tất ở nến M5 đầu tiên hoặc thứ hai ngay sau `t_close(s)`, nến thứ nhất ($i-2$) và/hoặc nến thứ hai ($i-1$, nến xung lực) của FVG M5 có thể nằm bên trong thời gian của chính nến M15 `s`.
- **CE có thể xa giá hiện tại và `CE_REACHED` được tính sau `N_placed`:** Vì FVG M5 có hạn tuổi 288 nến M5 (24 giờ), mức CE của FVG được chọn có thể nằm cách xa giá đóng cửa hiện tại của `c5` (dẫn đến lệnh chờ hết hạn `EXPIRED_LIMIT`), hoặc ngược lại giá tại `t_close(c5)` đã vượt qua mức CE theo chiều khớp. Trong phễu thống kê, tín hiệu vượt qua bước `INVALID_RDIST` được tính vào `N_placed`, sau đó nếu vi phạm điều kiện giá tại `t_close(c5)` thì chuyển ngay sang trạng thái kết thúc `CE_REACHED` (tách biệt với các lệnh chờ thực sự trên sổ lệnh).
- **Lý chứng không áp sàn `0,5 × ATR(H1)` cho `R_dist`:** Trong `SMC_SPEC.md` §7.2 (thiết kế cho khung H1), sàn `0,5 × ATR(H1, 14)` được đặt cho lệnh vào Market trên nến H1 với SL đặt qua cụm nến H1. Sang STT 9, tín hiệu vào lệnh bằng Limit tại điểm hồi quy 50% (`CE`) của FVG M5 và cấu trúc xác nhận trên M5 nhằm mục đích cốt lõi là thu hẹp khoảng cách dừng lỗ $R_{\text{dist}}$ để mục tiêu $2R$ khả thi trong phiên. Việc áp sàn `0,5 × ATR(H1)` của khung H1 lên khung M5 sẽ mâu thuẫn trực tiếp với thiết kế thu hẹp $R_{\text{dist}}$ tại M5. Do đó, STT 9 giữ nguyên sàn chi phí tuyệt đối $R_{\text{dist}} \ge 12{,}5 \times \text{friction\_year}(t_{\text{signal}})$ (bảo đảm chi phí ma sát $\le 0{,}08R$ đúng chuẩn `SMC_SPEC.md` §7.2) và không áp sàn `0,5 × ATR(H1)`.

## 13. Làm rõ trước Bước 3.1 (v0.1.2)

- **Nến thưa và nến vắt giờ nghỉ không bị loại:** Mọi nến H4, M15, M5 có `n_m1 > 0` đều nằm trong chuỗi dùng để tính swing, cấu trúc, ATR, pool, sweep và FVG (`drop_sparse = False`). Các cờ `is_sparse`, `spans_break`, `spans_weekend` chỉ là metadata kiểm toán, không lọc tín hiệu.
- **Phạm vi của `spans_gap`:** `spans_gap` (định nghĩa bộ 3 nến `[i-2, i-1, i]` theo `SMC_SPEC.md` §4.1) chỉ dùng tại điều kiện FVG M5 (Mục 5.2). Đính chính câu chữ Mục 1: giờ nghỉ 17:00–18:00 NY trùng ranh giới nến M5/M15 nên tạo khoảng trống thời gian và sinh `spans_gap`; trên H4, nến 20:00 UTC chứa giờ nghỉ bên trong nên mang `spans_break` (và thường `is_sparse`, ~180/240 nến M1) chứ không mang `spans_gap`.
- **Hạn chế ghi nhận:** Nến H4 20:00 UTC thứ Sáu và Chủ Nhật chỉ có khoảng 1–2 giờ dữ liệu nhưng vẫn tham gia tính swing H4 như nến đủ; đây là lựa chọn có chủ đích, không phải lỗi.
- Không thay đổi tham số, ngưỡng hay quy tắc giao dịch nào.

## 14. Làm rõ trước Bước 3.2 — Pool & Sweep M15 (v0.1.3)

Nguyên tắc: định nghĩa pool/sweep kế thừa SMC_SPEC.md với mọi tham chiếu khung H1 thay bằng M15; khi SMC_SPEC im lặng thì theo code STT 8 (liquidity.py, signals.py). Chốt trước khi chạy bất kỳ phép đếm pool/sweep nào.

1. **Dung sai EQH/EQL:** $|Price_1 - Price_2| \le 0{,}08 \times \text{ATR}(14, \text{M15})_{[j_2]}$, với ATR tính trên chuỗi M15 (drop_sparse = False), lấy tại nến swing 2 ($j_2$), đã đóng trước thời điểm xác nhận $j_2 + k$.
2. **Khoảng cách EQH/EQL:** $j_2 - j_1 \le 96$ hàng nến M15 (thay $M = 24$ nến H1).
3. **PDH/PDL ngày đóng sớm:** kế thừa SMC_SPEC.md dòng 263–264 và liquidity.py: `time_available` = giờ đóng nến M15 cuối cùng của phiên (last_bar_time + 15 phút), `bar_index_avail` = chỉ số nến đó; mức được nhận biết khi nến đầu tiên của phiên kế tiếp xuất hiện. Không có nến nào trong khoảng đóng cửa nên không quyết định nào bị ảnh hưởng.
4. **Vùng Á thiếu dữ liệu:** không đặt ngưỡng số nến tối thiểu; chỉ cần ít nhất 1 nến M15 trong [00:00, 07:00) UTC. Số nến M15 của mỗi phiên Á được lưu làm metadata (n_bars_asia), không dùng lọc.
5. **Kết thúc phiên Á khi thiếu nến 06:45 UTC:** cùng quy tắc mục 3 — `time_available` = giờ đóng nến cuối cùng trong [00:00, 07:00) UTC, `bar_index_avail` = chỉ số nến đó, được nhận biết khi xuất hiện nến có time_utc ≥ 07:00 UTC.
6. **Hạn pool:** mọi loại pool (swing M15, EQH/EQL, PDH/PDL, biên Á) hết hạn theo SMC_SPEC dòng 291–296 với $M = 96$ hàng M15 đếm từ `bar_index_avail`.
7. **DROP_CONFLICT_SWEEP:** chỉ áp dụng khi nến `s` sinh sự kiện SWEPT ở CẢ HAI phía. Nếu một phía SWEPT và phía kia BROKEN, giữ sweep ở phía SWEPT (kế thừa signals.py STT 8).
8. **Giá tham chiếu khi gộp pool cùng hướng tại `s`:** lưu cả hai trường metadata `sweep_extreme` (High[s] cho High pool / Low[s] cho Low pool) và `pool_level_extreme` (max pool.price đối với High / min pool.price đối với Low). Không trường nào dùng để tính SL (SL theo Mục 6).
9. **Ghi nhận:** STT 8 có khác biệt giữa signals.py (giá tham chiếu = cực trị nến) và PROTOCOL.md dòng 139 (= mức pool) cho trường metadata này; không ảnh hưởng SL/P&L STT 8, không sửa.
- Không thay đổi tham số, ngưỡng hay quy tắc giao dịch nào.



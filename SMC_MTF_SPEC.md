# SMC_MTF_SPEC.md — Đặc tả Kỹ thuật Hệ thống SMC Đa Khung Thời Gian Bốn Tầng (Top-Down MTF)

**Phiên bản: BẢN NHÁP ĐẶC TẢ ĐẦU TIÊN (STT 9 — Nhánh `stt9-topdown`)**  
**Ngày khởi tạo: 2026-10-23**  
**Trạng thái: BẢN NHÁP ĐÓNG BĂNG ĐỊNH NGHĨA — CHỜ ĐẾM PHỄU TẦN SUẤT**  

---

## 1. Bối cảnh & Mục tiêu Kiến trúc

### 1.1. Bài học xương máu từ STT 8 (SMC Sweep H1 Đơn Khung)
Thử nghiệm STT 8 (`b72ac84`, tag `prereg-smc-v1.7`) chạy P&L chính thức ngày 23/10/2026 trên lớp Development (2018–2025) đã thất bại toàn bộ 0/5 điều kiện PASS (Kỳ vọng: $-0,0171$R, PF: $0,9526$, Monte Carlo $p = 0,4496$). Phân tích bóc tách khoa học chỉ ra 3 nguyên nhân cốt tử:
1. **Mục tiêu TP 2R bị vô hiệu hóa:** Chỉ có $5,49\%$ số lệnh (41/747 lệnh) chạm tới TP 2R trong vòng 24 giờ trên khung H1. Ngược lại, $68,14\%$ số lệnh rơi vào thoát theo thời gian (`TIME_EXIT`), biến hệ thống thành một mô hình nắm giữ trôi nổi thụ động thay vì khai thác lợi thế R:R.
2. **Nhiễu cấu trúc & Thiếu định hướng vĩ mô (Macro Bias):** Việc tìm kiếm tín hiệu thuần túy trên H1 dẫn tới giao dịch ngược xu hướng chủ đạo. Chênh lệch P&L giữa BUY ($+0,0454$R) và SELL ($-0,0860$R) phản chiếu chính xác độ trôi dạt tăng giá của Vàng thay vì alpha thực chất.
3. **Kích thước $R_{dist}$ quá rộng trên H1:** $R_{dist}$ trung bình từ $6 - 15$ USD khiến mức dừng lỗ quá xa, không thể tận dụng được sự co cụm biến động (volatility compression) và điểm vào lệnh tinh chỉnh ở khung thời gian nhỏ.

### 1.2. Triết lý Thiết kế Hệ thống Bốn Tầng (Top-Down MTF)
Hệ thống STT 9 được thiết kế dựa trên nguyên lý dòng chảy thanh khoản từ khung lớn xuống khung nhỏ (Fractal Market Structure):
- **Tầng 1 (H4) — Định vị Vĩ mô (Macro Bias & Major Structure):** Xác định xu hướng chủ đạo và các vùng thanh khoản cực biên (Extreme Liquidity / Protected Swings).
- **Tầng 2 (H1) — Vùng Tương tác & Khóa Mục tiêu (Key Liquidity & Setup Zones):** Nhận diện điểm chạm/quét thanh khoản (Sweeps / EQH / EQL / FVG) thuận theo xu hướng H4.
- **Tầng 3 (M15) — Xác nhận Chuyển dịch Cấu trúc (Market Structure Shift - MSS):** Kiểm chứng lực hấp thụ của dòng tiền thông minh thông qua BOS/ChOCH trên M15 trong một cửa sổ thời gian giới hạn nghiêm ngặt.
- **Tầng 4 (M5) — Kích hoạt & Tối ưu hóa Thực thi (Execution Trigger & Tight R_dist):** Khớp lệnh tại vùng mất cân bằng nhỏ (M5 FVG) nhằm giảm thiểu $R_{dist}$, tăng xác suất chạm mục tiêu R:R mục tiêu trong phiên.

```
       [Tầng 1: H4]  ---> Xu hướng vĩ mô & Biên độ chính (Macro Bias)
            │
            ▼
       [Tầng 2: H1]  ---> Quét thanh khoản / Chạm FVG quan trọng (Setup Zone)
            │
            ▼
       [Tầng 3: M15] ---> Xác nhận dịch chuyển cấu trúc MSS (Tối đa 16 nến M15)
            │
            ▼
       [Tầng 4: M5]  ---> Kích hoạt lệnh tại FVG M5 (Tối đa 12 nến M5, Tight SL)
```

---

## 2. Quy tắc Dựng Nến từ M1 (`resample_m1`) & Toàn Vẹn Dữ Liệu

Mọi chuỗi nến đa khung thời gian (H4, H1, M15, M5) BẮT BUỘC phải được tổng hợp từ nguồn sự thật duy nhất (Single Source of Truth): dữ liệu nến 1 phút **M1 UTC sạch** (`data/clean/GOLD_M1_utc`) theo múi giờ chuẩn `Europe/Nicosia` (Data v2, tuân thủ EU DST) trong `data/meta.duckdb`.

### 2.1. Lưới Thời Gian Cố Định (Fixed UTC Grid)
Nến được nhóm theo các mốc tròn thời gian UTC:
- **H4:** Lưới 4 giờ: `00:00`, `04:00`, `08:00`, `12:00`, `16:00`, `20:00` UTC.
- **H1:** Lưới 1 giờ: `00:00`, `01:00`, `02:00`, ..., `23:00` UTC.
- **M15:** Lưới 15 phút: Phút `:00`, `:15`, `:30`, `:45` của mỗi giờ UTC.
- **M5:** Lưới 5 phút: Phút `:00`, `:05`, `:10`, ..., `:55` của mỗi giờ UTC.

### 2.2. Nhãn Nến & Nguyên Tắc Chống Look-Ahead Tuyệt Đối
1. **Nhãn thời gian nến (`time_utc`):** Là thời điểm **MỞ** nến theo chuẩn UTC naive.
   - *Ví dụ:* Nến M15 nhãn `08:15:00` mở lúc `08:15:00` và chứa các nến M1 từ `08:15:00` đến `08:29:00`.
   - *Ví dụ:* Nến H4 nhãn `08:00:00` mở lúc `08:00:00` và chứa các nến M1 từ `08:00:00` đến `11:59:00`.
2. **Thời điểm khả dụng (`time_available`):** Là thời điểm **ĐÓNG CỬA HOÀN TẤT** của nến:
   $$\text{time\_available} = \text{open\_time} + \text{bar\_duration}$$
   - M5: $+5$ phút; M15: $+15$ phút; H1: $+1$ giờ; H4: $+4$ giờ.
3. **Bất biến thời gian thực:** Tại bất kỳ thời điểm mô phỏng $t$, một nến cấp cao chỉ được phép xuất hiện trong bộ nhớ tính toán khi và chỉ khi:
   $$t \ge \text{time\_available}$$
   Nến chưa đóng tuyệt đối không được phát tín hiệu hoặc tham gia vào logic cấu trúc.

### 2.3. Quy tắc Đủ Dữ Liệu & Đánh Dấu Chất Lượng Nến
Số lượng nến M1 danh định (lý thuyết) trong một nến:
- $N_{\text{nominal}}(M5) = 5$
- $N_{\text{nominal}}(M15) = 15$
- $N_{\text{nominal}}(H1) = 60$
- $N_{\text{nominal}}(H4) = 240$

**Quy tắc xử lý nến thực tế:**
1. **Nến rỗng:** Nếu trong khoảng thời gian $[t_{\text{open}}, t_{\text{open}} + \text{duration})$ không có nến M1 nào diễn ra (thị trường đóng cửa cuối tuần, nghỉ lễ trọn vẹn), **tuyệt đối KHÔNG sinh nến ma (No synthetic bars)**. Nến đó không tồn tại trong bảng.
2. **Cờ nến thưa (`is_sparse`):**
   - Đánh dấu `is_sparse = True` nếu:
     $$\frac{n\_m1}{N_{\text{nominal}}} < 0{,}80$$
     (Trừ các nến biên phiên có giờ nghỉ theo lịch danh định).
3. **Cờ giờ nghỉ hàng ngày (`spans_break`):**
   - Đánh dấu `spans_break = True` nếu nến giao thoa với khung bảo trì 17:00–18:00 New York (tương ứng 21:00–22:00 UTC mùa hè hoặc 22:00–23:00 UTC mùa đông).
4. **Cờ vắt cuối tuần (`spans_weekend`):**
   - Đánh dấu `spans_weekend = True` nếu nến mở vào Thứ Sáu nhưng đóng cửa sau giờ đóng cửa tuần hoặc bắt đầu ngay lúc mở phiên Chủ Nhật.

### 2.4. Công thức Tổng Hợp Giá OHLCV
Với tập hợp các nến M1 hợp lệ $m \in \{1, \dots, n\_m1\}$ thuộc khung thời gian:
- $\text{Open} = \text{Open}(m_1)$ (giá mở nến M1 đầu tiên).
- $\text{High} = \max_{m} \text{High}(m)$.
- $\text{Low} = \min_{m} \text{Low}(m)$.
- $\text{Close} = \text{Close}(m_{\text{last}})$ (giá đóng nến M1 cuối cùng).
- $\text{Volume} = \sum_{m} \text{Volume}(m)$.
- $\text{Spread} = \text{Median}_{m} \text{Spread}(m)$.

---

## 3. Đặc Tả Bốn Tầng & Chuỗi Logic Phễu (Top-Down Flow)

### 3.1. Tầng 1: Cấu Trúc Vĩ Mô & Định Hướng Xu Hướng (H4 Macro Bias)
- **Chuỗi dữ liệu:** Nến H4 tổng hợp từ M1.
- **Biến động:** $ATR(H4, 14)$ tính theo chuẩn Wilder không look-ahead.
- **Tham số cấu trúc:**
  - $k_{H4} = 3$ (Số nến lân cận mỗi bên để xác nhận đỉnh/đáy swing H4).
  - $M_{H4} = 24$ nến H4 (Thời hạn hiệu lực của Swing Pool H4 = 96 giờ giao dịch = 4 ngày).
- **Trạng thái Xu hướng (H4 Bias State):**
  - Trạng thái Bias được cập nhật tức thời khi một sự kiện cấu trúc H4 hoàn tất:
    * `BIAS_BULLISH`: Khi nến H4 gần nhất đóng cửa tạo `BULLISH_BOS`, `BULLISH_CHOCH`, hoặc `BULLISH_INIT_BREAK`.
    * `BIAS_BEARISH`: Khi nến H4 gần nhất đóng cửa tạo `BEARISH_BOS`, `BEARISH_CHOCH`, hoặc `BEARISH_INIT_BREAK`.
  - **Quy tắc Sweep Đỉnh/Đáy H4 (Counter-trend Reversal Setup):**
    Nếu giá quét qua một Swing High H4 đang hoạt động nhưng đóng cửa bên dưới đỉnh đó (Sweep High), hệ thống chuyển sang trạng thái cảnh báo đảo chiều giảm `BIAS_BEARISH_SWEEP`. Ngược lại với Sweep Low chuyển sang `BIAS_BULLISH_SWEEP`.

### 3.2. Tầng 2: Vùng Thanh Khoản & Tương Tác Cấu Trúc (H1 Setup Zones)
- **Chuỗi dữ liệu:** Nến H1 tổng hợp từ M1 (khớp 100% với `h1_utc`).
- **Biến động:** $ATR(H1, 14)$ chuẩn Wilder.
- **Tham số cấu trúc:**
  - $k_{H1} = 3$.
  - $\gamma_{H1} = 0,5$ (Bộ lọc ngưỡng tối thiểu FVG H1: Gap $\ge 0,5 \times ATR_{H1}$).
  - $M_{H1} = 24$ nến H1 (Thời hạn pool thanh khoản H1 = 24 giờ).
- **Điều kiện Kích hoạt Vùng (H1 Zone Touch/Sweep):**
  - Tại nến H1 đóng cửa $t_{H1}$, xảy ra một trong hai điều kiện phù hợp với H4 Bias:
    1. **Sweep thanh khoản H1:** Giá quét qua một Pool thanh khoản H1 hợp lệ (Swing H1, EQH/EQL, PDH/PDL, Asian High/Low).
    2. **Kiểm định FVG H1 (FVG Tap):** Giá hồi quy (retest) vào vùng FVG H1 còn hiệu lực (`ACTIVE`).
  - *Ràng buộc chiều:* Chỉ xét Sweep đáy hoặc Tap Bullish FVG khi H4 là `BULLISH`; chỉ xét Sweep đỉnh hoặc Tap Bearish FVG khi H4 là `BEARISH`.

### 3.3. Tầng 3: Xác Nhận Dịch Chuyển Cấu Trúc (M15 MSS Confirmation)
- **Chuỗi dữ liệu:** Nến M15 tổng hợp từ M1.
- **Tham số cấu trúc:**
  - $k_{M15} = 3$.
  - $\gamma_{M15} = 0,5$.
- **Cửa sổ Xác nhận Khóa Cứng (M15 Time Window):**
  - Ngay khi Tầng 2 kích hoạt tại thời điểm $T_{\text{zone}}$, một cửa sổ theo dõi M15 mở ra.
  - **Giới hạn tối đa: Đúng 16 nến M15** (chính xác bằng 4 giờ = thời lượng 1 nến H4).
  - Trong vòng 16 nến M15:
    * Đối với tín hiệu BUY: Cần xuất hiện một nến M15 đóng cửa vượt qua Swing High gần nhất của M15 (`BULLISH_CHOCH` hoặc `BULLISH_BOS` trên M15) kèm theo sự xuất hiện của một Bullish FVG trên M15.
    * Đối với tín hiệu SELL: Cần xuất hiện một nến M15 đóng cửa phá xuống dưới Swing Low gần nhất của M15 (`BEARISH_CHOCH` hoặc `BEARISH_BOS` trên M15) kèm theo sự xuất hiện của một Bearish FVG trên M15.
  - **Hủy bỏ (M15 Timeout):** Nếu sau 16 nến M15 kể từ $T_{\text{zone}}$ mà không có xác nhận MSS hợp lệ, chuỗi tín hiệu lập tức bị **HỦY BỎ VÔ ĐIỀU KIỆN (`DROP_M15_TIMEOUT`)**.

### 3.4. Tầng 4: Kích Hoạt Lệnh Tối Ưu (M5 Execution Trigger)
- **Chuỗi dữ liệu:** Nến M5 tổng hợp từ M1.
- **Tham số cấu trúc:**
  - $k_{M5} = 3$.
  - $\gamma_{M5} = 0,5$.
- **Cửa sổ Vào Lệnh Khóa Cứng (M5 Entry Window):**
  - Ngay khi M15 xác nhận MSS tại nến $c_{M15}$, một cửa sổ vào lệnh M5 mở ra.
  - **Giới hạn tối đa: Đúng 12 nến M5** (chính xác bằng 60 phút = thời lượng 1 nến H1).
  - Điều kiện kích hoạt: Giá nến M5 chạm vào vùng FVG M5 mới hình thành từ pha bứt phá của MSS, hoặc nến M5 đóng cửa xác nhận nến xung lực cùng chiều.
  - **Thời điểm khớp lệnh:** Khớp tại giá **Open của nến M1 đầu tiên** ngay sau thời điểm nến M5 kích hoạt đóng cửa:
    $$Entry_{\text{exec}} = Open_{M1} + Spread + Slip \quad (\text{với BUY})$$
    $$Entry_{\text{exec}} = Open_{M1} - Slip \quad (\text{với SELL})$$
  - **Hủy bỏ (M5 Timeout):** Nếu sau 12 nến M5 mà không có điểm vào lệnh hợp lệ, chuỗi tín hiệu bị **HỦY BỎ VÔ ĐIỀU KIỆN (`DROP_M5_TIMEOUT`)**.

---

## 4. Quy Tắc Thoát Lệnh (Exit Protocol) & Quản Lý Vị Thế

### 4.1. Mức Cắt Lỗ Vật Lý (Stop Loss - SL)
- **Điểm đặt SL cơ sở ($SL_{\text{raw}}$):**
  - Lệnh BUY: Đặt tại mức Low thấp nhất của chuỗi nến kích hoạt M5 (hoặc Swing Low M5 gần nhất).
  - Lệnh SELL: Đặt tại mức High cao nhất của chuỗi nến kích hoạt M5 (hoặc Swing High M5 gần nhất).
- **Khoảng cách dừng lỗ cơ sở:**
  $$R_{\text{dist}} = |Entry_{\text{exec}} - SL_{\text{raw}}|$$
- **Bộ lọc sàn chi phí (Cost Floor Filter):**
  - Để tránh các lệnh có khoảng cách dừng lỗ quá hẹp bị nuốt chửng bởi chi phí giao dịch, $R_{\text{dist}}$ bắt buộc phải thỏa mãn:
    $$R_{\text{dist}} \ge c_{\text{floor}} \times \text{friction}_{\text{year}}$$
    với $\text{friction}_{\text{year}} = \text{spread}_{\text{median}} \times 1{,}25 + 2 \times \text{slip}$. (Tham số $c_{\text{floor}}$ là một trong 3 núm được phép chốt trước P&L).

### 4.2. Mức Chốt Lời (Take Profit - TP)
- Tỷ lệ Risk/Reward đăng ký cố định:
  - **PRIMARY:** $TP = Entry_{\text{exec}} \pm 2 \cdot R_{\text{dist}}$ (Tỷ lệ R:R = 1:2).
  - **EXPLORATORY:** $TP = Entry_{\text{exec}} \pm 1{,}5 \cdot R_{\text{dist}}$ (Tỷ lệ R:R = 1:1,5).
- Do $R_{\text{dist}}$ ở khung M5 được co hẹp đáng kể ($R_{\text{dist}} \approx 1{,}5 - 4$ USD thay vì $6 - 15$ USD trên H1), mục tiêu $2 R_{\text{dist}}$ nằm hoàn toàn trong tầm với của biên độ dao động trung bình trong phiên (Intraday ATR), triệt tiêu hoàn toàn nghịch lý TP 2R không bao giờ chạm của STT 8.

### 4.3. Thời Gian Giữ Lệnh Tối Đa (Holding Period & Time Exit)
- Thay vì giữ 24 giờ như khung H1, các lệnh kích hoạt trên M5 được giới hạn thời gian giữ tối đa:
  $$\text{Max Holding Duration} = 4 \text{ giờ (240 phút = 48 nến M5)}$$
- Khi vị thế bước sang phút thứ 240 mà chưa chạm SL hay TP, vị thế sẽ được đóng tại giá Open của nến M1 kế tiếp với lý do `TIME_EXIT`.

### 4.4. Thứ Tự Ưu Tiên Thoát Lệnh Vật Lý Trên Từng Nến M1
Để đảm bảo mô phỏng khớp lệnh thực tế và không thiên vị:
$$\text{SL\_GAP} > \text{SL} / \text{TP} > \text{TIME\_EXIT} > \text{DATA\_END}$$
1. **`SL_GAP`:** Giá Open nến M1 nhảy gap vượt qua mức SL $\to$ Thoát tại Open M1.
2. **`SL` / `TP`:** Kiểm tra giá High/Low nội nến M1. Nếu chạm cả hai trong cùng 1 nến phút $\to$ Luôn xử thua (`SL`).
3. **`TIME_EXIT`:** Khi chạm mốc 4 giờ nắm giữ, nếu nến không bị gap qua SL, đóng tại Open nến phút thứ 241.
4. **`DATA_END`:** Nếu vị thế còn mở tại nến cuối cùng của tập dữ liệu (ví dụ 2025-06-30 23:59 UTC), buộc đóng tại giá Close nến cuối.

---

## 5. Quy Tắc Kiểm Soát Ngẫu Nhiên (Random Control / Monte Carlo - C5)

Áp dụng chuẩn giao thức C4(c) từ PROTOCOL.md mở rộng cho hệ thống MTF:
1. **Thiết lập mô phỏng song sinh:** Với mỗi lệnh thật được khớp tại thời điểm $t$, một cặp lệnh giả định (cùng $Entry$, cùng độ lệch dừng lỗ $d = |Entry - SL|$, cùng mục tiêu $2R$, cùng chi phí giao dịch) được tính toán song song cho cả hai chiều BUY và SELL.
2. **Quy trình hoán vị Monte Carlo:**
   - Thực hiện $1.000$ lần mô phỏng ngẫu nhiên.
   - Mỗi lần mô phỏng, mỗi lệnh được rút ngẫu nhiên chiều BUY hoặc SELL với xác suất $p = 0,5$.
   - Sử dụng vector hóa toàn phần với seed cố định (`seed = 42`).
   - Thống kê kiểm định: Kỳ vọng bình quân ròng ($E$).
3. **Ngưỡng kiểm soát FWER với $N_{\text{trials}} = 3$:**
   Do STT 8 đã hoàn tất và kết luận FAIL trên Development, số thử nghiệm tích lũy chính thức tăng lên $N_{\text{trials}} = 3$. Ngưỡng đánh giá cho STT 9 được chốt cứng:
   $$p_{\text{threshold}} = \frac{0,05}{3} \approx 0,0167$$
   Hệ thống chỉ đạt tiêu chí C5 nếu $p$-value $\le 0,0167$ (tức số lần mô phỏng ngẫu nhiên vượt lệnh thật $\le 16$ trên 1.000 lần).

---

## 6. Kỷ Luật Nghiên Cứu: Cam Kết Đóng Băng & Ba Núm Tinh Chỉnh Duy Nhất

Để ngăn chặn tuyệt đối tình trạng rò rỉ dữ liệu (data snooping) và overfitting sau khi nhìn thấy kết quả:

### 6.1. Ba Núm Được Phép Chỉnh Duy Nhất Sau Khi Đếm Phễu (Three Adjustable Knobs)
Chỉ có **DUY NHẤT 3 THAM SỐ VĨ MÔ** sau đây được phép cân chỉnh dựa trên số lượng lệnh thực nghiệm sau khi chạy bộ đếm phễu (Signal Funnel Counter) trên lớp Development:
1. **Ngưỡng cỡ mẫu tối thiểu ($N_{\text{threshold}}$):**
   - Mặc định: $N \ge 800$ lệnh.
   - Trường hợp phễu lọc 4 tầng quá chặt chẽ nhưng tạo ra các cụm tín hiệu có độ tập trung cao, ngưỡng có thể được chốt ở mức $N \ge 400$ hoặc $N \ge 500$ lệnh TRƯỚC KHI chạy P&L.
2. **Điều kiện ổn định thời gian (Stability Criterion - C4):**
   - Lựa chọn giữa: (a) Kỳ vọng dương ở $\ge 5/8$ năm lịch; hoặc (b) Kỳ vọng dương ở $\ge 11/15$ kỳ nửa năm (Half-year periods: 2018H1 → 2025H1).
3. **Hệ số sàn chi phí ($c_{\text{floor}}$):**
   - Ngưỡng lọc $R_{\text{dist}} \ge c_{\text{floor}} \times \text{friction}_{\text{year}}$ với $c_{\text{floor}} \in [10, 15]$ nhằm loại bỏ các lệnh có SL phi thực tế.

### 6.2. Các Thành Phần BỊ KHÓA CỨNG (FROZEN — ZERO TỰ DO)
Mọi quy tắc, định nghĩa và tham số sau đây **ĐÃ ĐƯỢC ĐÓNG BĂNG VĨNH VIỄN TẠI BẢN ĐẶC TẢ NÀY VÀ TUYỆT ĐỐI KHÔNG ĐƯỢC THAY ĐỔI ĐỂ CỐ TÌNH TĂNG SỐ LƯỢNG LỆNH**:
- Tham số Swing lân cận: $k_{H4} = 3$, $k_{H1} = 3$, $k_{M15} = 3$, $k_{M5} = 3$.
- Hệ số ngưỡng FVG: $\gamma_{H4} = 0,5$, $\gamma_{H1} = 0,5$, $\gamma_{M15} = 0,5$, $\gamma_{M5} = 0,5$.
- Hạn tuổi tối đa của Pool thanh khoản: $M = 24$ nến của khung thời gian tương ứng.
- Cửa sổ xác nhận chuyển dịch M15: **Chính xác 16 nến M15** (không nới lên 20 hay 24 nến).
- Cửa sổ kích hoạt lệnh M5: **Chính xác 12 nến M5** (không nới lên 15 hay 18 nến).
- Thời gian giữ lệnh tối đa: **Chính xác 4 giờ (48 nến M5)**.
- Mô hình chi phí: Median spread $\times 1,25$ + 5 points slip.
- Không cherry-picking, không bổ sung thêm bất kỳ bộ lọc phụ trợ nào ngoài 4 tầng đã định nghĩa.

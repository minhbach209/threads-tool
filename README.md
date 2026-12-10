# Tool Thread Video (9:16 Auto Video Generator)

> Mã nguồn mở miễn phí • Tác giả: **[@minhbach209](https://github.com/minhbach209)**

App tự động biến **link bài Thread hot** (Meta Threads, Reddit, dễ mở rộng thêm nền tảng khác) thành **video dọc 9:16 (1080x1920)** cho TikTok / Reels / YouTube Shorts:
1. Tự lấy nội dung bài viết, ảnh gốc đính kèm, các bình luận hot nhiều lượt thích nhất và chuỗi trả lời bình luận.
2. Cho phép chỉnh sửa trực tiếp chữ trên card, lời AI sẽ đọc riêng (tự dịch teencode), quét chữ trong ảnh (OCR), tag Cre, Logo & Outro.
3. Lồng tiếng Việt AI miễn phí (`Edge-TTS` + tự dự phòng sang `gTTS`), tuỳ chỉnh tốc độ theo `%` tự do.
4. Ghép lên video nền (gameplay / lofi / aesthetic) trong `backgrounds/`, phụ đề và nhạc nền trong `music/` với chế độ chống lag.

## Cài đặt 1-Click (Cho người mới / lười cài)

1. Tải mã nguồn về máy, bấm đúp **`setup.bat`** *(hoặc bấm thẳng **`app.bat`**)* — script sẽ tự động cài Python 3.12 (nếu chưa có), tạo `.venv`, cài toàn bộ thư viện + FFmpeg tích hợp sẵn.
2. Mở **`app.bat`** để dùng giao diện **Thread Video Studio** trên màn hình.

## Cách sử dụng nhanh

### Cách 1: Giao diện App trực quan trên màn hình (Khuyên dùng để chỉnh sửa)
1. Click đúp **`app.bat`** — app **Thread Video Studio** sẽ tự mở lên màn hình.
2. Dán link bài Thread vào thanh trên cùng và bấm **Lấy bài & Bình luận**.
3. Chỉnh sửa lại chữ bài viết, tick chọn ảnh muốn giữ, bật/tắt/sắp xếp/sửa các bình luận hot, chọn giọng đọc Nam/Nữ, video nền, nhạc nền.
4. Bấm **🎬 Tạo Video 9:16** và xem trước video ngay trong app!

### Cách 2: Chạy hàng loạt 1-Click từ danh sách link (CLI)
1. **(Tuỳ chọn)** Bỏ vài video nền dọc hoặc ngang (`.mp4`, `.mov`) vào thư mục `backgrounds/`. Nếu để trống, app tự tạo nền tối tối giản.
2. **(Tuỳ chọn)** Bỏ nhạc nền nhẹ (`.mp3`) vào thư mục `music/`.
3. Dán danh sách link bài Thread vào file `links.txt` (mỗi dòng 1 link).
4. Click đúp **`run.bat`** (hoặc chạy `.venv\Scripts\python.exe main.py`).
5. Video `.mp4` thành phẩm sẽ tự động xuất ra trong thư mục `output/`.

## Các lệnh CLI hữu ích

```powershell
# Chạy hàng loạt từ links.txt
.\.venv\Scripts\python.exe main.py

# Chạy 1 hoặc nhiều link trực tiếp
.\.venv\Scripts\python.exe main.py "https://www.threads.net/@user/post/CODE"

# Chỉ lấy dữ liệu + ảnh + comment ra JSON để kiểm tra (chưa render video)
.\.venv\Scripts\python.exe main.py --dry-run "https://www.threads.net/@user/post/CODE"

# Mở Chrome để đăng nhập Threads 1 lần (lưu phiên nếu bài viết cần login để xem hết bình luận)
.\.venv\Scripts\python.exe main.py --login
```

## Tuỳ chỉnh trong `config.yaml`

- `video.theme`: `"dark"` hoặc `"light"`
- `video.include_subtitles`: `true` / `false`
- `tts.post_voice` & `tts.comment_voice`: đổi giọng đọc Nam/Nữ (`vi-VN-NamMinhNeural`, `vi-VN-HoaiMyNeural`)
- `scraper.max_comments`: số bình luận hot tối đa cho mỗi video
- Preview -
<img width="1351" height="701" alt="image" src="https://github.com/user-attachments/assets/77c4048f-f27a-4a82-999b-8c1d61fbfbc4" />

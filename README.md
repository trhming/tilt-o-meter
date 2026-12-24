# Behavioral Tilt-O-Meter

Ứng dụng đo thay đổi tư thế và chuyển động so với lúc bạn ngồi bình thường. Điểm Tilt 0–100 là dấu hiệu để tự nhắc nghỉ, không xác nhận cảm xúc hay nguyên nhân của chuyển động. Hình ảnh được xử lý trên máy.

## Thử trong một phút

1. Mở launcher bên dưới, để khuôn mặt và hai mắt nhìn rõ trong khung.
2. Ngồi bình thường khoảng 6 giây. Chương trình chỉ đếm thời gian theo dõi được mặt và mắt. Khi đổi camera hoặc mất mặt từ 3 giây, ứng dụng tự hiệu chuẩn lại.
3. Khi thấy **Tilt 0 / 100**, thử nhoài người để bề ngang mặt trên hình tăng trên 16% trong khoảng nửa giây. Thanh nhoài người sẽ đầy và điểm tăng. Trở lại tư thế cũ để xem điểm giảm.
4. Nhấn **Hiệu chuẩn lại** nếu bạn thay đổi chỗ ngồi. **Âm báo** bật mặc định và có thể tắt bất cứ lúc nào.

## Chạy tự động

Cần Python 3.9+ có hỗ trợ `venv`. Chọn cách mở theo máy của bạn.

| Hệ điều hành | Cách mở |
| --- | --- |
| Linux | Chạy `./run.sh` trong thư mục dự án |
| Windows 11 | Nhấp đúp `run.bat` |
| macOS | Nhấp đúp `run.command` |

Các file này gọi chung `run.py`. Launcher ưu tiên môi trường `.venv` của dự án. Nếu chưa có, launcher dùng Python hiện tại khi đã đủ thư viện, hoặc tự tạo `.venv` và cài thư viện theo hệ điều hành. Cần mạng để tải các gói còn thiếu và model trong lần đo Tilt đầu tiên. MediaPipe và OpenCV được dùng cho nhận diện. Dự án dùng gói opencv-contrib-python cùng MediaPipe để tránh cài hai bản cv2.

Launcher mặc định mở bảng điều khiển PyQt6 và tự tìm camera. Trên Linux không có màn hình, launcher chuyển sang chạy ngầm. Các chế độ `--headless`, `--once` và `--debug` không cần PyQt6.

- Ứng dụng chỉ dùng webcam RGB. Chọn thiết bị cụ thể trong **Webcam RGB** hoặc giữ **Tự chọn webcam RGB** để cho phép đổi webcam khi mất tín hiệu. **Quét lại** bỏ qua cache.
- Chọn **Độ phân giải** để dùng **720p (1280 × 720)** mặc định hoặc **1080p (1920 × 1080)**. Khi đổi mức, ứng dụng mở lại webcam và hiệu chuẩn lại.
- Sau khi mở, ứng dụng kiểm tra kích thước khung hình thực và FPS. Nếu mức yêu cầu không đạt khoảng 15 FPS, không đọc được hoặc mất nhận diện mặt so với lúc thử ban đầu, ứng dụng thử mức thấp hơn, cuối cùng quay lại cấu hình gốc. Mục **Độ phân giải** dưới ảnh cho biết kích thước thực mà webcam gửi về.
- **Lật ngang** chỉ thay đổi hình xem trước. Độ sáng là độ sáng trung bình của hình đã xử lý. Độ phân giải là kích thước đầu vào trước khi thu nhỏ.
- **Dừng camera** giải phóng thiết bị và dừng thử kết nối. **Bật camera** mở lại. Đóng cửa sổ hoặc nhấn Q/Esc để thoát.

![Bảng điều khiển đang chờ kết nối camera](docs/gui.png)

```bash
./run.sh --once --rescan  # Quét một lần rồi thoát
./run.sh --headless       # Theo dõi ngầm, ghi log terminal và phát âm báo
./run.sh --debug          # Hiển thị landmark chính, thanh Tilt và các sự kiện
./run.sh --silent         # Tắt âm cảnh báo
./run.sh --camera-only    # Chỉ xem camera
./run.sh --rgb-resolution 1080p  # Yêu cầu Full HD
```

Có thể truyền cùng tham số cho `run.bat`, `./run.command` hoặc `python run.py`.

### Hồ sơ và hiệu năng

Mở **Cài đặt → Hồ sơ**. Mỗi hồ sơ giữ riêng 8 mức độ nhạy, các ngưỡng, thời gian can thiệp, tốc độ giảm điểm, hiệu chuẩn thích nghi và chế độ tiết kiệm CPU. Khi nâng cấp, cấu hình cũ trở thành hồ sơ Gaming. Các mức dưới đây là gợi ý ban đầu, bạn có thể chỉnh lại.

| Hồ sơ | Thay đổi ban đầu |
| --- | --- |
| Gaming | Giữ cấu hình mặc định, tối đa 20 FPS |
| Working | Nhoài 75%, nhíu mày 85%, nheo mắt 70%, giật đầu 85%, cảnh báo từ 65 điểm, bật hiệu chuẩn thích nghi |
| Streaming | Mím môi 65%, há miệng 60%, lắc đầu 80%, giật đầu 85%, bật tiết kiệm CPU |

**Lưu cài đặt** lưu cả các hồ sơ bạn vừa chỉnh và kích hoạt hồ sơ đang chọn. **Hủy** bỏ thay đổi đang soạn. **Khôi phục mặc định** đặt lại hồ sơ đang chọn cùng các tùy chọn chung, giữ các hồ sơ còn lại. Mic, Enter và chế độ Standard/Strict dùng chung. Chuyển hồ sơ không tự bật thêm can thiệp.

![Chọn hồ sơ và chỉnh hiệu năng](docs/profiles.png)

- **Hiệu chuẩn thích nghi** bắt đầu điều chỉnh sau ít nhất 3 giây ổn định với điểm dưới 10. Ứng dụng dùng trung bình trượt theo thời gian, hằng số 45 giây. So với lần hiệu chuẩn đầu, mức điều chỉnh tối đa là 5% cho kích thước mặt, 3% cho khoảng mày, 7% cho độ mở mỗi mắt và 0,04 cho hệ số biểu cảm. Mất dấu, chớp mắt, cười rõ, nhìn xuống rõ hoặc tín hiệu mạnh sẽ ngắt chuỗi ổn định. Dữ liệu nền này chỉ ở trong bộ nhớ.
- **Tiết kiệm CPU** giới hạn ở 15 FPS sau khi chọn camera, ảnh nhận diện tối đa 480 × 360. Cửa sổ vẫn xem trước ở độ phân giải đã chọn. Khi thu nhỏ hoặc chạy ngầm, ứng dụng cũng giảm kích thước ảnh chuyển giữa hai tiến trình. Thử tắt chế độ này nếu các chi tiết nhỏ quanh mắt khó nhận diện.
- **Cài đặt → Ứng dụng → Ẩn vào khay hệ thống khi thu nhỏ** cho phép thu nhỏ cửa sổ nhưng vẫn đo điểm, phát cảnh báo và thực hiện các can thiệp đã bật. Nhấn biểu tượng để mở lại. Menu chuột phải có nút dừng camera, mở khóa ngay và thoát. Nếu không phát hiện khay hệ thống, cửa sổ vẫn nằm trên thanh tác vụ. Nút đóng cửa sổ chính luôn thoát ứng dụng.

### Cài đặt

Mở **Cài đặt** ở góc trên cửa sổ. Bạn có thể giữ cửa sổ này mở trong lúc theo dõi.

- **Độ nhạy** cho chỉnh riêng 8 tín hiệu từ 50% đến 150%. Mức 100% giữ nguyên độ nhạy gốc. Nếu hay bị nhận nhầm lúc đọc chữ nhỏ, thử giảm riêng **Nheo mắt** xuống 75% và giữ **Nhíu mày** ở 100% để so sánh. Các nút **Thấp**, **Chuẩn** và **Cao** đặt đồng loạt 8 thanh về 75%, 100% hoặc 125%.
- **Điểm và thời gian** cho chỉnh ngưỡng cảnh báo, tắt mic, chặn Enter, mức Tilt rất cao, thời gian can thiệp, tốc độ giảm điểm và khoảng nghỉ giữa các cảnh báo. Bốn ngưỡng phải tăng dần. Thời gian can thiệp không được giảm khi lên mức cao hơn. Tổng thời gian hai mức cuối tối đa 90 giây để bộ chặn Enter trên Wayland kịp nhả trước giới hạn dự phòng.
- **Ứng dụng** cho chọn độ phân giải, lật ảnh, âm báo, ghi nhớ các can thiệp và lưu lịch sử. Ba tùy chọn đầu cũng được lưu ngay nếu bạn đổi trực tiếp trên cửa sổ chính.

Nhấn **Lưu cài đặt** để áp dụng. Đổi hồ sơ, chế độ hiệu năng, hiệu chuẩn thích nghi, độ nhạy, ngưỡng hoặc thời gian sẽ kết thúc can thiệp đang chạy, đưa điểm về 0 và hiệu chuẩn lại. Thống kê của phiên vẫn được giữ. Để đặt lại cấu hình đã lưu, chọn **Khôi phục mặc định** rồi **Lưu cài đặt**.

Cấu hình nằm trong `tilt-local/settings.json`. Khi tệp thiếu hoặc không hợp lệ, ứng dụng dùng giá trị mặc định. Các tham số dòng lệnh như `--rgb-resolution` và `--silent` ưu tiên cho lần chạy đó. Chế độ headless và HUD đọc các ngưỡng, độ nhạy và âm báo đã lưu. Muốn bật can thiệp ở hai chế độ này, dùng `--mute-mic` hoặc `--block-enter`.

![Điều chỉnh độ nhạy từng tín hiệu](docs/settings.png)

### Thống kê

Mở **Thống kê** để xem phiên hiện tại. Bảng cập nhật mỗi giây, kể cả khi bạn không lưu lịch sử.

- Thời gian theo dõi và điểm trung bình theo thời gian chỉ tính các đoạn thấy mặt sau hiệu chuẩn, bỏ qua các khoảng gián đoạn dài hơn 0,3 giây.
- Biểu đồ hiển thị điểm cao nhất mỗi giây trong 1, 5 hoặc 15 phút gần nhất, tính từ lúc đo được điểm đầu tiên. Di chuột để xem thời gian và điểm. Đường nét đứt là ngưỡng cảnh báo hiện tại.
- Mỗi cảnh báo chỉ được tính một lần. Bộ đếm mic và Enter chỉ tăng khi hệ điều hành báo bắt đầu can thiệp tự động thành công. Thử thủ công, gia hạn, mic đã tắt sẵn và thao tác thất bại đều được bỏ qua.
- Ba hành vi đứng đầu được xếp theo tỷ lệ trong tổng điểm cộng trước khi suy giảm và giới hạn ở 100. Hai số phản hồi ở cuối cửa sổ tính trên toàn bộ tệp nhãn đã lưu.

Mặc định, phiên hiện tại chỉ nằm trong bộ nhớ. Bật **Cài đặt → Ứng dụng → Lưu thống kê 20 phiên gần nhất** để ghi thống kê tổng hợp và tối đa 15 phút biểu đồ khi đóng GUI bình thường. Chọn ngày giờ ở đầu bảng để xem lại. Tắt lưu sẽ ngừng ghi phiên mới. Để xóa lịch sử cũ, đóng ứng dụng rồi xóa `tilt-local/sessions.json`. Thư mục `tilt-local/` được Git bỏ qua. Các tệp trong đó không chứa khung hình, âm thanh hoặc tọa độ khuôn mặt.

![Ví dụ thống kê với dữ liệu mô phỏng](docs/dashboard.png)

*Biểu đồ minh họa dùng dữ liệu mô phỏng.*

### Tải model lần đầu

- Khi đo Tilt lần đầu, ứng dụng tự tải [Face Landmarker float16 v1 của Google](https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task) (3,76 MB). Giao diện hiện tiến trình trước khi mở camera. Nếu có lỗi, chọn **Thử lại**, **Chỉ xem camera** hoặc **Đóng**. Khi chạy từ terminal, chạy lại lệnh để thử tiếp hoặc thêm `--camera-only`.
- Ứng dụng kiểm tra kích thước và SHA-256 theo `config.py` trước khi thay thế tệp. Model hợp lệ tại `models/face_landmarker.task` được dùng lại khi offline. Git bỏ qua tệp model và các bản tải dở. Nếu đã có bản hợp lệ từ phiên bản cũ, không cần tải lại.
- Để cài model ngoại tuyến, chép tệp từ liên kết trên vào đúng đường dẫn trước khi chạy. Dùng `--face-model PATH` cho model riêng. Ứng dụng dùng trực tiếp tệp bạn chỉ định và không tải hay ghi đè tệp đó.
- `--camera-only`, `--check-enter`, `--test-enter` và `--once` không tự tải model. Nếu dùng `--once --face-model PATH`, chương trình kiểm tra khuôn mặt bằng model chỉ định.

## Cài và chạy thủ công

Dùng Python 3.9+ trong môi trường ảo. Chọn một lệnh cài theo hệ điều hành.

| Hệ điều hành | Lệnh |
| --- | --- |
| Windows 11 | `python -m pip install -r requirements-windows.txt` |
| Linux | `python3 -m pip install -r requirements-linux.txt` |
| macOS | `python3 -m pip install -r requirements-macos.txt` |

Chạy trong thư mục dự án. Dùng `python3` thay cho `python` nếu cần. Với GUI, cài thêm PyQt6 rồi khởi chạy

```bash
python -m pip install -r requirements-gui.txt
python main.py --gui
```

Để kiểm tra camera từ terminal hoặc mở preview OpenCV gọn nhẹ, dùng

```bash
python main.py --once --rescan
python main.py --debug
```

Lệnh đầu chấm điểm từng luồng, chọn camera rồi thoát. Mã thoát 0 nghĩa là chọn thành công, 1 nghĩa là chưa có nguồn phù hợp. Lệnh sau mở HUD, nhấn R để hiệu chuẩn lại, Q hoặc Esc để đóng.

| Lệnh | Mục đích |
| --- | --- |
| `python main.py` | Chạy không cửa sổ, dừng bằng Ctrl+C |
| `python main.py --debug --rescan` | Bỏ qua cache, quét lại rồi hiển thị ảnh |
| `python main.py --camera-index 0 --once` | Chỉ thử webcam số 0, trên Linux là /dev/video0 |
| `python main.py --limit 12 --once` | Windows/macOS chỉ xét thiết bị có index từ 0 đến 11 |
| `python probe_cameras.py --show` | Kiểm tra độc lập các webcam RGB |

## Cách chọn webcam RGB

- Linux đọc tên V4L2 và tên giao diện USB để loại cảm biến IR trước khi mở. Nếu có dữ liệu udev, ứng dụng cũng bỏ qua các thiết bị không có chức năng thu hình. Windows thử MSMF rồi DirectShow. macOS dùng AVFoundation. Trên Windows và macOS, cài `cv2-enumerate-cameras` theo tệp requirements của hệ điều hành để lấy danh sách thiết bị.
- Cả ứng dụng và `probe_cameras.py` đều bỏ qua nguồn có dấu hiệu IR trong tên thiết bị. Nếu driver không cung cấp thông tin nhận dạng, có thể phải mở thử để phát hiện luồng đơn sắc qua định dạng hoặc các kênh màu giống hệt nhau. Để chỉ mở một webcam cụ thể, dùng `--camera-index`.
- Ứng dụng loại luồng bị đứng, quá tối, cháy sáng hoặc thiếu tương phản. Khi bật Face Landmarker, nguồn thấy mặt ở ít nhất 2 trong 3 mẫu được ưu tiên. Tiếp theo là khả năng duy trì ít nhất 15 FPS. Tốc độ xử lý giới hạn ở 20 FPS. Dùng probe để đo tốc độ đọc ban đầu.
- Khi tự chọn webcam, ứng dụng kiểm tra lại thông tin trong `camera_cache.json` và bỏ qua cache IR cũ. Các lệnh cũ `--camera auto` và `--camera rgb` đều dùng RGB. Chọn index cụ thể sẽ bỏ qua cache và không ghi đè lên cache.
- Khi mất luồng, ứng dụng thử webcam RGB khác nếu được phép tự chọn. Nếu chưa có nguồn phù hợp, ứng dụng thử lại sau 4 giây.
- GUI và HUD giữ ảnh đến mức HD đã chọn. MediaPipe và bộ đo hành vi nhận ảnh tối đa 640×480, giữ tỷ lệ. Chế độ chạy ngầm không yêu cầu webcam chuyển sang HD. Chỉ probe với `--save DIR` mới lưu ảnh.

## Điểm Tilt và giới hạn

Khi khởi động, hãy ngồi thoải mái và thả lỏng mặt trong 6 giây hiệu chuẩn. Ứng dụng đo mức trung tính và độ dao động của các tín hiệu. Nếu tín hiệu nhiễu, ngưỡng của tín hiệu đó có thể tăng tối đa 50% so với cấu hình ban đầu. Thanh đầy cho biết đã đạt ngưỡng hành vi. Một số tín hiệu cần kéo dài hoặc xuất hiện cùng tín hiệu khác mới được cộng điểm.

| Tín hiệu | Điều kiện mặc định | Điểm |
| --- | --- | --- |
| Nhoài người | Bề ngang mặt tăng 16% trong ít nhất 0,45 giây | +14 rồi +4,5/giây |
| Nhíu mày và nheo mắt | Khoảng mày giảm 10% hoặc hai mày hạ, đồng thời có tín hiệu nheo mắt đã xác nhận trong 0,35 giây | +18 rồi +6 đến +7,5/giây tùy cường độ |
| Rung bàn | Nhiều điểm nền cùng dịch chuyển vượt mức nhiễu, bỏ qua thay đổi sáng mạnh | +35 mỗi xung, cách nhau ít nhất 1,2 giây |
| Giật đầu | Cụm điểm mặt dịch nhanh theo chiều dọc, đã trừ rung camera | +18 mỗi xung, cách nhau ít nhất 1 giây |
| Lắc đầu | Đổi hướng trái–phải–trái hoặc ngược lại trong 2,2 giây, mỗi hướng ít nhất hai khung hình | +14 mỗi lần, cách nhau ít nhất 2,5 giây |
| Mím môi | Ép môi hai bên trong 0,4 giây, có thêm dấu hiệu khác | +9 rồi +2,5/giây |
| Há miệng nhanh | Hàm mở nhanh trong 0,35 giây và duy trì qua 0,08 giây, có thêm dấu hiệu khác | +10 mỗi lần, cách nhau ít nhất 3 giây |

Ứng dụng hiệu chuẩn độ mở từng mắt riêng. Khi có Blendshapes, độ mở của cả hai mắt phải giảm và hệ số nheo mắt phải tăng. Mỗi nguồn cần đạt ít nhất nửa ngưỡng của nó và trung bình hai mức phải đạt ngưỡng. Khi chỉ có landmark, cả hai mắt phải giảm độ mở ít nhất 20% theo cấu hình mặc định. Ứng dụng bỏ qua chớp mắt, cười rõ và nhìn xuống rõ khi phát hiện được các dấu hiệu này.

Tín hiệu nheo mắt cần giữ 0,15 giây để xác nhận. Nếu chớp mắt làm gián đoạn một lần nhíu mày, điểm duy trì tạm ngừng. Để được cộng lại 18 điểm, mức kết hợp mày và mắt phải hạ dưới 75% ngưỡng liên tục ít nhất 0,7 giây và hết thời gian nghỉ giữa hai lần kích hoạt. Mất dấu khuôn mặt không được tính là thả lỏng.

Chuyển động miệng chỉ cộng điểm nếu trong 4 giây gần đây có nhíu mày kèm nheo mắt, rung bàn, giật đầu, lắc đầu hoặc nhoài nhanh trong 0,55 giây. Khi mất dấu mặt hoặc gián đoạn quá 0,3 giây, ứng dụng xóa chuỗi ngắn để tránh ghép nhầm hai hành vi.

Theo cấu hình mặc định, điểm giảm theo hàm mũ với hằng số thời gian 9 giây. Từ 60 điểm, ứng dụng nhắc nghỉ, ghi log và phát âm nếu đã bật. Để cảnh báo trở lại, điểm cần hạ xuống 45 hoặc thấp hơn và lần báo trước phải cách ít nhất 30 giây. Trên Linux, âm báo dùng paplay hoặc pw-play và âm thanh freedesktop nếu có, còn lại dùng chuông terminal.

Rung bàn được suy ra từ rung camera, nên camera gắn riêng có thể bỏ sót. Nền ít chi tiết, kính phản sáng và thay đổi góc mặt đều có thể làm giảm độ chính xác. Hệ thống không nghe tiếng thở dài. HUD dùng các mã lean, tension, slam, jerk, shake, press và jaw theo thứ tự trong bảng.

## Gắn nhãn để đánh giá Tilt

Sau hiệu chuẩn, giữ mặt trong khung hình khoảng 4 giây. Khi hai nút trong mục **Phản hồi** sáng lên, bấm **Tôi đang cay** hoặc **Tôi bình thường** theo cảm nhận trong vài giây vừa qua. Nên ghi cả những lúc bạn đang tập trung, nói chuyện hoặc cười mà vẫn bình tĩnh, kể cả khi điểm trên màn hình cao.

- Mỗi lần bấm lưu một dòng trong `samples/tilt_feedback.jsonl`. Dòng này gồm nhãn, phiên bản, trạng thái sử dụng blendshapes, hồ sơ, độ nhạy, hai chế độ hiệu chuẩn và hiệu năng, tên cột, mốc thời gian tương đối và mức tín hiệu đã chuẩn hóa của khoảng 4 giây vừa qua. Không lưu hình, âm thanh hay tọa độ khuôn mặt.
- Hai lần gắn nhãn liên tiếp không dùng chung khung hình. Không ghi tệp khi chưa bấm nút. Thư mục `samples/` đã được Git bỏ qua. Xóa tệp khi muốn bỏ dữ liệu đã ghi.
- Phản hồi chỉ dùng cho báo cáo và gợi ý tại máy. Không tự huấn luyện model hoặc kích hoạt mic và Enter.

### Phân tích phản hồi

Mở **Cài đặt → Hồ sơ → Phân tích phản hồi**. Mỗi đoạn 4 giây đóng góp tối đa một lần cho mỗi tín hiệu đạt ngưỡng, kể cả khi hành vi đó chưa đủ điều kiện cộng điểm. Báo cáo so sánh hai nhóm nhãn của cùng hồ sơ, độ nhạy, chế độ hiệu chuẩn và hiệu năng. Dòng cũ thiếu cấu hình, dòng hỏng hoặc khác cấu hình được bỏ qua. Thống kê chung vẫn đếm các nhãn cũ.

Khi có ít nhất 3 đoạn cho mỗi nhãn, ứng dụng có thể gợi ý tăng hoặc giảm tối đa 10 điểm phần trăm cho từng thanh. Tín hiệu thường gặp ở nhóm bình thường và xuất hiện với tần suất tương tự hoặc thấp hơn ở nhóm đang cay có thể được đề xuất giảm. Nếu một tín hiệu thường suýt đạt ngưỡng trong nhóm đang cay và hiếm gặp ở nhóm bình thường, ứng dụng có thể đề xuất tăng. Nheo mắt và lắc đầu không được đề xuất tăng vì các mức dưới ngưỡng đã bị lọc.

Đây là gợi ý dựa trên tần suất, không phải số đo độ chính xác. Chọn mục muốn thử, bấm **Dùng mục đã chọn**, xem lại **Độ nhạy** rồi **Lưu cài đặt**. Với cấu hình mới, cần thu thêm phản hồi phù hợp.

![Báo cáo phản hồi với dữ liệu minh họa](docs/feedback.png)

*Hình dùng dữ liệu mô phỏng.*

## Tạm tắt mic và chặn Enter

Chạy `./run.sh` và đánh dấu **Tắt mic ≥ 70**, **Chặn Enter ≥ 80** hoặc cả hai trước khi vượt ngưỡng. Hai tùy chọn mặc định tắt và chỉ áp dụng cho phiên hiện tại. Muốn bật lại các lựa chọn này ở lần mở GUI tiếp theo, vào **Cài đặt → Ứng dụng** và bật **Nhớ lựa chọn mic và Enter khi mở lại GUI**. Ứng dụng cũng sẽ nhớ bộ chặn Enter đã chọn. Khi đó **Mở khóa ngay** bỏ chọn cả hai cho cả lần mở sau.

Bảng dưới đây dùng ngưỡng và thời gian mặc định. Có thể chỉnh trong **Cài đặt → Điểm và thời gian**.

| Điểm Tilt | Nếu bật tắt mic | Nếu bật chặn Enter |
| --- | --- | --- |
| Dưới 70 | Không kích hoạt | Không kích hoạt |
| 70–79 | 15 giây | Không kích hoạt |
| 80–89 | 30 giây | 30 giây |
| 90–100 | 60 giây | 60 giây |

- Khi vượt mức cao hơn, thời hạn được tính lại từ lúc vượt ngưỡng. Giữ điểm ở cùng mức không kéo dài bộ đếm. Sau khi hết giờ, điểm cần hạ về 45 trở xuống để kích hoạt lại các mức đã dùng. Nếu ngưỡng cảnh báo dưới 50, mốc đặt lại cho cả cảnh báo và can thiệp là ngưỡng cảnh báo trừ 5 điểm.
- **Mở khóa ngay** khôi phục cả hai và bỏ chọn hai tùy chọn. Có thể bỏ chọn riêng một mục. Dừng camera, đổi nguồn, hiệu chuẩn lại hoặc thoát bình thường cũng yêu cầu khôi phục. Mic đã tắt sẵn sẽ không tự bật. Nếu tiến trình bị buộc dừng hoặc hệ điều hành từ chối khôi phục, kiểm tra mic trong cài đặt âm thanh.
- Đây là tác động **toàn hệ thống**. Mic mặc định có thể khác mic được chọn riêng trong game hoặc Discord. Chặn cả Enter thường và Enter trên bàn phím số. Chế độ Strict cũng chặn các tổ hợp có Enter trên thiết bị được hỗ trợ. Ứng dụng không lưu nội dung gõ. Game đọc đầu vào trực tiếp có thể không chịu tác động. Nếu lo ngại anti-cheat, chỉ bật tắt mic.
- Headless dùng `./run.sh --headless --mute-mic --block-enter`, dừng bình thường bằng Ctrl+C. Khi dùng `--debug`, nhấn U trong cửa sổ HUD để mở khóa và tắt hai chế độ. `--silent` chỉ tắt âm báo.

### Chọn chế độ Enter

Vào **Cài đặt → Chặn Enter**, chọn chế độ rồi nhấn **Lưu cài đặt**. Chế độ này được lưu riêng với ô bật chặn tự động và áp dụng cho cả nút thử, can thiệp theo điểm và `--test-enter`. Khi đang chặn, hãy chờ hết giờ hoặc nhấn **Mở khóa ngay** trước khi đổi chế độ.

| Chế độ | Enter thường và Enter bàn phím số | Tổ hợp có Enter |
| --- | --- | --- |
| Standard (mặc định) | Chặn | Cho phép |
| Strict | Chặn | Chặn cả khi giữ Super, Ctrl, Alt hoặc Shift, tùy khả năng của hệ điều hành |

Trên Hyprland, chọn **Strict**, bấm **Thử chặn Enter · Strict · 3s** và nhấn **Super + Enter** khi bộ đếm chạy. Nếu tổ hợp này thường mở terminal, terminal cần giữ nguyên trong 3 giây và mở lại bình thường sau đó. Kiểm tra cả hai thời điểm vì cửa sổ ứng dụng không nhìn thấy phím tắt do Hyprland xử lý.

Strict dùng sự kiện phím trong Lua để chuyển tạm sang một [submap](https://wiki.hypr.land/configuring/core/binds/submaps/) riêng khi nhấn Enter (mã XKB 36 hoặc 104). Hai phím này dùng [ignore_mods](https://wiki.hypr.land/configuring/core/binds/flags/) và trả lại submap cũ ngay khi xử lý. Bộ lọc không ghi phím, không chuyển nội dung nhập sang Python và không sửa tệp cấu hình Hyprland. Bàn phím đã đổi mã phím hoặc phím tắt hiệu lực trong mọi submap có thể cho kết quả khác.

### Thử trực tiếp trên GUI

Hai nút dưới **Bộ chặn Enter** thực hiện thao tác thật, kể cả khi camera đang dừng hoặc chưa hiệu chuẩn. Không cần bật hai ô tự động theo điểm Tilt.

- **Thử tắt mic · 3s** tạm tắt mic mặc định. Kiểm tra biểu tượng mic của hệ điều hành khi bộ đếm chạy. Nếu mic đã tắt sẵn, ứng dụng giữ nguyên và báo ngay.
- **Thử chặn Enter** hiển thị chế độ đang chọn và chạy trong 3 giây. Thả các phím trước khi bấm nút. Khi thấy lời nhắc, nhấn Enter trong cửa sổ Tilt-O-Meter. Nếu cửa sổ vẫn nhận được phím, ứng dụng sẽ báo. Nhãn **Đã thử** chỉ cho biết bộ lọc đã chạy, không xác nhận hiệu quả trong game.

Mỗi lần chỉ thử một thao tác. Ứng dụng tạm ngưng kích hoạt theo điểm trong lúc thử, tự khôi phục sau 3 giây và giữ nguyên các ô đã chọn. Để dừng sớm, bấm **Mở khóa ngay**. Nút này cũng bỏ chọn cả hai chế độ tự động. Nếu có lỗi cấp quyền hoặc khôi phục, xem thông báo ngay dưới các nút.

### Chọn và thử bộ chặn Enter

Trong GUI, bỏ chọn **Chặn Enter ≥ 80**, chọn phương thức ở **Bộ chặn Enter** nếu có nhiều lựa chọn, rồi bật lại. Ứng dụng báo thiếu quyền hoặc công cụ và tự bỏ chọn nếu không đủ điều kiện. Phương thức `auto` không tự chuyển sang hook hoặc bàn phím ảo.

- `./run.sh --check-enter` liệt kê phương thức và kiểm tra điều kiện ban đầu. Mã thoát 0 chỉ cho biết chưa phát hiện lỗi với phương thức đã chọn. Lệnh không chặn phím.
- `./run.sh --test-enter` **thực sự chặn trong 3 giây** sau 1 giây chuẩn bị. Mở sẵn một ô văn bản trống, thả hết phím, thử cả hai phím Enter trong lúc chặn và sau khi hết giờ. Ctrl+C trong terminal để hủy. Cả hai lệnh đều không mở camera hay mic.
- Có thể thêm `--enter-method` vào lệnh kiểm tra, thử hoặc chạy bình thường. Chỉ chọn phương thức chưa bật can thiệp theo điểm. Để bật, thêm `--block-enter` hoặc đánh dấu trong GUI.

| Nền tảng | Mic và bàn phím |
| --- | --- |
| Linux X11 | Mic dùng pactl hoặc wpctl trên mọi phiên Linux. X11 dùng python-xlib để đăng ký phím Enter. Strict cần đăng ký được mọi tổ hợp và sẽ báo lỗi nếu xung đột. |
| Hyprland | Mặc định dùng [hyprctl eval](https://wiki.hypr.land/configuring/core/advanced-configuration/using-hyprctl/), [hl.bind](https://wiki.hypr.land/configuring/core/binds/) và [hl.timer](https://wiki.hypr.land/configuring/core/advanced-configuration/lua-utilities/). Có bộ đếm dự phòng 95 giây. |
| Wayland, gồm GNOME và KDE | Chọn Strict và một bàn phím dùng [evsieve](https://github.com/KarsMulder/evsieve/blob/main/README.md) và GNU timeout. Hyprland cũng có thể dùng cách này. |
| Windows 11 | Mic qua pycaw. Mặc định dùng [RegisterHotKey](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-registerhotkey). Strict yêu cầu chọn **Windows · Bộ lọc Enter**. Tùy chọn `run.bat --enter-method hook --block-enter` dùng [bộ lọc pynput](https://pynput.readthedocs.io/en/latest/faq.html#how-do-i-suppress-specific-events-only) trong thời gian chặn. Tránh dùng hook nếu game cấm. |
| macOS | Dùng [AppleScript](https://developer.apple.com/library/archive/documentation/AppleScript/Conceptual/AppleScriptLangGuide/reference/ASLR_cmds.html) đưa input volume về 0 và khôi phục mức cũ nếu thiết bị vẫn là mic mặc định. Với CGEventTap, kiểm tra **Accessibility** và **Input Monitoring** cho Terminal hoặc IDE trong **Privacy & Security**, rồi mở lại ứng dụng. |

**Khi dùng evsieve trên Wayland**, cài evsieve và GNU timeout riêng. Tài khoản cần quyền đọc thiết bị bàn phím đã chọn và ghi `/dev/uinput`. Không chạy cả ứng dụng bằng sudo. Dùng đường dẫn `/dev/input/by-id/…-event-kbd` hoặc `/dev/input/by-path/…-event-kbd` đúng như kết quả `--check-enter`. Ví dụ, thay đường dẫn minh họa dưới đây bằng đường dẫn trên máy.

```bash
./run.sh --enter-method /dev/input/by-id/usb-EXAMPLE-event-kbd --test-enter
./run.sh --enter-method /dev/input/by-id/usb-EXAMPLE-event-kbd --block-enter
```

Thả hết phím để evsieve bắt đầu giữ thiết bị. Trong lúc chặn, evsieve chuyển các phím khác qua bàn phím ảo và lọc cả Ctrl+Enter, Shift+Enter. Các bàn phím khác vẫn hoạt động bình thường. GNU timeout giới hạn tiến trình lọc ở 95 giây dự phòng khi ứng dụng bị buộc dừng. Tránh dùng cách này với game cấm thiết bị ảo.

## Model

Ứng dụng bật thêm `face_blendshapes.tflite` trong gói Face Landmarker để lấy [hệ số chuyển động trên mặt](https://ai.google.dev/edge/mediapipe/solutions/vision/face_landmarker/python). Bộ tính điểm dùng các hệ số hạ mày, nheo mắt, chớp mắt, ép môi, mở hàm và cười. Nếu muốn so sánh tải CPU, đặt `USE_BLENDSHAPES = False` trong `config.py` rồi khởi động lại. Khi chỉ có landmark, ứng dụng vẫn đo tư thế, rung, chuyển động đầu và khoảng cách mắt, mày. Hai tín hiệu miệng sẽ không hoạt động.

File `models/face_landmarker.task` dùng [MediaPipe Face Landmarker](https://ai.google.dev/edge/mediapipe/solutions/vision/face_landmarker), [bản float16 v1 của Google](https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task). Dùng `--face-model PATH` nếu có tệp khác. Khi thiếu model, có thể mở `--camera-only` để chẩn đoán. Chế độ `--once` chỉ thử camera, trừ khi truyền thêm `--face-model`.

## Kiểm thử không cần webcam

```bash
python -m unittest discover -s tests -v
```

## Đóng gói ứng dụng desktop

Dùng Python 3.12 trong môi trường ảo riêng trên từng nền tảng. Thay `linux` bằng `windows` hoặc `macos` khi cần.

```bash
python -m pip install -r requirements-linux.txt -r requirements-gui.txt -r requirements-build.txt
python distribution/build.py
```

| Hệ điều hành | Gói trong `dist/` | Thư mục dữ liệu khi chạy bản đóng gói |
| --- | --- | --- |
| Windows | `Tilt-O-Meter.exe` | `%LOCALAPPDATA%/Tilt-O-Meter` |
| Linux | `Tilt-O-Meter-<kiến trúc>.AppImage` | `$XDG_DATA_HOME/Tilt-O-Meter`, mặc định `~/.local/share/Tilt-O-Meter` |
| macOS | `Tilt-O-Meter.app` và `Tilt-O-Meter-macOS.zip` | `~/Library/Application Support/Tilt-O-Meter` |

Bản đóng gói mở GUI mặc định và tải model đã xác minh ở lần đo đầu. Các đường dẫn tương đối cho model, cài đặt, lịch sử và phản hồi nằm dưới thư mục dữ liệu tương ứng. Khi chạy mã nguồn, các tệp vẫn nằm trong thư mục dự án. Các gói thử nghiệm chưa có chữ ký phát hành hoặc công chứng macOS.

Trên Linux, công cụ build tải [appimagetool](https://github.com/AppImage/appimagetool) và [type2-runtime](https://github.com/AppImage/type2-runtime) từ GitHub Releases, đối chiếu SHA-256 trước khi sử dụng. Có thể cung cấp sẵn hai đường dẫn qua `APPIMAGETOOL` và `APPIMAGETOOL_RUNTIME_FILE`. Nếu cần, cấp quyền thực thi bằng `chmod +x dist/*.AppImage`. Khi máy thiếu FUSE, dùng `--appimage-extract-and-run`.

[Workflow desktop](.github/workflows/desktop.yml) chạy unit test, build và chạy `--self-test` trên từng hệ điều hành. Bài kiểm tra gói mở Qt ngoài màn hình, thử các cửa sổ, nạp Face Landmarker với ảnh trống và khởi động một tiến trình con. Lần đầu cần mạng để lấy model. Bài kiểm tra không mở webcam, tắt mic hoặc chặn phím. Bản build thành công từ push hoặc chạy thủ công được lưu ở mục Artifacts của lần chạy.

Khi thử phần cứng thật, kiểm tra quyền camera, hiệu chuẩn, thu nhỏ và mở lại, dừng camera, cả hai chế độ Enter và khả năng khôi phục mic sau khi hết giờ hoặc bấm **Mở khóa ngay**. Thử với ứng dụng nhập văn bản trống trước khi dùng trong game.

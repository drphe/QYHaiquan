import sys
import os

# ============================================================
# PyInstaller --noconsole: sys.stdout / sys.stderr là None.
# Uvicorn logging sẽ crash (gọi .isatty()) trước khi kịp bind cổng.
# Phải chuyển hướng về os.devnull NGAY ĐẦU FILE, trước mọi import khác.
# ============================================================
for _stream_name in ("stdout", "stderr"):
    if getattr(sys, _stream_name) is None:
        setattr(sys, _stream_name, open(os.devnull, "w", encoding="utf-8", errors="ignore"))

import socket
import threading
import time
import webbrowser
import uvicorn

# Support PyInstaller single-file resource paths
if getattr(sys, "frozen", False):
    BASE_DIR = sys._MEIPASS
    DATA_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    DATA_DIR = BASE_DIR

os.environ["QY_BASE_DIR"] = BASE_DIR
os.environ["QY_DATA_DIR"] = DATA_DIR

PORT = 8888
URL = f"http://127.0.0.1:{PORT}"
server_instance = None
mutex_handle = None


def safe_print(*args, **kwargs):
    """print an toàn khi stdout có thể là None (chế độ --noconsole)."""
    try:
        if sys.stdout is not None:
            print(*args, **kwargs)
    except Exception:
        pass


def acquire_single_instance_mutex(name="Local\\QYHaiquan_SingleInstance_Mutex"):
    """Dùng Windows Mutex để kiểm tra chính xác có phiên QYHaiquan nào đang chạy không."""
    if sys.platform != "win32":
        return True
    import ctypes
    from ctypes import wintypes  # noqa: F401
    kernel32 = ctypes.windll.kernel32
    ERROR_ALREADY_EXISTS = 183
    handle = kernel32.CreateMutexW(None, False, name)
    if not handle:
        return True
    if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return False
    global mutex_handle
    mutex_handle = handle
    return True


def show_already_running_alert():
    """Hiển thị thông báo yêu cầu kiểm tra Trayicon rồi thoát."""
    msg = (
        "Chương trình Chăm sóc sức khỏe bộ đội (QYHaiquan) đang chạy!\n\n"
        "Vui lòng kiểm tra biểu tượng (Tray Icon) ở góc dưới bên phải màn hình."
    )
    title = "QYHaiquan - Đang chạy"
    try:
        import ctypes
        # 0x40 = MB_ICONINFORMATION, 0x1000 = MB_SYSTEMMODAL (luôn hiện trên cùng)
        ctypes.windll.user32.MessageBoxW(0, msg, title, 0x40 | 0x1000)
    except Exception:
        safe_print(f"[{title}] {msg}")


def is_port_in_use(host="127.0.0.1", port=PORT) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.2)
        return s.connect_ex((host, port)) == 0


def open_browser(icon=None, item=None):
    webbrowser.open(URL)


def wait_and_open_browser(timeout=30.0, interval=0.2):
    """Chờ cổng máy chủ thực sự mở (lắng nghe) rồi mới mở trình duyệt."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if is_port_in_use("127.0.0.1", PORT):
            # Chờ thêm một nhịp ngắn để Uvicorn sẵn sàng nhận request HTTP đầu tiên
            time.sleep(0.15)
            open_browser()
            return
        time.sleep(interval)
    safe_print(f"Cảnh báo: Sau {timeout:.0f}s vẫn chưa thấy cổng {PORT} sẵn sàng.")


def run_uvicorn():
    global server_instance
    # Import trực tiếp (không dùng chuỗi "app.main:app") để PyInstaller quét được dependency
    from app.main import app as fastapi_app

    config = uvicorn.Config(
        fastapi_app,
        host="0.0.0.0",
        port=PORT,
        reload=False,
        log_level="info",
        log_config=None,   # Bỏ cấu hình logging mặc định -> tránh đụng sys.stdout=None
    )
    server_instance = uvicorn.Server(config)
    server_instance.run()


def create_tray_image():
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (64, 64), (12, 74, 110, 255))
    draw = ImageDraw.Draw(img)
    # White medical cross in the center
    draw.rectangle((26, 12, 38, 52), fill=(255, 255, 255, 255))
    draw.rectangle((12, 26, 52, 38), fill=(255, 255, 255, 255))
    return img


def quit_app(icon, item):
    icon.stop()
    if server_instance:
        server_instance.should_exit = True
    os._exit(0)


if __name__ == "__main__":
    # 1. Kiểm tra trùng phiên bằng Windows Mutex (chính xác, không bị kẹt bởi cổng/socket)
    if not acquire_single_instance_mutex():
        show_already_running_alert()
        sys.exit(0)

    # 2. Nếu chưa có QYHaiquan chạy nhưng cổng 8888 bị phần mềm khác chiếm thì báo rõ
    if is_port_in_use():
        msg = (
            f"Cổng {PORT} đang bị một chương trình khác sử dụng.\n"
            "Vui lòng đóng chương trình đó hoặc đổi PORT trong run_server.py."
        )
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, msg, "QYHaiquan - Lỗi cổng", 0x10 | 0x1000)
        except Exception:
            safe_print(msg)
        sys.exit(1)

    safe_print("=== CHĂM SÓC SỨC KHỎE BỘ ĐỘI (QYHaiquan) ===")
    safe_print(f"Đang chạy tại: {URL}")

    t = threading.Thread(target=run_uvicorn, daemon=True)
    t.start()
    threading.Thread(target=wait_and_open_browser, daemon=True).start()

    try:
        import pystray
        icon = pystray.Icon(
            "QYHaiquan",
            create_tray_image(),
            "Chăm sóc sức khỏe bộ đội (QYHaiquan)",
            menu=pystray.Menu(
                pystray.MenuItem("Mở giao diện web", open_browser, default=True),
                pystray.MenuItem("Đăng ký KCB", lambda i, it: webbrowser.open(f"{URL}/kcb")),
                pystray.MenuItem("Nhập kho", lambda i, it: webbrowser.open(f"{URL}/nhapkho")),
                pystray.MenuItem("Quản lý danh mục", lambda i, it: webbrowser.open(f"{URL}/danhmuc")),
                pystray.MenuItem("Cấu hình hệ thống", lambda i, it: webbrowser.open(f"{URL}/cauhinh")),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Thoát", quit_app),
            ),
        )
        icon.run()
    except ImportError:
        safe_print("Lưu ý: Chưa cài pystray/Pillow nên chạy chế độ console. Chạy: pip install pystray Pillow")
        t.join()
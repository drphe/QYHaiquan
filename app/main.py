import io
import os
import re
import hashlib
import secrets
from datetime import datetime
from fastapi import FastAPI, Request, Depends, HTTPException, Form, UploadFile, File
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.database import engine, Base, get_db, SessionLocal
from app import models

Base.metadata.create_all(bind=engine)

def ensure_schema_migrations():
    from sqlalchemy import text
    with engine.connect() as conn:
        def add_col(table, col, col_type):
            cols = [r[1] for r in conn.execute(text(f"PRAGMA table_info({table})")).fetchall()]
            if col not in cols:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}"))
                conn.commit()
        add_col("dm_thuoc", "ngay_nhap", "VARCHAR(20) DEFAULT ''")
        add_col("dm_thuoc", "loai", "VARCHAR(50) DEFAULT 'Thuốc'")
        add_col("kcb_dot_kham", "gio_kham", "VARCHAR(10) DEFAULT ''")
        add_col("kcb_dot_kham", "cap_bac", "VARCHAR(50) DEFAULT ''")
        add_col("kcb_dot_kham", "chuc_vu", "VARCHAR(100) DEFAULT ''")
        add_col("kcb_dot_kham", "trieu_chung", "TEXT DEFAULT ''")
        add_col("kcb_dot_kham", "ten_icd", "VARCHAR(255) DEFAULT ''")
        add_col("kcb_dot_kham", "is_locked", "BOOLEAN DEFAULT 0")
        add_col("don_vi_config", "dia_chi", "VARCHAR(255) DEFAULT ''")
        add_col("don_vi_config", "logo_url", "VARCHAR(255) DEFAULT ''")
        add_col("kcb_dot_kham", "ma_kcb", "VARCHAR(30) DEFAULT ''")
        add_col("kcb_dot_kham", "ct_tinh_trang", "TEXT DEFAULT ''")
        add_col("kcb_dot_kham", "ct_chan_doan", "TEXT DEFAULT ''")
        add_col("kcb_dot_kham", "ct_phuong_tien", "VARCHAR(150) DEFAULT ''")
        add_col("kcb_dot_kham", "ct_thoi_gian", "VARCHAR(50) DEFAULT ''")
        add_col("kcb_dot_kham", "ct_benh_vien", "VARCHAR(255) DEFAULT ''")
        add_col("kcb_dot_kham", "ct_dung_tuyen", "BOOLEAN DEFAULT 1")
        add_col("kcb_dot_kham", "ct_bac_si", "VARCHAR(255) DEFAULT ''")
        add_col("kcb_thuoc_ct", "loai", "VARCHAR(50) DEFAULT 'Thuốc'")
        add_col("kcb_dvkt_ct", "ket_qua", "TEXT DEFAULT ''")
        add_col("kcb_dvkt_ct", "nguoi_thuc_hien", "VARCHAR(255) DEFAULT ''")
        add_col("kcb_dvkt_ct", "da_tra_kq", "BOOLEAN DEFAULT 0")
        add_col("don_vi_config", "app_author", "VARCHAR(255) DEFAULT 'Bs. Nguyễn Văn Phê'")
        add_col("don_vi_config", "app_phone", "VARCHAR(100) DEFAULT ''")
        add_col("don_vi_config", "app_version", "VARCHAR(50) DEFAULT '1.0.0'")

ensure_schema_migrations()


BASE_DIR = os.environ.get("QY_BASE_DIR", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
STATIC_DIR = os.path.join(BASE_DIR, "static")
TEMPLATES_DIR = os.path.join(BASE_DIR, "templates")
os.makedirs(STATIC_DIR, exist_ok=True)
os.makedirs(TEMPLATES_DIR, exist_ok=True)

app = FastAPI(title="Chăm sóc sức khỏe bộ đội - QYHaiquan")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
templates = Jinja2Templates(directory=TEMPLATES_DIR)

@app.middleware("http")
async def inject_branding_middleware(request: Request, call_next):
    logo_url = "/static/logo.svg"
    if not request.url.path.startswith("/static/"):
        db = SessionLocal()
        try:
            cfg = db.query(models.DonViConfig).order_by(models.DonViConfig.id.asc()).first()
            if cfg and (cfg.logo_url or "").strip():
                logo_url = cfg.logo_url.strip()
        except Exception:
            pass
        finally:
            db.close()
    request.state.logo_url = logo_url
    return await call_next(request)

# In-memory session store (reset on server restart)
SESSIONS = {}

def hash_pw(pw: str) -> str:
    return hashlib.sha256(pw.encode("utf-8")).hexdigest()

def get_current_user(request: Request):
    token = request.cookies.get("qy_session")
    if token and token in SESSIONS:
        return SESSIONS[token]
    return None

def generate_ma_kcb(db: Session, ngay_kham: str = "") -> str:
    """Tạo mã KCB dạng YYMMDD-XXXXX; XXXXX là STT tăng dần từ đầu năm dương lịch (reset mỗi năm)."""
    ds = (ngay_kham or "").strip()[:10]
    try:
        dt = datetime.strptime(ds, "%Y-%m-%d")
    except Exception:
        dt = datetime.now()
    yy = dt.strftime("%y")
    yymmdd = dt.strftime("%y%m%d")
    # Tìm số thứ tự lớn nhất trong cùng năm dương lịch (tiền tố YY)
    rows = db.query(models.KcbDotKham.ma_kcb).filter(models.KcbDotKham.ma_kcb.like(f"{yy}%-%")).all()
    max_seq = 0
    for (code,) in rows:
        if code and "-" in code:
            part = code.rsplit("-", 1)[-1].strip()
            if part.isdigit():
                val = int(part)
                if val > max_seq:
                    max_seq = val
    next_seq = max_seq + 1
    candidate = f"{yymmdd}-{next_seq:05d}"
    # Đảm bảo tuyệt đối không trùng mã
    while db.query(models.KcbDotKham.id).filter(models.KcbDotKham.ma_kcb == candidate).first():
        next_seq += 1
        candidate = f"{yymmdd}-{next_seq:05d}"
    return candidate

def has_chuyen_tuyen(r) -> bool:
    return bool(
        (r.ct_benh_vien or "").strip()
        or (r.ct_tinh_trang or "").strip()
        or (r.ct_chan_doan or "").strip()
        or (r.ct_phuong_tien or "").strip()
    )

def _read_three_digits_vi(n: int, full: bool) -> str:
    digits = ["không", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín"]
    tram = n // 100
    chuc = (n % 100) // 10
    donvi = n % 10
    res = []
    if tram > 0 or full:
        res.append(digits[tram] + " trăm")
    if chuc > 1:
        res.append(digits[chuc] + " mươi")
        if donvi == 1:
            res.append("mốt")
        elif donvi == 5:
            res.append("lăm")
        elif donvi > 0:
            res.append(digits[donvi])
    elif chuc == 1:
        res.append("mười")
        if donvi == 5:
            res.append("lăm")
        elif donvi > 0:
            res.append(digits[donvi])
    elif donvi > 0:
        if tram > 0 or full:
            res.append("lẻ")
        res.append(digits[donvi])
    return " ".join(res)

def number_to_vnd_words(amount: float) -> str:
    n = int(round(float(amount or 0)))
    if n == 0:
        return "Không đồng"
    if n < 0:
        return "Âm " + number_to_vnd_words(-n).lower()
    units = ["", " nghìn", " triệu", " tỷ", " nghìn tỷ", " triệu tỷ"]
    groups = []
    while n > 0:
        groups.append(n % 1000)
        n //= 1000
    parts = []
    for i in range(len(groups) - 1, -1, -1):
        g = groups[i]
        if g == 0:
            continue
        full = i < len(groups) - 1
        txt = _read_three_digits_vi(g, full)
        parts.append(txt + units[i])
    s = " ".join(parts).strip()
    return (s[0].upper() + s[1:] + " đồng chẵn") if s else "Không đồng"

def require_admin(request: Request):
    user = get_current_user(request)
    if not user:
        raise HTTPException(401, "Vui lòng đăng nhập!")
    if not user.get("is_admin"):
        raise HTTPException(403, "Chỉ quản trị viên (admin) mới có quyền thực hiện thao tác này!")
    return user

def seed_initial_data():
    db = SessionLocal()
    try:
        if not db.query(models.DonViConfig).first():
            db.add(models.DonViConfig(
                ma_don_vi_ql="HQ01",
                ten_don_vi_ql="Cục Hậu cần - Kỹ thuật Hải quân",
                ma_don_vi="VYM01",
                ten_don_vi="Viện Y học Hải quân"
            ))
        # Ensure hidden/default admin account: admin / 123456@
        admin_nv = db.query(models.NhanVien).filter_by(username="admin").first()
        if not admin_nv:
            db.add(models.NhanVien(
                ho_ten="Quản trị hệ thống",
                so_cchn="0001/CCHN-QY",
                chuc_vu="Thủ trưởng",
                so_dien_thoai="0900000000",
                username="admin",
                password_hash=hash_pw("123456@"),
                is_admin=True,
                is_active=True
            ))
        if not db.query(models.DmKho).first():
            db.add_all([
                models.DmKho(ma_kho="K1", ten_kho="Quân y (tự mua sắm)", dia_chi="Kho tổng", is_kho_tong=True, is_active=True),
                models.DmKho(ma_kho="K2", ten_kho="Kho Trạm X56", dia_chi="Nhà máy X56", is_kho_tong=False, is_active=True),
            ])
        if not db.query(models.DmIcd).first():
            db.add_all([
                models.DmIcd(ma_icd="J00", ten_icd="Viêm mũi họng cấp (cảm thường)"),
                models.DmIcd(ma_icd="J02", ten_icd="Viêm họng cấp"),
                models.DmIcd(ma_icd="K29", ten_icd="Viêm dạ dày và tá tràng"),
                models.DmIcd(ma_icd="I10", ten_icd="Tăng huyết áp vô căn"),
                models.DmIcd(ma_icd="M54", ten_icd="Đau lưng"),
            ])
        if not db.query(models.DmThuoc).first():
            db.add_all([
                models.DmThuoc(ma_thuoc="PAR500", ten_thuoc="Paracetamol 500mg", hoat_chat="Paracetamol", cach_dung="Uống 1 viên x 3 lần/ngày sau ăn", dvt="Viên", don_gia=500, ton_kho=1000, nuoc_sx="Việt Nam", lo_sx="L2026A", han_sd="2028-12-31"),
                models.DmThuoc(ma_thuoc="AMOX500", ten_thuoc="Amoxicillin 500mg", hoat_chat="Amoxicillin", cach_dung="Uống 1 viên x 2 lần/ngày", dvt="Viên", don_gia=1200, ton_kho=500, nuoc_sx="Việt Nam", lo_sx="L2026B", han_sd="2028-06-30"),
            ])
        if not db.query(models.DmDvkt).first():
            db.add_all([
                models.DmDvkt(ngay_ap_dung="2026-01-01", is_active=True, khoa_nhom="Khám bệnh", ma_dvkt="KB01", ten_dvkt="Khám nội tổng quát", phong_thuc_hien="Phòng khám 1", ten_bao_hiem="Khám bệnh", don_gia=38700, dvt="Lần", nhom_bv="Khám bệnh"),
                models.DmDvkt(ngay_ap_dung="2026-01-01", is_active=True, khoa_nhom="Xét nghiệm", ma_dvkt="XN01", ten_dvkt="Tổng phân tích tế bào máu ngoại vi", phong_thuc_hien="Khoa XN", ten_bao_hiem="Công thức máu", don_gia=45000, dvt="Lần", nhom_bv="Xét nghiệm"),
            ])
        db.commit()
    finally:
        db.close()

seed_initial_data()

# ==================== AUTH ROUTES ====================
@app.get("/login", response_class=HTMLResponse)
def page_login(request: Request):
    if get_current_user(request):
        return RedirectResponse(url="/", status_code=302)
    return templates.TemplateResponse(request=request, name="login.html", context={"error": ""})

@app.post("/login")
def do_login(request: Request, username: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    uname = username.strip()
    # Tài khoản admin ẩn mặc định: admin / 123456@
    if uname == "admin" and password == "123456@":
        user_info = {"id": 0, "username": "admin", "ho_ten": "Quản trị hệ thống", "is_admin": True}
    else:
        nv = db.query(models.NhanVien).filter_by(username=uname, is_active=True).first()
        if not nv or nv.password_hash != hash_pw(password):
            return templates.TemplateResponse(
                request=request,
                name="login.html",
                context={"error": "Sai tên đăng nhập hoặc mật khẩu!", "username": uname},
                status_code=401
            )
        user_info = {"id": nv.id, "username": nv.username, "ho_ten": nv.ho_ten, "is_admin": nv.is_admin}

    token = secrets.token_hex(24)
    SESSIONS[token] = user_info
    resp = RedirectResponse(url="/", status_code=302)
    resp.set_cookie(key="qy_session", value=token, httponly=True, samesite="lax")
    return resp

@app.get("/logout")
def do_logout(request: Request):
    token = request.cookies.get("qy_session")
    if token and token in SESSIONS:
        del SESSIONS[token]
    resp = RedirectResponse(url="/login", status_code=302)
    resp.delete_cookie("qy_session")
    return resp

# ==================== PAGE ROUTES ====================
@app.get("/", response_class=HTMLResponse)
def page_home(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    cfg = db.query(models.DonViConfig).order_by(models.DonViConfig.id.asc()).first()
    return templates.TemplateResponse(
        request=request,
        name="home_portal.html",
        context={
            "user": user,
            "ten_don_vi": ((cfg.ten_don_vi or "").strip() if cfg else "") or "Quân y đơn vị",
            "ten_don_vi_ql": (cfg.ten_don_vi_ql or "").strip() if cfg else "",
            "logo_url": ((cfg.logo_url or "").strip() if cfg else "") or "/static/logo.svg",
        }
    )

@app.get("/cauhinh", response_class=HTMLResponse)
def page_cauhinh(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    return templates.TemplateResponse(request=request, name="cauhinh.html", context={"user": user})

@app.get("/danhmuc", response_class=HTMLResponse)
def page_danhmuc(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    return templates.TemplateResponse(request=request, name="danhmuc.html", context={"user": user})

@app.get("/nhapkho", response_class=HTMLResponse)
def page_nhapkho(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    return RedirectResponse(url="/khothuoc?tab=nhapkho", status_code=302)

@app.get("/kcb", response_class=HTMLResponse)
def page_kcb(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    return templates.TemplateResponse(request=request, name="kcb.html", context={"user": user})

@app.get("/dvkt", response_class=HTMLResponse)
def page_dvkt(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    return templates.TemplateResponse(request=request, name="dvkt.html", context={"user": user})

# ==================== API: CẤU HÌNH ĐƠN VỊ ====================
@app.get("/api/donvi")
def get_donvi(db: Session = Depends(get_db)):
    cfg = db.query(models.DonViConfig).first()
    pbs = db.query(models.PhongBanTrucThuoc).order_by(models.PhongBanTrucThuoc.id.desc()).all()
    return {
        "config": {
            "ma_don_vi_ql": cfg.ma_don_vi_ql if cfg else "",
            "ten_don_vi_ql": cfg.ten_don_vi_ql if cfg else "",
            "ma_don_vi": cfg.ma_don_vi if cfg else "",
            "ten_don_vi": cfg.ten_don_vi if cfg else "",
            "dia_chi": cfg.dia_chi if cfg else "",
            "logo_url": cfg.logo_url if cfg else "",
            "app_author": (cfg.app_author if cfg and cfg.app_author else "Bs. Nguyễn Văn Phê"),
            "app_phone": (cfg.app_phone if cfg and cfg.app_phone else ""),
            "app_version": (cfg.app_version if cfg and cfg.app_version else "1.0.0"),
        },
        "phong_ban": [
            {"id": p.id, "ten_phong_ban": p.ten_phong_ban, "ten_viet_tat": p.ten_viet_tat, "ds_don_vi_cap_duoi": p.ds_don_vi_cap_duoi}
            for p in pbs
        ]
    }

@app.post("/api/donvi")
def save_donvi(data: dict, db: Session = Depends(get_db)):
    cfg = db.query(models.DonViConfig).order_by(models.DonViConfig.id.asc()).first()
    if not cfg:
        cfg = models.DonViConfig()
        db.add(cfg)
    cfg.ma_don_vi_ql = (data.get("ma_don_vi_ql") or "").strip()
    cfg.ten_don_vi_ql = (data.get("ten_don_vi_ql") or "").strip()
    cfg.ma_don_vi = (data.get("ma_don_vi") or "").strip()
    cfg.ten_don_vi = (data.get("ten_don_vi") or "").strip()
    if "dia_chi" in data:
        cfg.dia_chi = (data.get("dia_chi") or "").strip()
    if "app_author" in data:
        cfg.app_author = (data.get("app_author") or "").strip()
    if "app_phone" in data:
        cfg.app_phone = (data.get("app_phone") or "").strip()
    if "app_version" in data:
        cfg.app_version = (data.get("app_version") or "").strip()
    db.commit()
    return {"status": "ok"}

@app.post("/api/donvi/logo")
async def upload_donvi_logo(file: UploadFile = File(...), db: Session = Depends(get_db)):
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in (".png", ".jpg", ".jpeg", ".svg", ".webp", ".gif"):
        raise HTTPException(400, "Chỉ hỗ trợ định dạng ảnh PNG, JPG, SVG, WEBP, GIF!")
    data_bytes = await file.read()
    if not data_bytes:
        raise HTTPException(400, "Tệp ảnh rỗng!")
    if len(data_bytes) > 5 * 1024 * 1024:
        raise HTTPException(400, "Kích thước logo tối đa 5MB!")
    # Xóa các logo cũ nếu khác phần mở rộng
    for old_name in os.listdir(STATIC_DIR):
        if old_name.startswith("unit_logo."):
            try:
                os.remove(os.path.join(STATIC_DIR, old_name))
            except Exception:
                pass
    filename = f"unit_logo{ext}"
    save_path = os.path.join(STATIC_DIR, filename)
    with open(save_path, "wb") as out_f:
        out_f.write(data_bytes)
    logo_url = f"/static/{filename}?v={int(datetime.now().timestamp())}"
    cfg = db.query(models.DonViConfig).first()
    if not cfg:
        cfg = models.DonViConfig()
        db.add(cfg)
    cfg.logo_url = logo_url
    db.commit()
    return {"status": "ok", "logo_url": logo_url}

@app.delete("/api/donvi/logo")
def delete_donvi_logo(db: Session = Depends(get_db)):
    for old_name in os.listdir(STATIC_DIR):
        if old_name.startswith("unit_logo."):
            try:
                os.remove(os.path.join(STATIC_DIR, old_name))
            except Exception:
                pass
    cfg = db.query(models.DonViConfig).first()
    if cfg:
        cfg.logo_url = ""
        db.commit()
    return {"status": "ok"}

@app.post("/api/phongban")
def save_phongban(data: dict, db: Session = Depends(get_db)):
    pb_id = data.get("id")
    if pb_id:
        pb = db.query(models.PhongBanTrucThuoc).get(pb_id)
        if not pb:
            raise HTTPException(404)
    else:
        pb = models.PhongBanTrucThuoc()
        db.add(pb)
    pb.ten_phong_ban = data.get("ten_phong_ban", "")
    pb.ten_viet_tat = data.get("ten_viet_tat", "")
    pb.ds_don_vi_cap_duoi = data.get("ds_don_vi_cap_duoi", "")
    db.commit()
    return {"status": "ok", "id": pb.id}

@app.delete("/api/phongban/{pb_id}")
def delete_phongban(pb_id: int, db: Session = Depends(get_db)):
    pb = db.query(models.PhongBanTrucThuoc).get(pb_id)
    if pb:
        db.delete(pb)
        db.commit()
    return {"status": "ok"}

# ==================== API: NHÂN VIÊN ====================
@app.get("/api/nhanvien")
def list_nhanvien(db: Session = Depends(get_db)):
    rows = db.query(models.NhanVien).order_by(models.NhanVien.id.asc()).all()
    return [
        {
            "id": r.id, "ho_ten": r.ho_ten, "so_cchn": r.so_cchn, "chuc_vu": r.chuc_vu,
            "so_dien_thoai": r.so_dien_thoai, "username": r.username,
            "is_admin": r.is_admin, "is_active": r.is_active
        }
        for r in rows
    ]

@app.post("/api/nhanvien")
def save_nhanvien(request: Request, data: dict, db: Session = Depends(get_db)):
    require_admin(request)
    nv_id = data.get("id")
    ho_ten = (data.get("ho_ten") or "").strip()
    username = (data.get("username") or "").strip()
    if not ho_ten:
        raise HTTPException(400, "Vui lòng nhập Họ và tên cán bộ/nhân viên!")
    if nv_id:
        nv = db.query(models.NhanVien).get(nv_id)
        if not nv:
            raise HTTPException(404)
        nv.ho_ten = ho_ten
        nv.so_cchn = (data.get("so_cchn") or "").strip()
        nv.chuc_vu = (data.get("chuc_vu") or "").strip()
        nv.so_dien_thoai = (data.get("so_dien_thoai") or "").strip()
        if username:
            dup = db.query(models.NhanVien).filter(models.NhanVien.username == username, models.NhanVien.id != nv.id).first()
            if dup:
                raise HTTPException(400, "Tên đăng nhập đã tồn tại")
            nv.username = username
        if data.get("password"):
            nv.password_hash = hash_pw(data["password"])
    else:
        if not username:
            raise HTTPException(400, "Vui lòng nhập Tên đăng nhập!")
        if db.query(models.NhanVien).filter_by(username=username).first():
            raise HTTPException(400, "Tên đăng nhập đã tồn tại")
        nv = models.NhanVien(
            ho_ten=ho_ten,
            so_cchn=(data.get("so_cchn") or "").strip(),
            chuc_vu=(data.get("chuc_vu") or "").strip(),
            so_dien_thoai=(data.get("so_dien_thoai") or "").strip(),
            username=username,
            password_hash=hash_pw(data.get("password") or "123456"),
            is_admin=bool(data.get("is_admin", False)),
            is_active=bool(data.get("is_active", True)),
        )
        db.add(nv)
    db.commit()
    return {"status": "ok", "id": nv.id}

@app.post("/api/nhanvien/{nv_id}/toggle")
def toggle_nhanvien(request: Request, nv_id: int, data: dict, db: Session = Depends(get_db)):
    require_admin(request)
    nv = db.query(models.NhanVien).get(nv_id)
    if not nv:
        raise HTTPException(404)
    if "is_admin" in data:
        nv.is_admin = bool(data["is_admin"])
    if "is_active" in data:
        nv.is_active = bool(data["is_active"])
    db.commit()
    return {"status": "ok"}

@app.post("/api/nhanvien/{nv_id}/reset-pw")
def reset_pw_nhanvien(request: Request, nv_id: int, db: Session = Depends(get_db)):
    require_admin(request)
    nv = db.query(models.NhanVien).get(nv_id)
    if not nv:
        raise HTTPException(404)
    nv.password_hash = hash_pw("123456")
    db.commit()
    return {"status": "ok", "msg": "Đã reset mật khẩu về 123456"}

@app.delete("/api/nhanvien/{nv_id}")
def delete_nhanvien(request: Request, nv_id: int, db: Session = Depends(get_db)):
    user = require_admin(request)
    nv = db.query(models.NhanVien).get(nv_id)
    if not nv:
        raise HTTPException(404, "Không tìm thấy cán bộ/nhân viên")
    if nv.username == "admin":
        raise HTTPException(400, "Không thể xóa tài khoản admin mặc định!")
    if user.get("id") == nv.id:
        raise HTTPException(400, "Không thể tự xóa tài khoản đang đăng nhập!")
    db.delete(nv)
    db.commit()
    return {"status": "ok"}

# ==================== API: DANH MỤC KHO ====================
@app.get("/api/dm/kho")
def list_kho(q: str = "", db: Session = Depends(get_db)):
    query = db.query(models.DmKho)
    if q:
        like = f"%{q}%"
        query = query.filter((models.DmKho.ma_kho.ilike(like)) | (models.DmKho.ten_kho.ilike(like)))
    rows = query.order_by(models.DmKho.id.desc()).all()
    return [
        {"id": r.id, "ma_kho": r.ma_kho, "ten_kho": r.ten_kho, "dia_chi": r.dia_chi,
         "is_kho_tong": r.is_kho_tong, "ly_do": r.ly_do, "is_active": r.is_active}
        for r in rows
    ]

@app.post("/api/dm/kho")
def save_kho(data: dict, db: Session = Depends(get_db)):
    kid = data.get("id")
    if kid:
        k = db.query(models.DmKho).get(kid)
        if not k: raise HTTPException(404)
    else:
        k = models.DmKho()
        db.add(k)
    k.ma_kho = data.get("ma_kho", "")
    k.ten_kho = data.get("ten_kho", "")
    k.dia_chi = data.get("dia_chi", "")
    k.is_kho_tong = bool(data.get("is_kho_tong", False))
    k.ly_do = data.get("ly_do", "")
    k.is_active = bool(data.get("is_active", True))
    db.commit()
    return {"status": "ok", "id": k.id}

@app.delete("/api/dm/kho/{kid}")
def delete_kho(kid: int, db: Session = Depends(get_db)):
    k = db.query(models.DmKho).get(kid)
    if k:
        db.delete(k)
        db.commit()
    return {"status": "ok"}

# ==================== API: DANH MỤC DVKT ====================
@app.get("/api/dm/dvkt")
def list_dvkt(status: str = "all", ngay: str = "", ma: str = "", phong: str = "", db: Session = Depends(get_db)):
    query = db.query(models.DmDvkt)
    if status == "active":
        query = query.filter(models.DmDvkt.is_active == True)
    elif status == "inactive":
        query = query.filter(models.DmDvkt.is_active == False)
    if ngay:
        query = query.filter(models.DmDvkt.ngay_ap_dung == ngay)
    if ma:
        query = query.filter((models.DmDvkt.ma_dvkt.ilike(f"%{ma}%")) | (models.DmDvkt.ten_dvkt.ilike(f"%{ma}%")))
    if phong:
        query = query.filter(models.DmDvkt.phong_thuc_hien.ilike(f"%{phong}%"))
    rows = query.order_by(models.DmDvkt.id.desc()).all()
    return [
        {
            "id": r.id, "ngay_ap_dung": r.ngay_ap_dung, "is_active": r.is_active,
            "khoa_nhom": r.khoa_nhom, "ma_dvkt": r.ma_dvkt, "ten_dvkt": r.ten_dvkt,
            "phong_thuc_hien": r.phong_thuc_hien, "ten_bao_hiem": r.ten_bao_hiem,
            "don_gia": r.don_gia, "dvt": r.dvt, "nhom_bv": r.nhom_bv
        }
        for r in rows
    ]

@app.post("/api/dm/dvkt")
def save_dvkt(data: dict, db: Session = Depends(get_db)):
    did = data.get("id")
    if did:
        d = db.query(models.DmDvkt).get(did)
        if not d: raise HTTPException(404)
    else:
        d = models.DmDvkt()
        db.add(d)
    d.ngay_ap_dung = data.get("ngay_ap_dung", datetime.now().strftime("%Y-%m-%d"))
    d.is_active = bool(data.get("is_active", True))
    d.khoa_nhom = data.get("khoa_nhom", "")
    d.ma_dvkt = data.get("ma_dvkt", "")
    d.ten_dvkt = data.get("ten_dvkt", "")
    d.phong_thuc_hien = data.get("phong_thuc_hien", "")
    d.ten_bao_hiem = data.get("ten_bao_hiem", "")
    d.don_gia = float(data.get("don_gia") or 0)
    d.dvt = data.get("dvt", "Lần")
    d.nhom_bv = data.get("nhom_bv", "")
    db.commit()
    return {"status": "ok", "id": d.id}

@app.delete("/api/dm/dvkt/{did}")
def delete_dvkt(did: int, db: Session = Depends(get_db)):
    d = db.query(models.DmDvkt).get(did)
    if d:
        db.delete(d)
        db.commit()
    return {"status": "ok"}

# ==================== API: NƠI ĐK KCB BAN ĐẦU ====================
@app.get("/api/dm/noidk")
def list_noidk(q: str = "", db: Session = Depends(get_db)):
    query = db.query(models.DmNoiDkKcb)
    if q:
        like = f"%{q}%"
        query = query.filter((models.DmNoiDkKcb.ma_noi_dk.ilike(like)) | (models.DmNoiDkKcb.ten_noi_dk.ilike(like)))
    rows = query.order_by(models.DmNoiDkKcb.id.desc()).all()
    return [{"id": r.id, "ma_noi_dk": r.ma_noi_dk, "ten_noi_dk": r.ten_noi_dk, "is_dung_tuyen": r.is_dung_tuyen} for r in rows]

@app.post("/api/dm/noidk")
def save_noidk(data: dict, db: Session = Depends(get_db)):
    nid = data.get("id")
    if nid:
        n = db.query(models.DmNoiDkKcb).get(nid)
        if not n: raise HTTPException(404)
    else:
        n = models.DmNoiDkKcb()
        db.add(n)
    n.ma_noi_dk = data.get("ma_noi_dk", "")
    n.ten_noi_dk = data.get("ten_noi_dk", "")
    n.is_dung_tuyen = bool(data.get("is_dung_tuyen", True))
    db.commit()
    return {"status": "ok", "id": n.id}

@app.delete("/api/dm/noidk/{nid}")
def delete_noidk(nid: int, db: Session = Depends(get_db)):
    n = db.query(models.DmNoiDkKcb).get(nid)
    if n:
        db.delete(n)
        db.commit()
    return {"status": "ok"}

# ==================== API: THUỐC & ICD ====================
@app.get("/api/dm/thuoc")
def list_thuoc(q: str = "", db: Session = Depends(get_db)):
    query = db.query(models.DmThuoc)
    if q:
        like = f"%{q}%"
        query = query.filter((models.DmThuoc.ten_thuoc.ilike(like)) | (models.DmThuoc.hoat_chat.ilike(like)))
    rows = query.all()
    return [
        {"id": r.id, "ma_thuoc": r.ma_thuoc, "loai": r.loai or "Thuốc", "ten_thuoc": r.ten_thuoc, "hoat_chat": r.hoat_chat,
         "cach_dung": r.cach_dung, "dvt": r.dvt, "don_gia": r.don_gia, "ton_kho": r.ton_kho,
         "nuoc_sx": r.nuoc_sx, "lo_sx": r.lo_sx, "han_sd": r.han_sd}
        for r in rows
    ]

@app.get("/api/dm/icd")
def list_icd(q: str = "", db: Session = Depends(get_db)):
    query = db.query(models.DmIcd)
    if q:
        like = f"%{q}%"
        query = query.filter((models.DmIcd.ma_icd.ilike(like)) | (models.DmIcd.ten_icd.ilike(like)))
    rows = query.limit(50).all()
    return [{"id": r.id, "ma_icd": r.ma_icd, "ten_icd": r.ten_icd} for r in rows]

# ==================== API: PHIẾU NHẬP KHO ====================
@app.get("/api/nhapkho")
def list_phieunhap(db: Session = Depends(get_db)):
    rows = db.query(models.PhieuNhapKho).order_by(models.PhieuNhapKho.id.desc()).all()
    return [
        {"id": r.id, "so_ct": r.so_ct, "ngay_thang": r.ngay_thang, "kho_nhap_ten": r.kho_nhap_ten,
         "nha_cung_cap": r.nha_cung_cap, "tong_tt": r.tong_tt, "ghi_chu": r.ghi_chu}
        for r in rows
    ]

@app.post("/api/nhapkho")
def save_phieunhap(data: dict, db: Session = Depends(get_db)):
    ngay_nhap_val = (data.get("ngay_thang") or "").strip() or datetime.now().strftime("%Y-%m-%d")
    phieu = models.PhieuNhapKho(
        kho_nhap_ten=data.get("kho_nhap_ten", ""),
        loai_nhap=data.get("loai_nhap", "Nhập kho"),
        so_ct=data.get("so_ct", ""),
        theo_hoa_don=bool(data.get("theo_hoa_don", False)),
        so_hoa_don=data.get("so_hoa_don", ""),
        ngay_thang=ngay_nhap_val,
        gio_phut=data.get("gio_phut", ""),
        ngay_hoa_don=data.get("ngay_hoa_don", ""),
        nguoi_nhap_hang=data.get("nguoi_nhap_hang", ""),
        dia_chi_nhap=data.get("dia_chi_nhap", ""),
        nha_cung_cap=data.get("nha_cung_cap", ""),
        dia_chi_ncc=data.get("dia_chi_ncc", ""),
        nguoi_lap_phieu=data.get("nguoi_lap_phieu", ""),
        tt_don_vi=data.get("tt_don_vi", ""),
        ghi_chu=data.get("ghi_chu", ""),
        nguoi_nhan=data.get("nguoi_nhan", ""),
    )
    tong = 0.0
    for item in data.get("items", []):
        ten = item.get("ten_hang", "").strip()
        if not ten: continue
        sl = float(item.get("so_luong") or 0)
        dg = float(item.get("don_gia_sau_thue") or 0)
        tt = sl * dg
        tong += tt
        loai_val = (item.get("loai") or "Thuốc").strip() or "Thuốc"
        ct = models.PhieuNhapKhoCT(
            loai=loai_val,
            ten_hang=ten,
            hoat_chat=item.get("hoat_chat", ""),
            cach_dung=item.get("cach_dung", ""),
            dvt=item.get("dvt", "Viên"),
            so_luong=sl,
            don_gia_sau_thue=dg,
            thanh_tien=tt,
            nuoc_sx=item.get("nuoc_sx", ""),
            lo_sx=item.get("lo_sx", ""),
            han_sd=item.get("han_sd", ""),
        )
        phieu.chi_tiet.append(ct)
        thuoc = db.query(models.DmThuoc).filter(models.DmThuoc.ten_thuoc == ten).first()
        if thuoc:
            thuoc.loai = loai_val
            thuoc.ton_kho = float(thuoc.ton_kho or 0) + sl
            thuoc.don_gia = dg if dg > 0 else thuoc.don_gia
            thuoc.ngay_nhap = ngay_nhap_val
            thuoc.han_sd = item.get("han_sd", "") or thuoc.han_sd
        else:
            db.add(models.DmThuoc(
                loai=loai_val,
                ten_thuoc=ten, hoat_chat=item.get("hoat_chat", ""),
                cach_dung=item.get("cach_dung", ""), dvt=item.get("dvt", "Viên"),
                don_gia=dg, ton_kho=sl, nuoc_sx=item.get("nuoc_sx", ""),
                lo_sx=item.get("lo_sx", ""), han_sd=item.get("han_sd", ""),
                ngay_nhap=ngay_nhap_val
            ))
    phieu.tong_tt = tong
    db.add(phieu)
    db.commit()
    return {"status": "ok", "id": phieu.id, "tong_tt": tong}

@app.post("/api/donvi/app-info")
def save_app_info(data: dict, db: Session = Depends(get_db)):
    cfg = db.query(models.DonViConfig).order_by(models.DonViConfig.id.asc()).first()
    if not cfg:
        cfg = models.DonViConfig()
        db.add(cfg)
    cfg.app_author = (data.get("app_author") or "").strip()
    cfg.app_phone = (data.get("app_phone") or "").strip()
    cfg.app_version = (data.get("app_version") or "").strip()
    db.commit()
    return {"status": "ok"}

# ==================== API: ĐƠN THUỐC MẪU & DANH MỤC DVKT MẪU ====================
@app.get("/api/donthuoc-mau")
def list_donthuoc_mau(q: str = "", db: Session = Depends(get_db)):
    query = db.query(models.DonThuocMau)
    if q and q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(
            (models.DonThuocMau.ten_benh.ilike(like)) | (models.DonThuocMau.ghi_chu.ilike(like))
        )
    rows = query.order_by(models.DonThuocMau.ten_benh.asc()).all()
    return [
        {
            "id": r.id,
            "ten_benh": r.ten_benh,
            "ghi_chu": r.ghi_chu or "",
            "chi_tiet": [
                {
                    "id": c.id,
                    "loai": c.loai or "Thuốc",
                    "ten_thuoc": c.ten_thuoc,
                    "dvt": c.dvt or "Viên",
                    "so_luong": c.so_luong if c.so_luong is not None else 1,
                    "cach_dung": c.cach_dung or "",
                }
                for c in r.chi_tiet
            ],
        }
        for r in rows
    ]

@app.post("/api/donthuoc-mau")
def save_donthuoc_mau(data: dict, db: Session = Depends(get_db)):
    ten_benh = (data.get("ten_benh") or "").strip()
    if not ten_benh:
        raise HTTPException(400, "Vui lòng nhập tên bệnh / tên đơn thuốc mẫu!")
    mau_id = data.get("id")
    if mau_id:
        m = db.query(models.DonThuocMau).get(int(mau_id))
        if not m:
            raise HTTPException(404, "Không tìm thấy đơn thuốc mẫu!")
        m.chi_tiet.clear()
    else:
        m = models.DonThuocMau()
        db.add(m)
    m.ten_benh = ten_benh
    m.ghi_chu = (data.get("ghi_chu") or "").strip()
    for c in data.get("chi_tiet", []):
        ten_th = (c.get("ten_thuoc") or "").strip()
        if not ten_th:
            continue
        m.chi_tiet.append(models.DonThuocMauCT(
            loai=(c.get("loai") or "Thuốc").strip() or "Thuốc",
            ten_thuoc=ten_th,
            dvt=(c.get("dvt") or "Viên").strip(),
            so_luong=float(c.get("so_luong") or 1),
            cach_dung=(c.get("cach_dung") or "").strip(),
        ))
    db.commit()
    return {"status": "ok", "id": m.id}

@app.delete("/api/donthuoc-mau/{mau_id}")
def delete_donthuoc_mau(mau_id: int, db: Session = Depends(get_db)):
    m = db.query(models.DonThuocMau).get(mau_id)
    if not m:
        raise HTTPException(404, "Không tìm thấy đơn thuốc mẫu!")
    db.delete(m)
    db.commit()
    return {"status": "ok"}

@app.get("/api/dvkt-mau")
def list_dvkt_mau(q: str = "", db: Session = Depends(get_db)):
    query = db.query(models.DvktMau)
    if q and q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(
            (models.DvktMau.ten_mau.ilike(like)) | (models.DvktMau.ghi_chu.ilike(like))
        )
    rows = query.order_by(models.DvktMau.ten_mau.asc()).all()
    return [
        {
            "id": r.id,
            "ten_mau": r.ten_mau,
            "ghi_chu": r.ghi_chu or "",
            "chi_tiet": [
                {
                    "id": c.id,
                    "ma_dvkt": c.ma_dvkt or "",
                    "ten_dvkt": c.ten_dvkt,
                    "dvt": c.dvt or "Lần",
                    "so_luong": c.so_luong if c.so_luong is not None else 1,
                }
                for c in r.chi_tiet
            ],
        }
        for r in rows
    ]

@app.post("/api/dvkt-mau")
def save_dvkt_mau(data: dict, db: Session = Depends(get_db)):
    ten_mau = (data.get("ten_mau") or "").strip()
    if not ten_mau:
        raise HTTPException(400, "Vui lòng nhập tên danh mục DVKT mẫu!")
    mau_id = data.get("id")
    if mau_id:
        m = db.query(models.DvktMau).get(int(mau_id))
        if not m:
            raise HTTPException(404, "Không tìm thấy danh mục DVKT mẫu!")
        m.chi_tiet.clear()
    else:
        m = models.DvktMau()
        db.add(m)
    m.ten_mau = ten_mau
    m.ghi_chu = (data.get("ghi_chu") or "").strip()
    for c in data.get("chi_tiet", []):
        ten_dv = (c.get("ten_dvkt") or "").strip()
        if not ten_dv:
            continue
        m.chi_tiet.append(models.DvktMauCT(
            ma_dvkt=(c.get("ma_dvkt") or "").strip(),
            ten_dvkt=ten_dv,
            dvt=(c.get("dvt") or "Lần").strip(),
            so_luong=float(c.get("so_luong") or 1),
        ))
    db.commit()
    return {"status": "ok", "id": m.id}

@app.delete("/api/dvkt-mau/{mau_id}")
def delete_dvkt_mau(mau_id: int, db: Session = Depends(get_db)):
    m = db.query(models.DvktMau).get(mau_id)
    if not m:
        raise HTTPException(404, "Không tìm thấy danh mục DVKT mẫu!")
    db.delete(m)
    db.commit()
    return {"status": "ok"}

# ==================== API: ĐĂNG KÝ KCB ====================
@app.get("/api/kcb")
def list_kcb(ngay: str = "", from_date: str = "", to_date: str = "", q: str = "", db: Session = Depends(get_db)):
    query = db.query(models.KcbDotKham)
    if from_date:
        query = query.filter(models.KcbDotKham.ngay_kham >= from_date)
    if to_date:
        query = query.filter(models.KcbDotKham.ngay_kham <= to_date)
    if not from_date and not to_date and ngay:
        query = query.filter(models.KcbDotKham.ngay_kham == ngay)
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(
            (models.KcbDotKham.ma_kcb.ilike(like))
            | (models.KcbDotKham.ho_ten_bn.ilike(like))
            | (models.KcbDotKham.don_vi_bn.ilike(like))
        )
    rows = query.order_by(models.KcbDotKham.id.desc()).all()
    return [
        {"id": r.id, "ma_kcb": r.ma_kcb or "", "ngay_kham": r.ngay_kham, "ho_ten_bn": r.ho_ten_bn, "nam_sinh": r.nam_sinh,
         "don_vi_bn": r.don_vi_bn, "bac_si_ten": r.bac_si_ten, "ma_icd": r.ma_icd,
         "chan_doan": r.chan_doan, "tong_cong": r.tong_cong, "is_locked": bool(r.is_locked), "has_chuyen_tuyen": has_chuyen_tuyen(r), "gio_kham": r.gio_kham or ""}
        for r in rows
    ]

@app.get("/api/kcb/next-code")
def get_next_ma_kcb(ngay: str = "", db: Session = Depends(get_db)):
    return {"ma_kcb": generate_ma_kcb(db, ngay)}

@app.post("/api/kcb")
def save_kcb(data: dict, db: Session = Depends(get_db)):
    kid = data.get("id")
    if kid:
        dk = db.query(models.KcbDotKham).get(kid)
        if not dk:
            raise HTTPException(404)
        if has_chuyen_tuyen(dk):
            raise HTTPException(400, "Bệnh nhân đã chuyển tuyến! Vui lòng hủy chuyển tuyến và mở hồ sơ trước khi sửa.")
        if dk.is_locked:
            raise HTTPException(400, "Hồ sơ đang bị khóa, không thể sửa!")
        # Chặn xóa DVKT đã trả kết quả bên Đăng ký DVKT
        incoming_ids = {int(x["id"]) for x in data.get("dvkt", []) if x.get("id")}
        incoming_names = {(x.get("ten_dvkt") or "").strip().lower() for x in data.get("dvkt", []) if (x.get("ten_dvkt") or "").strip()}
        for old_d in dk.dvkt_ct:
            if old_d.da_tra_kq:
                if (old_d.id not in incoming_ids) and ((old_d.ten_dvkt or "").strip().lower() not in incoming_names):
                    raise HTTPException(
                        400,
                        f"DVKT '{old_d.ten_dvkt}' đã trả kết quả bên Đăng ký DVKT! Vui lòng qua Đăng ký DVKT nhấn 'Hủy phiếu' trước khi xóa."
                    )
        # Lưu tạm kết quả, người thực hiện & trạng thái trả KQ cũ để không mất khi sửa hồ sơ ở trang KCB
        old_dvkt_by_id = {d.id: (d.ket_qua or "", d.nguoi_thuc_hien or "", bool(d.da_tra_kq)) for d in dk.dvkt_ct if d.id}
        old_dvkt_by_name = {(d.ten_dvkt or "").strip().lower(): (d.ket_qua or "", d.nguoi_thuc_hien or "", bool(d.da_tra_kq)) for d in dk.dvkt_ct}
        # Hoàn lại tồn kho cho các thuốc đã kê trước đó trước khi cập nhật đơn mới
        for old_t in dk.thuoc_ct:
            old_ten = (old_t.ten_thuoc or "").strip()
            if old_ten:
                tm = db.query(models.DmThuoc).filter(models.DmThuoc.ten_thuoc == old_ten).first()
                if tm:
                    tm.ton_kho = float(tm.ton_kho or 0) + float(old_t.so_luong or 0)
        dk.thuoc_ct.clear()
        dk.dvkt_ct.clear()
    else:
        old_dvkt_by_id = {}
        old_dvkt_by_name = {}
        dk = models.KcbDotKham()
        db.add(dk)
    dk.ngay_kham = (data.get("ngay_kham") or "").strip() or datetime.now().strftime("%Y-%m-%d")
    if not (dk.ma_kcb or "").strip():
        dk.ma_kcb = generate_ma_kcb(db, dk.ngay_kham)
    dk.gio_kham = data.get("gio_kham", "")
    dk.ho_ten_bn = data.get("ho_ten_bn", "")
    dk.nam_sinh = data.get("nam_sinh", "")
    dk.gioi_tinh = data.get("gioi_tinh", "Nam")
    dk.cap_bac = data.get("cap_bac", "")
    dk.chuc_vu = data.get("chuc_vu", "")
    dk.cap_bac_chuc_vu = f"{dk.cap_bac} {dk.chuc_vu}".strip()
    dk.don_vi_bn = data.get("don_vi_bn", "")
    dk.so_the_bhyt = data.get("so_the_bhyt", "")
    dk.noi_dk_kcb_ten = data.get("noi_dk_kcb_ten", "")
    dk.dung_tuyen = bool(data.get("dung_tuyen", True))
    dk.trieu_chung = data.get("trieu_chung", "")
    dk.bac_si_ten = data.get("bac_si_ten", "")
    dk.ma_icd = data.get("ma_icd", "")
    dk.ten_icd = data.get("ten_icd", "")
    dk.chan_doan = data.get("chan_doan", "")
    dk.ghi_chu = data.get("ghi_chu", "")
    t_thuoc = 0.0
    for t in data.get("thuoc", []):
        ten_th = (t.get("ten_thuoc") or "").strip()
        if not ten_th: continue
        sl = float(t.get("so_luong") or 0)
        dg = float(t.get("don_gia") or 0)
        tt = sl * dg
        t_thuoc += tt
        tm = db.query(models.DmThuoc).filter(models.DmThuoc.ten_thuoc == ten_th).first()
        if tm:
            tm.ton_kho = float(tm.ton_kho or 0) - sl
        loai_val = (t.get("loai") or "").strip() or ((tm.loai if tm and tm.loai else "").strip()) or "Thuốc"
        dk.thuoc_ct.append(models.KcbThuocCT(
            thuoc_id=tm.id if tm else None,
            loai=loai_val,
            ten_thuoc=ten_th, dvt=t.get("dvt", ""), cach_dung=t.get("cach_dung", ""),
            so_luong=sl, don_gia=dg, thanh_tien=tt
        ))
    t_dvkt = 0.0
    for d in data.get("dvkt", []):
        ten_dv = (d.get("ten_dvkt") or "").strip()
        if not ten_dv: continue
        sl = float(d.get("so_luong") or 0)
        dg = float(d.get("don_gia") or 0)
        tt = sl * dg
        t_dvkt += tt
        d_id = int(d["id"]) if d.get("id") else None
        prev_kq, prev_nth, prev_dtk = old_dvkt_by_id.get(d_id, old_dvkt_by_name.get(ten_dv.lower(), ("", "", False)))
        kq = d.get("ket_qua") if d.get("ket_qua") is not None else prev_kq
        nth = d.get("nguoi_thuc_hien") if d.get("nguoi_thuc_hien") is not None else prev_nth
        dtk = prev_dtk or bool(d.get("da_tra_kq", False))
        dk.dvkt_ct.append(models.KcbDvktCT(
            ma_dvkt=d.get("ma_dvkt", ""), ten_dvkt=ten_dv, dvt=d.get("dvt", ""),
            so_luong=sl, don_gia=dg, thanh_tien=tt,
            ket_qua=(kq or "").strip(), nguoi_thuc_hien=(nth or "").strip(),
            da_tra_kq=dtk
        ))
    dk.tong_tien_thuoc = t_thuoc
    dk.tong_tien_dvkt = t_dvkt
    dk.tong_cong = t_thuoc + t_dvkt
    db.commit()
    return {"status": "ok", "id": dk.id, "ma_kcb": dk.ma_kcb, "tong_cong": dk.tong_cong}

# ==================== API: ĐĂNG KÝ & TRẢ KẾT QUẢ DVKT ====================
@app.get("/api/dvkt/patients")
def list_dvkt_open_patients(q: str = "", from_date: str = "", to_date: str = "", db: Session = Depends(get_db)):
    query = db.query(models.KcbDotKham).filter(
        (models.KcbDotKham.is_locked == False) | (models.KcbDotKham.is_locked == None)
    )
    if from_date:
        query = query.filter(models.KcbDotKham.ngay_kham >= from_date)
    if to_date:
        query = query.filter(models.KcbDotKham.ngay_kham <= to_date)
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(
            (models.KcbDotKham.ma_kcb.ilike(like))
            | (models.KcbDotKham.ho_ten_bn.ilike(like))
            | (models.KcbDotKham.don_vi_bn.ilike(like))
        )
    rows = query.order_by(models.KcbDotKham.id.desc()).all()
    out = []
    for r in rows:
        if has_chuyen_tuyen(r):
            continue
        out.append({
            "id": r.id,
            "ma_kcb": r.ma_kcb or "",
            "ngay_kham": r.ngay_kham or "",
            "ho_ten_bn": r.ho_ten_bn or "",
            "nam_sinh": r.nam_sinh or "",
            "don_vi_bn": r.don_vi_bn or "",
            "so_dvkt": len(r.dvkt_ct),
            "da_co_kq": sum(1 for d in r.dvkt_ct if (d.ket_qua or "").strip()),
            "da_tra_kq_count": sum(1 for d in r.dvkt_ct if bool(d.da_tra_kq)),
        })
    return out

@app.get("/api/dvkt/{kcb_id}")
def get_dvkt_patient_detail(kcb_id: int, db: Session = Depends(get_db)):
    r = db.query(models.KcbDotKham).get(kcb_id)
    if not r:
        raise HTTPException(404, "Không tìm thấy hồ sơ KCB")
    icd_codes = [x.strip() for x in re.split(r"[;,]+", r.ma_icd or "") if x.strip()]
    icd_names = [x.strip() for x in re.split(r"[;,]+", r.ten_icd or "") if x.strip()]
    icd_parts = []
    for idx_i, code in enumerate(icd_codes):
        nm = icd_names[idx_i] if idx_i < len(icd_names) else ""
        icd_parts.append(f"{code} - {nm}" if nm else code)
    if not icd_codes and r.ten_icd:
        icd_parts.append(r.ten_icd.strip())
    icd_text = "; ".join(icd_parts)
    bs_cd = (r.chan_doan or "").strip()
    if icd_text and bs_cd:
        chandoan_full = f"{icd_text} ({bs_cd})"
    elif bs_cd:
        chandoan_full = bs_cd
    else:
        chandoan_full = icd_text
    return {
        "id": r.id,
        "ma_kcb": r.ma_kcb or "",
        "ngay_kham": r.ngay_kham or "",
        "ho_ten_bn": r.ho_ten_bn or "",
        "nam_sinh": r.nam_sinh or "",
        "gioi_tinh": r.gioi_tinh or "",
        "don_vi_bn": r.don_vi_bn or "",
        "chan_doan": chandoan_full,
        "is_locked": bool(r.is_locked),
        "has_chuyen_tuyen": has_chuyen_tuyen(r),
        "has_returned": any(bool(d.da_tra_kq) for d in r.dvkt_ct),
        "dvkt": [
            {
                "id": d.id,
                "ma_dvkt": d.ma_dvkt or "",
                "ten_dvkt": d.ten_dvkt or "",
                "dvt": d.dvt or "Lần",
                "so_luong": d.so_luong if d.so_luong is not None else 1,
                "don_gia": d.don_gia or 0,
                "thanh_tien": d.thanh_tien or 0,
                "ket_qua": d.ket_qua or "",
                "nguoi_thuc_hien": d.nguoi_thuc_hien or "",
                "da_tra_kq": bool(d.da_tra_kq),
            }
            for d in r.dvkt_ct
        ],
    }

@app.post("/api/dvkt/{kcb_id}")
def save_dvkt_results(kcb_id: int, data: dict, db: Session = Depends(get_db)):
    r = db.query(models.KcbDotKham).get(kcb_id)
    if not r:
        raise HTTPException(404, "Không tìm thấy hồ sơ KCB")
    if has_chuyen_tuyen(r):
        raise HTTPException(400, "Bệnh nhân đã chuyển tuyến! Không thể cập nhật DVKT.")
    if r.is_locked:
        raise HTTPException(400, "Hồ sơ đã đóng, không thể sửa DVKT!")
    action = (data.get("action") or "save").strip().lower()  # "save" hoặc "return"
    mark_returned = (action == "return")
    items = data.get("dvkt", [])
    existing_by_id = {d.id: d for d in r.dvkt_ct}
    kept_ids = set()
    t_dvkt = 0.0
    for d in items:
        ten_dv = (d.get("ten_dvkt") or "").strip()
        if not ten_dv:
            continue
        sl = float(d.get("so_luong") or 0)
        dg = float(d.get("don_gia") or 0)
        tt = sl * dg
        t_dvkt += tt
        d_id = d.get("id")
        if d_id and int(d_id) in existing_by_id:
            row = existing_by_id[int(d_id)]
            row.ma_dvkt = (d.get("ma_dvkt") or row.ma_dvkt or "").strip()
            row.ten_dvkt = ten_dv
            row.dvt = (d.get("dvt") or row.dvt or "Lần").strip()
            row.so_luong = sl
            row.don_gia = dg
            row.thanh_tien = tt
            row.ket_qua = (d.get("ket_qua") or "").strip()
            row.nguoi_thuc_hien = (d.get("nguoi_thuc_hien") or "").strip()
            if mark_returned:
                row.da_tra_kq = True
            kept_ids.add(row.id)
        else:
            row = models.KcbDvktCT(
                ma_dvkt=(d.get("ma_dvkt") or "").strip(),
                ten_dvkt=ten_dv,
                dvt=(d.get("dvt") or "Lần").strip(),
                so_luong=sl,
                don_gia=dg,
                thanh_tien=tt,
                ket_qua=(d.get("ket_qua") or "").strip(),
                nguoi_thuc_hien=(d.get("nguoi_thuc_hien") or "").strip(),
                da_tra_kq=mark_returned,
            )
            r.dvkt_ct.append(row)
    for d_id, row in existing_by_id.items():
        if d_id not in kept_ids:
            db.delete(row)
    r.tong_tien_dvkt = t_dvkt
    r.tong_cong = float(r.tong_tien_thuoc or 0) + t_dvkt
    db.commit()
    return {
        "status": "ok",
        "id": r.id,
        "tong_tien_dvkt": r.tong_tien_dvkt,
        "tong_cong": r.tong_cong,
        "has_returned": any(bool(d.da_tra_kq) for d in r.dvkt_ct),
    }

@app.post("/api/dvkt/{kcb_id}/huy-phieu")
def huy_phieu_dvkt(kcb_id: int, db: Session = Depends(get_db)):
    r = db.query(models.KcbDotKham).get(kcb_id)
    if not r:
        raise HTTPException(404, "Không tìm thấy hồ sơ KCB")
    if has_chuyen_tuyen(r):
        raise HTTPException(400, "Bệnh nhân đã chuyển tuyến! Không thể hủy phiếu DVKT.")
    if r.is_locked:
        raise HTTPException(400, "Hồ sơ đã đóng! Vui lòng mở hồ sơ bên Đăng ký KCB trước khi hủy phiếu DVKT.")
    for d in r.dvkt_ct:
        d.da_tra_kq = False
    db.commit()
    return {"status": "ok", "id": r.id, "has_returned": False}

# ==================== TRANG & API: DANH SÁCH CÁN BỘ, NHÂN VIÊN ====================
@app.get("/canbo", response_class=HTMLResponse)
def page_canbo(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    return templates.TemplateResponse(request=request, name="canbo.html", context={"user": user})

@app.get("/api/canbo")
def list_canbo(
    don_vi: str = "",
    cap_bac: str = "",
    chuc_vu: str = "",
    q: str = "",
    page: int = 1,
    page_size: int = 50,
    db: Session = Depends(get_db)
):
    query = db.query(models.CanBoNhanVien)
    if don_vi:
        query = query.filter(models.CanBoNhanVien.don_vi.ilike(f"%{don_vi}%"))
    if cap_bac:
        query = query.filter(models.CanBoNhanVien.cap_bac.ilike(f"%{cap_bac}%"))
    if chuc_vu:
        query = query.filter(models.CanBoNhanVien.chuc_vu.ilike(f"%{chuc_vu}%"))
    if q:
        like = f"%{q}%"
        query = query.filter(models.CanBoNhanVien.ho_ten.ilike(like))

    total = query.count()
    page = max(1, page)
    page_size = max(1, min(page_size, 500))
    rows = query.order_by(models.CanBoNhanVien.id.desc()).offset((page - 1) * page_size).limit(page_size).all()

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [
            {
                "id": r.id,
                "ho_ten": r.ho_ten or "",
                "ngay_sinh": r.ngay_sinh or "",
                "gioi_tinh": r.gioi_tinh or "",
                "ngay_nhap_ngu": r.ngay_nhap_ngu or "",
                "cap_bac": r.cap_bac or "",
                "chuc_vu": r.chuc_vu or "",
                "don_vi": r.don_vi or "",
                "phong_ban": r.phong_ban or "",
                "dia_chi": r.dia_chi or "",
                "so_dien_thoai": r.so_dien_thoai or "",
                "so_bhyt": r.so_bhyt or "",
                "the_tu": r.the_tu or "",
                "the_den": r.the_den or "",
                "ma_noi_dk_kcb": r.ma_noi_dk_kcb or "",
            }
            for r in rows
        ]
    }

@app.post("/api/canbo")
def save_canbo(data: dict, db: Session = Depends(get_db)):
    cid = data.get("id")
    if cid:
        cb = db.query(models.CanBoNhanVien).get(cid)
        if not cb:
            raise HTTPException(404, "Không tìm thấy cán bộ")
    else:
        cb = models.CanBoNhanVien()
        db.add(cb)
    ho_ten = (data.get("ho_ten") or "").strip()
    if not ho_ten:
        raise HTTPException(400, "Họ và tên không được để trống")
    cb.ho_ten = ho_ten
    cb.ngay_sinh = (data.get("ngay_sinh") or "").strip()
    cb.gioi_tinh = (data.get("gioi_tinh") or "Nam").strip()
    cb.ngay_nhap_ngu = (data.get("ngay_nhap_ngu") or "").strip()
    cb.cap_bac = (data.get("cap_bac") or "").strip()
    cb.chuc_vu = (data.get("chuc_vu") or "").strip()
    cb.don_vi = (data.get("don_vi") or "").strip()
    cb.phong_ban = (data.get("phong_ban") or "").strip()
    cb.dia_chi = (data.get("dia_chi") or "").strip()
    cb.so_dien_thoai = (data.get("so_dien_thoai") or "").strip()
    cb.so_bhyt = (data.get("so_bhyt") or "").strip()
    cb.the_tu = (data.get("the_tu") or "").strip()
    cb.the_den = (data.get("the_den") or "").strip()
    cb.ma_noi_dk_kcb = (data.get("ma_noi_dk_kcb") or "").strip()
    db.commit()
    return {"status": "ok", "id": cb.id}

@app.delete("/api/canbo/{cid}")
def delete_canbo(cid: int, db: Session = Depends(get_db)):
    cb = db.query(models.CanBoNhanVien).get(cid)
    if cb:
        db.delete(cb)
        db.commit()
    return {"status": "ok"}

@app.get("/api/canbo/export")
def export_canbo(
    don_vi: str = "",
    cap_bac: str = "",
    chuc_vu: str = "",
    q: str = "",
    db: Session = Depends(get_db)
):
    from openpyxl import Workbook
    query = db.query(models.CanBoNhanVien)
    if don_vi:
        query = query.filter(models.CanBoNhanVien.don_vi.ilike(f"%{don_vi}%"))
    if cap_bac:
        query = query.filter(models.CanBoNhanVien.cap_bac.ilike(f"%{cap_bac}%"))
    if chuc_vu:
        query = query.filter(models.CanBoNhanVien.chuc_vu.ilike(f"%{chuc_vu}%"))
    if q:
        query = query.filter(models.CanBoNhanVien.ho_ten.ilike(f"%{q}%"))
    rows = query.order_by(models.CanBoNhanVien.id.asc()).all()

    wb = Workbook()
    ws = wb.active
    ws.title = "DanhSachCanBo"
    headers = [
        "STT", "Họ và tên", "Ngày sinh", "Giới", "Ngày nhập ngũ",
        "Cấp bậc", "Chức vụ", "ĐVCT", "Phòng/Ban", "Địa chỉ",
        "Số điện thoại", "Số BHYT", "Giá trị thẻ từ", "Giá trị thẻ đến", "Mã nơi ĐKKCB BĐ"
    ]
    ws.append(headers)
    for idx, r in enumerate(rows, start=1):
        ws.append([
            idx, r.ho_ten, r.ngay_sinh, r.gioi_tinh, r.ngay_nhap_ngu,
            r.cap_bac, r.chuc_vu, r.don_vi, r.phong_ban, r.dia_chi,
            r.so_dien_thoai, r.so_bhyt, r.the_tu, r.the_den, r.ma_noi_dk_kcb
        ])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=Danh_sach_Can_bo_Nhan_vien.xlsx"}
    )

@app.post("/api/canbo/import")
async def import_canbo(file: UploadFile = File(...), db: Session = Depends(get_db)):
    from openpyxl import load_workbook
    content = await file.read()
    wb = load_workbook(io.BytesIO(content), data_only=True)
    ws = wb.active
    count = 0
    for i, row in enumerate(ws.iter_rows(values_only=True)):
        if i == 0:
            continue
        if not row or len(row) < 2:
            continue
        ho_ten = str(row[1] or "").strip()
        if not ho_ten:
            continue
        def val(idx):
            return str(row[idx]).strip() if idx < len(row) and row[idx] is not None else ""
        db.add(models.CanBoNhanVien(
            ho_ten=ho_ten,
            ngay_sinh=val(2),
            gioi_tinh=val(3) or "Nam",
            ngay_nhap_ngu=val(4),
            cap_bac=val(5),
            chuc_vu=val(6),
            don_vi=val(7),
            phong_ban=val(8),
            dia_chi=val(9),
            so_dien_thoai=val(10),
            so_bhyt=val(11),
            the_tu=val(12),
            the_den=val(13),
            ma_noi_dk_kcb=val(14),
        ))
        count += 1
    db.commit()
    return {"status": "ok", "imported": count}

# ==================== EXCEL HELPERS ====================
def _make_xlsx_response(headers, rows, filename, sheet_name="Sheet1"):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_name
    ws.append(headers)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )

def _read_xlsx_rows(content: bytes):
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(content), data_only=True)
    ws = wb.active
    all_rows = list(ws.iter_rows(values_only=True))
    return all_rows[1:] if len(all_rows) > 1 else []

# ==================== API: KHO EXCEL ====================
@app.get("/api/dm/kho/export")
def export_kho(q: str = "", db: Session = Depends(get_db)):
    query = db.query(models.DmKho)
    if q:
        like = f"%{q}%"
        query = query.filter((models.DmKho.ma_kho.ilike(like)) | (models.DmKho.ten_kho.ilike(like)))
    rows = query.order_by(models.DmKho.id.asc()).all()
    data = [[i+1, r.ma_kho, r.ten_kho, r.dia_chi, 1 if r.is_kho_tong else 0, r.ly_do, 1 if r.is_active else 0] for i, r in enumerate(rows)]
    return _make_xlsx_response(["STT", "Mã kho", "Tên kho", "Địa chỉ", "Kho tổng (1/0)", "Lý do", "Sử dụng (1/0)"], data, "Danh_muc_Kho.xlsx", "Kho")

@app.post("/api/dm/kho/import-preview")
async def preview_import_kho(file: UploadFile = File(...), db: Session = Depends(get_db)):
    raw = _read_xlsx_rows(await file.read())
    existing = db.query(models.DmKho).all()
    exist_ma = {x.ma_kho.strip().lower() for x in existing if x.ma_kho}
    exist_ten = {x.ten_kho.strip().lower() for x in existing if x.ten_kho}
    items = []
    for row in raw:
        if not row or len(row) < 3: continue
        ma = str(row[1] or "").strip()
        ten = str(row[2] or "").strip()
        if not ma and not ten: continue
        is_dup = (ma.lower() in exist_ma) or (ten.lower() in exist_ten)
        items.append({
            "ma_kho": ma, "ten_kho": ten,
            "dia_chi": str(row[3] or "").strip() if len(row) > 3 else "",
            "is_kho_tong": str(row[4] if len(row) > 4 else "0").strip() in ("1", "true", "True", "x", "X"),
            "ly_do": str(row[5] or "").strip() if len(row) > 5 else "",
            "is_active": str(row[6] if len(row) > 6 else "1").strip() not in ("0", "false", "False"),
            "is_dup": is_dup
        })
    return {"items": items}

@app.post("/api/dm/kho/import-confirm")
def confirm_import_kho(data: dict, db: Session = Depends(get_db)):
    count = 0
    for it in data.get("items", []):
        ma = (it.get("ma_kho") or "").strip()
        ten = (it.get("ten_kho") or "").strip()
        if not ma and not ten: continue
        ex = db.query(models.DmKho).filter((models.DmKho.ma_kho == ma) | (models.DmKho.ten_kho == ten)).first()
        if ex:
            ex.ma_kho = ma or ex.ma_kho
            ex.ten_kho = ten or ex.ten_kho
            ex.dia_chi = it.get("dia_chi", ex.dia_chi)
            ex.is_kho_tong = bool(it.get("is_kho_tong", False))
            ex.ly_do = it.get("ly_do", "")
            ex.is_active = bool(it.get("is_active", True))
        else:
            db.add(models.DmKho(
                ma_kho=ma, ten_kho=ten, dia_chi=it.get("dia_chi", ""),
                is_kho_tong=bool(it.get("is_kho_tong", False)),
                ly_do=it.get("ly_do", ""), is_active=bool(it.get("is_active", True))
            ))
        count += 1
    db.commit()
    return {"status": "ok", "count": count}

# ==================== API: DVKT EXCEL ====================
@app.get("/api/dm/dvkt/export")
def export_dvkt(status: str = "all", ma: str = "", phong: str = "", db: Session = Depends(get_db)):
    query = db.query(models.DmDvkt)
    if status == "active": query = query.filter(models.DmDvkt.is_active == True)
    elif status == "inactive": query = query.filter(models.DmDvkt.is_active == False)
    if ma: query = query.filter((models.DmDvkt.ma_dvkt.ilike(f"%{ma}%")) | (models.DmDvkt.ten_dvkt.ilike(f"%{ma}%")))
    if phong: query = query.filter(models.DmDvkt.phong_thuc_hien.ilike(f"%{phong}%"))
    rows = query.order_by(models.DmDvkt.id.asc()).all()
    data = [[i+1, r.ma_dvkt, r.ten_dvkt, r.khoa_nhom, r.phong_thuc_hien, r.ten_bao_hiem, r.don_gia, r.dvt, r.nhom_bv, r.ngay_ap_dung, 1 if r.is_active else 0] for i, r in enumerate(rows)]
    return _make_xlsx_response(["STT", "Mã DVKT", "Tên DVKT", "Khoa/Nhóm", "Phòng TH", "Tên bảo hiểm", "Đơn giá", "ĐVT", "Nhóm BV", "Ngày AD", "Sử dụng (1/0)"], data, "Danh_muc_DVKT.xlsx", "DVKT")

@app.post("/api/dm/dvkt/import-preview")
async def preview_import_dvkt(file: UploadFile = File(...), db: Session = Depends(get_db)):
    raw = _read_xlsx_rows(await file.read())
    existing = db.query(models.DmDvkt).all()
    exist_ma = {x.ma_dvkt.strip().lower() for x in existing if x.ma_dvkt}
    items = []
    for row in raw:
        if not row or len(row) < 3: continue
        ma = str(row[1] or "").strip()
        ten = str(row[2] or "").strip()
        if not ma and not ten: continue
        items.append({
            "ma_dvkt": ma, "ten_dvkt": ten,
            "khoa_nhom": str(row[3] or "").strip() if len(row) > 3 else "",
            "phong_thuc_hien": str(row[4] or "").strip() if len(row) > 4 else "",
            "ten_bao_hiem": str(row[5] or "").strip() if len(row) > 5 else "",
            "don_gia": float(row[6] or 0) if len(row) > 6 and row[6] not in (None, "") else 0,
            "dvt": str(row[7] or "Lần").strip() if len(row) > 7 else "Lần",
            "nhom_bv": str(row[8] or "").strip() if len(row) > 8 else "",
            "ngay_ap_dung": str(row[9] or "").strip() if len(row) > 9 else datetime.now().strftime("%Y-%m-%d"),
            "is_active": str(row[10] if len(row) > 10 else "1").strip() not in ("0", "false", "False"),
            "is_dup": ma.lower() in exist_ma
        })
    return {"items": items}

@app.post("/api/dm/dvkt/import-confirm")
def confirm_import_dvkt(data: dict, db: Session = Depends(get_db)):
    count = 0
    for it in data.get("items", []):
        ma = (it.get("ma_dvkt") or "").strip()
        ten = (it.get("ten_dvkt") or "").strip()
        if not ma and not ten: continue
        ex = db.query(models.DmDvkt).filter(models.DmDvkt.ma_dvkt == ma).first()
        if ex:
            ex.ten_dvkt = ten or ex.ten_dvkt
            ex.khoa_nhom = it.get("khoa_nhom", "")
            ex.phong_thuc_hien = it.get("phong_thuc_hien", "")
            ex.ten_bao_hiem = it.get("ten_bao_hiem", "")
            ex.don_gia = float(it.get("don_gia") or 0)
            ex.dvt = it.get("dvt", "Lần")
            ex.nhom_bv = it.get("nhom_bv", "")
            ex.ngay_ap_dung = it.get("ngay_ap_dung", "")
            ex.is_active = bool(it.get("is_active", True))
        else:
            db.add(models.DmDvkt(
                ma_dvkt=ma, ten_dvkt=ten, khoa_nhom=it.get("khoa_nhom", ""),
                phong_thuc_hien=it.get("phong_thuc_hien", ""), ten_bao_hiem=it.get("ten_bao_hiem", ""),
                don_gia=float(it.get("don_gia") or 0), dvt=it.get("dvt", "Lần"),
                nhom_bv=it.get("nhom_bv", ""), ngay_ap_dung=it.get("ngay_ap_dung", ""),
                is_active=bool(it.get("is_active", True))
            ))
        count += 1
    db.commit()
    return {"status": "ok", "count": count}

# ==================== API: NƠI ĐK KCB EXCEL ====================
@app.get("/api/dm/noidk/export")
def export_noidk(q: str = "", db: Session = Depends(get_db)):
    query = db.query(models.DmNoiDkKcb)
    if q:
        like = f"%{q}%"
        query = query.filter((models.DmNoiDkKcb.ma_noi_dk.ilike(like)) | (models.DmNoiDkKcb.ten_noi_dk.ilike(like)))
    rows = query.order_by(models.DmNoiDkKcb.id.asc()).all()
    data = [[i+1, r.ma_noi_dk, r.ten_noi_dk, 1 if r.is_dung_tuyen else 0] for i, r in enumerate(rows)]
    return _make_xlsx_response(["STT", "Mã nơi ĐK", "Tên nơi ĐK KCB ban đầu", "Đúng tuyến (1/0)"], data, "Noi_DK_KCB_BD.xlsx", "NoiDKKCB")

@app.post("/api/dm/noidk/import-preview")
async def preview_import_noidk(file: UploadFile = File(...), db: Session = Depends(get_db)):
    raw = _read_xlsx_rows(await file.read())
    exist_ma = {x.ma_noi_dk.strip().lower() for x in db.query(models.DmNoiDkKcb).all() if x.ma_noi_dk}
    items = []
    for row in raw:
        if not row or len(row) < 3: continue
        ma = str(row[1] or "").strip()
        ten = str(row[2] or "").strip()
        if not ma and not ten: continue
        items.append({
            "ma_noi_dk": ma, "ten_noi_dk": ten,
            "is_dung_tuyen": str(row[3] if len(row) > 3 else "1").strip() not in ("0", "false", "False"),
            "is_dup": ma.lower() in exist_ma
        })
    return {"items": items}

@app.post("/api/dm/noidk/import-confirm")
def confirm_import_noidk(data: dict, db: Session = Depends(get_db)):
    count = 0
    for it in data.get("items", []):
        ma = (it.get("ma_noi_dk") or "").strip()
        ten = (it.get("ten_noi_dk") or "").strip()
        if not ma and not ten: continue
        ex = db.query(models.DmNoiDkKcb).filter(models.DmNoiDkKcb.ma_noi_dk == ma).first()
        if ex:
            ex.ten_noi_dk = ten or ex.ten_noi_dk
            ex.is_dung_tuyen = bool(it.get("is_dung_tuyen", True))
        else:
            db.add(models.DmNoiDkKcb(ma_noi_dk=ma, ten_noi_dk=ten, is_dung_tuyen=bool(it.get("is_dung_tuyen", True))))
        count += 1
    db.commit()
    return {"status": "ok", "count": count}

# ==================== API: DANH MỤC MÃ ICD (CRUD + EXCEL) ====================
@app.post("/api/dm/icd")
def save_icd(data: dict, db: Session = Depends(get_db)):
    iid = data.get("id")
    ma = (data.get("ma_icd") or "").strip()
    ten = (data.get("ten_icd") or "").strip()
    if not ma or not ten:
        raise HTTPException(400, "Mã và tên bệnh không được để trống")
    if iid:
        r = db.query(models.DmIcd).get(iid)
        if not r: raise HTTPException(404)
        r.ma_icd = ma
        r.ten_icd = ten
    else:
        ex = db.query(models.DmIcd).filter(models.DmIcd.ma_icd == ma).first()
        if ex:
            ex.ten_icd = ten
        else:
            db.add(models.DmIcd(ma_icd=ma, ten_icd=ten))
    db.commit()
    return {"status": "ok"}

@app.delete("/api/dm/icd/{iid}")
def delete_icd(iid: int, db: Session = Depends(get_db)):
    r = db.query(models.DmIcd).get(iid)
    if r:
        db.delete(r)
        db.commit()
    return {"status": "ok"}

@app.get("/api/dm/icd/export")
def export_icd(q: str = "", db: Session = Depends(get_db)):
    query = db.query(models.DmIcd)
    if q:
        like = f"%{q}%"
        query = query.filter((models.DmIcd.ma_icd.ilike(like)) | (models.DmIcd.ten_icd.ilike(like)))
    rows = query.order_by(models.DmIcd.ma_icd.asc()).all()
    data = [[i+1, r.ma_icd, r.ten_icd] for i, r in enumerate(rows)]
    return _make_xlsx_response(["STT", "Mã ICD", "Tên bệnh"], data, "Danh_muc_ICD.xlsx", "ICD")

@app.post("/api/dm/icd/import-preview")
async def preview_import_icd(file: UploadFile = File(...), db: Session = Depends(get_db)):
    raw = _read_xlsx_rows(await file.read())
    exist_ma = {x.ma_icd.strip().lower() for x in db.query(models.DmIcd).all() if x.ma_icd}
    items = []
    for row in raw:
        if not row or len(row) < 3: continue
        ma = str(row[1] or "").strip()
        ten = str(row[2] or "").strip()
        if not ma and not ten: continue
        items.append({"ma_icd": ma, "ten_icd": ten, "is_dup": ma.lower() in exist_ma})
    return {"items": items}

@app.post("/api/dm/icd/import-confirm")
def confirm_import_icd(data: dict, db: Session = Depends(get_db)):
    count = 0
    for it in data.get("items", []):
        ma = (it.get("ma_icd") or "").strip()
        ten = (it.get("ten_icd") or "").strip()
        if not ma or not ten: continue
        ex = db.query(models.DmIcd).filter(models.DmIcd.ma_icd == ma).first()
        if ex:
            ex.ten_icd = ten
        else:
            db.add(models.DmIcd(ma_icd=ma, ten_icd=ten))
        count += 1
    db.commit()
    return {"status": "ok", "count": count}

# ==================== API: KCB DETAIL, LOCK, DELETE ====================
@app.get("/api/kcb/{kcb_id}")
def get_kcb_detail(kcb_id: int, db: Session = Depends(get_db)):
    r = db.query(models.KcbDotKham).get(kcb_id)
    if not r:
        raise HTTPException(404)
    return {
        "id": r.id, "ma_kcb": r.ma_kcb or "", "ngay_kham": r.ngay_kham, "gio_kham": r.gio_kham or "",
        "ho_ten_bn": r.ho_ten_bn, "nam_sinh": r.nam_sinh or "", "gioi_tinh": r.gioi_tinh or "Nam",
        "cap_bac": r.cap_bac or "", "chuc_vu": r.chuc_vu or "", "don_vi_bn": r.don_vi_bn or "",
        "so_the_bhyt": r.so_the_bhyt or "", "noi_dk_kcb_ten": r.noi_dk_kcb_ten or "",
        "trieu_chung": r.trieu_chung or "", "bac_si_ten": r.bac_si_ten or "",
        "ma_icd": r.ma_icd or "", "ten_icd": r.ten_icd or "", "chan_doan": r.chan_doan or "",
        "is_locked": bool(r.is_locked), "has_chuyen_tuyen": has_chuyen_tuyen(r), "tong_cong": r.tong_cong or 0,
        "dvkt": [{"id": d.id, "ma_dvkt": d.ma_dvkt, "ten_dvkt": d.ten_dvkt, "dvt": d.dvt, "so_luong": d.so_luong, "don_gia": d.don_gia, "thanh_tien": d.thanh_tien or 0, "ket_qua": d.ket_qua or "", "nguoi_thuc_hien": d.nguoi_thuc_hien or "", "da_tra_kq": bool(d.da_tra_kq)} for d in r.dvkt_ct],
        "thuoc": [
            {
                "loai": (t.loai or "").strip() or (
                    (db.query(models.DmThuoc).get(t.thuoc_id).loai if t.thuoc_id and db.query(models.DmThuoc).get(t.thuoc_id) else "") or "Thuốc"
                ),
                "ten_thuoc": t.ten_thuoc, "cach_dung": t.cach_dung, "dvt": t.dvt, "so_luong": t.so_luong, "don_gia": t.don_gia
            }
            for t in r.thuoc_ct
        ],
        "ct_tinh_trang": r.ct_tinh_trang or "",
        "ct_chan_doan": r.ct_chan_doan or "",
        "ct_phuong_tien": r.ct_phuong_tien or "",
        "ct_thoi_gian": r.ct_thoi_gian or "",
        "ct_benh_vien": r.ct_benh_vien or "",
        "ct_dung_tuyen": True if r.ct_dung_tuyen is None else bool(r.ct_dung_tuyen),
        "ct_bac_si": r.ct_bac_si or "",
    }

@app.post("/api/kcb/{kcb_id}/chuyentuyen")
def save_chuyentuyen(kcb_id: int, data: dict, db: Session = Depends(get_db)):
    r = db.query(models.KcbDotKham).get(kcb_id)
    if not r:
        raise HTTPException(404, "Không tìm thấy hồ sơ KCB")
    r.ct_tinh_trang = (data.get("ct_tinh_trang") or "").strip()
    r.ct_chan_doan = (data.get("ct_chan_doan") or "").strip()
    r.ct_phuong_tien = (data.get("ct_phuong_tien") or "").strip()
    r.ct_thoi_gian = (data.get("ct_thoi_gian") or "").strip()
    r.ct_benh_vien = (data.get("ct_benh_vien") or "").strip()
    r.ct_dung_tuyen = bool(data.get("ct_dung_tuyen", True))
    r.ct_bac_si = (data.get("ct_bac_si") or "").strip()
    transferred = has_chuyen_tuyen(r)
    if transferred:
        r.is_locked = True
    db.commit()
    return {"status": "ok", "id": r.id, "is_locked": bool(r.is_locked), "has_chuyen_tuyen": transferred}

@app.post("/api/kcb/{kcb_id}/huy-chuyentuyen")
def cancel_chuyentuyen(kcb_id: int, db: Session = Depends(get_db)):
    r = db.query(models.KcbDotKham).get(kcb_id)
    if not r:
        raise HTTPException(404, "Không tìm thấy hồ sơ KCB")
    r.ct_tinh_trang = ""
    r.ct_chan_doan = ""
    r.ct_phuong_tien = ""
    r.ct_thoi_gian = ""
    r.ct_benh_vien = ""
    r.ct_dung_tuyen = True
    r.ct_bac_si = ""
    db.commit()
    return {"status": "ok", "id": r.id, "is_locked": bool(r.is_locked), "has_chuyen_tuyen": False}

@app.get("/kcb/{kcb_id}/print/{form_type}", response_class=HTMLResponse)
def print_kcb_form(kcb_id: int, form_type: str, request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    if form_type not in ("donthuoc", "dvkt", "thanhtoan", "chuyentuyen"):
        raise HTTPException(400, "Loại biểu mẫu in không hợp lệ")
    r = db.query(models.KcbDotKham).get(kcb_id)
    if not r:
        raise HTTPException(404, "Không tìm thấy hồ sơ KCB")
    if not (r.ma_kcb or "").strip():
        r.ma_kcb = generate_ma_kcb(db, r.ngay_kham)
        db.commit()
    cfg = db.query(models.DonViConfig).order_by(models.DonViConfig.id.asc()).first()
    logo_url = (cfg.logo_url if cfg and cfg.logo_url else "") or "/static/logo.svg"
    ten_don_vi = (cfg.ten_don_vi or "").strip() if cfg else ""
    ten_don_vi_ql = (cfg.ten_don_vi_ql or "").strip() if cfg else ""
    dia_chi_dv = (cfg.dia_chi or "").strip() if cfg else ""
    # Tách ngày/tháng/năm để hiển thị theo mẫu Việt Nam
    try:
        dt = datetime.strptime((r.ngay_kham or "")[:10], "%Y-%m-%d")
    except Exception:
        dt = datetime.now()
    # Chuẩn hóa định dạng ngày sinh nếu là YYYY-MM-DD
    ns_disp = r.nam_sinh or ""
    if re.match(r"^\d{4}-\d{2}-\d{2}$", ns_disp):
        p = ns_disp.split("-")
        ns_disp = f"{p[2]}/{p[1]}/{p[0]}"
    # Ghép các mã ICD và tên bệnh tương ứng
    icd_codes = [x.strip() for x in re.split(r"[;,]+", r.ma_icd or "") if x.strip()]
    icd_names = [x.strip() for x in re.split(r"[;,]+", r.ten_icd or "") if x.strip()]
    icd_parts = []
    for idx_i, code in enumerate(icd_codes):
        nm = icd_names[idx_i] if idx_i < len(icd_names) else ""
        icd_parts.append(f"{code} - {nm}" if nm else code)
    if not icd_codes and r.ten_icd:
        icd_parts.append(r.ten_icd.strip())
    icd_text = "; ".join(icd_parts)
    bs_cd = (r.chan_doan or "").strip()
    if icd_text and bs_cd:
        chandoan_full = f"{icd_text} ({bs_cd})"
    elif bs_cd:
        chandoan_full = f"({bs_cd})"
    else:
        chandoan_full = icd_text

    # Tách Thuốc (I) và Vật tư y tế / Trang bị (II) cho Bảng kê & Đơn thuốc
    thuoc_items = []
    vattu_items = []
    for t in r.thuoc_ct:
        loai_raw = (t.loai or "").strip()
        if not loai_raw:
            dm_t = None
            if t.thuoc_id:
                dm_t = db.query(models.DmThuoc).get(t.thuoc_id)
            if not dm_t and t.ten_thuoc:
                dm_t = db.query(models.DmThuoc).filter(models.DmThuoc.ten_thuoc == t.ten_thuoc.strip()).first()
            loai_raw = (dm_t.loai if dm_t and dm_t.loai else "").strip()
        loai_low = loai_raw.lower()
        if any(k in loai_low for k in ("vật tư", "vat tu", "trang bị", "trang bi")) or loai_low in ("vt", "tb"):
            vattu_items.append(t)
        else:
            thuoc_items.append(t)
    tong_thuoc_only = sum(float(x.thanh_tien or 0) for x in thuoc_items)
    tong_vattu_only = sum(float(x.thanh_tien or 0) for x in vattu_items)
    tong_dvkt_only = sum(float(x.thanh_tien or 0) for x in r.dvkt_ct)
    tong_bang_ke = tong_thuoc_only + tong_vattu_only + tong_dvkt_only

    return templates.TemplateResponse(
        request=request,
        name="print_kcb.html",
        context={
            "form_type": form_type,
            "kcb": r,
            "cfg": cfg,
            "ten_don_vi": ten_don_vi,
            "ten_don_vi_ql": ten_don_vi_ql,
            "dia_chi_dv": dia_chi_dv,
            "user": user,
            "logo_url": logo_url,
            "ngay_str": dt.strftime("%d"),
            "thang_str": dt.strftime("%m"),
            "nam_str": dt.strftime("%Y"),
            "ns_disp": ns_disp,
            "chandoan_full": chandoan_full,
            "thuoc_items": thuoc_items,
            "vattu_items": vattu_items,
            "tong_thuoc_only": tong_thuoc_only,
            "tong_vattu_only": tong_vattu_only,
            "tong_dvkt_only": tong_dvkt_only,
            "tong_bang_ke": tong_bang_ke,
            "tong_bang_chu": number_to_vnd_words(tong_bang_ke),
        }
    )

@app.post("/api/kcb/{kcb_id}/toggle-lock")
def toggle_lock_kcb(kcb_id: int, db: Session = Depends(get_db)):
    r = db.query(models.KcbDotKham).get(kcb_id)
    if not r:
        raise HTTPException(404)
    if r.is_locked and has_chuyen_tuyen(r):
        raise HTTPException(400, "Bệnh nhân đã chuyển tuyến! Vui lòng nhấn 'Hủy chuyển tuyến' trước khi mở hồ sơ.")
    r.is_locked = not bool(r.is_locked)
    db.commit()
    return {"status": "ok", "is_locked": r.is_locked}

@app.delete("/api/kcb/{kcb_id}")
def delete_kcb(kcb_id: int, db: Session = Depends(get_db)):
    r = db.query(models.KcbDotKham).get(kcb_id)
    if not r:
        raise HTTPException(404)
    if has_chuyen_tuyen(r):
        raise HTTPException(400, "Bệnh nhân đã chuyển tuyến! Vui lòng hủy chuyển tuyến và mở hồ sơ trước khi xóa.")
    if any(bool(d.da_tra_kq) for d in r.dvkt_ct):
        raise HTTPException(400, "Hồ sơ có DVKT đã trả kết quả bên Đăng ký DVKT! Vui lòng qua Đăng ký DVKT nhấn 'Hủy phiếu' trước khi xóa.")
    if r.is_locked:
        raise HTTPException(400, "Hồ sơ đang bị khóa, không thể xóa!")
    # Hoàn lại tồn kho thuốc khi xóa hồ sơ KCB
    for old_t in r.thuoc_ct:
        old_ten = (old_t.ten_thuoc or "").strip()
        if old_ten:
            tm = db.query(models.DmThuoc).filter(models.DmThuoc.ten_thuoc == old_ten).first()
            if tm:
                tm.ton_kho = float(tm.ton_kho or 0) + float(old_t.so_luong or 0)
    db.delete(r)
    db.commit()
    return {"status": "ok"}

# ==================== TRANG & API: KHO THUỐC & BÁO CÁO NHẬP - XUẤT ====================
@app.get("/khothuoc", response_class=HTMLResponse)
def page_khothuoc(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    return templates.TemplateResponse(request=request, name="khothuoc.html", context={"user": user})

@app.get("/api/khothuoc/loai")
def list_khothuoc_loai(db: Session = Depends(get_db)):
    vals = set()
    for (v,) in db.query(models.DmThuoc.loai).distinct().all():
        if v and str(v).strip():
            vals.add(str(v).strip())
    for (v,) in db.query(models.PhieuNhapKhoCT.loai).distinct().all():
        if v and str(v).strip():
            vals.add(str(v).strip())
    for default_loai in ("Thuốc", "Vật tư", "Trang bị"):
        vals.add(default_loai)
    return sorted(vals)

@app.get("/api/khothuoc")
def list_khothuoc(exp: str = "all", loai: str = "all", q: str = "", db: Session = Depends(get_db)):
    from datetime import timedelta
    query = db.query(models.DmThuoc)
    if loai and loai != "all":
        query = query.filter(models.DmThuoc.loai == loai)
    if q:
        like = f"%{q}%"
        query = query.filter((models.DmThuoc.ten_thuoc.ilike(like)) | (models.DmThuoc.hoat_chat.ilike(like)))
    rows = query.order_by(models.DmThuoc.ten_thuoc.asc()).all()
    today = datetime.now().date()
    result = []
    for r in rows:
        days_left = None
        if r.han_sd:
            try:
                hsd = datetime.strptime(r.han_sd[:10], "%Y-%m-%d").date()
                days_left = (hsd - today).days
            except Exception:
                try:
                    hsd = datetime.strptime(r.han_sd[:10], "%d/%m/%Y").date()
                    days_left = (hsd - today).days
                except Exception:
                    days_left = None
        if exp == "7" and (days_left is None or days_left > 7): continue
        if exp == "30" and (days_left is None or days_left > 30): continue
        if exp == "90" and (days_left is None or days_left > 90): continue
        sl = float(r.ton_kho or 0)
        dg = float(r.don_gia or 0)
        result.append({
            "id": r.id, "loai": (r.loai or "Thuốc"), "ten_thuoc": r.ten_thuoc, "hoat_chat": r.hoat_chat or "",
            "dvt": r.dvt or "", "cach_dung": r.cach_dung or "",
            "ngay_nhap": r.ngay_nhap or "", "ton_kho": sl, "don_gia": dg,
            "thanh_tien": sl * dg, "han_sd": r.han_sd or "", "days_left": days_left
        })
    return result

@app.post("/api/khothuoc/{tid}")
def update_khothuoc(tid: int, data: dict, db: Session = Depends(get_db)):
    t = db.query(models.DmThuoc).get(tid)
    if not t:
        raise HTTPException(404, "Không tìm thấy thuốc")
    if "loai" in data:
        t.loai = (data.get("loai") or "Thuốc").strip() or "Thuốc"
    if "ten_thuoc" in data:
        ten = (data.get("ten_thuoc") or "").strip()
        if not ten:
            raise HTTPException(400, "Tên thuốc không được để trống")
        t.ten_thuoc = ten
    if "hoat_chat" in data:
        t.hoat_chat = (data.get("hoat_chat") or "").strip()
    if "dvt" in data:
        t.dvt = (data.get("dvt") or "").strip()
    if "cach_dung" in data:
        t.cach_dung = (data.get("cach_dung") or "").strip()
    if "ngay_nhap" in data:
        t.ngay_nhap = (data.get("ngay_nhap") or "").strip()
    if "ton_kho" in data:
        t.ton_kho = float(data.get("ton_kho") or 0)
    if "don_gia" in data:
        t.don_gia = float(data.get("don_gia") or 0)
    if "han_sd" in data:
        t.han_sd = (data.get("han_sd") or "").strip()
    db.commit()
    return {"status": "ok", "id": t.id, "thanh_tien": float(t.ton_kho or 0) * float(t.don_gia or 0)}

@app.delete("/api/khothuoc/{tid}")
def delete_khothuoc(tid: int, db: Session = Depends(get_db)):
    t = db.query(models.DmThuoc).get(tid)
    if not t:
        raise HTTPException(404, "Không tìm thấy thuốc/vật tư")
    db.delete(t)
    db.commit()
    return {"status": "ok"}

@app.get("/api/khothuoc/baocao")
def baocao_nhap_xuat(from_date: str = "", to_date: str = "", db: Session = Depends(get_db)):
    nhap_map = {}
    xuat_map = {}
    pn_q = db.query(models.PhieuNhapKho)
    if from_date: pn_q = pn_q.filter(models.PhieuNhapKho.ngay_thang >= from_date)
    if to_date: pn_q = pn_q.filter(models.PhieuNhapKho.ngay_thang <= to_date)
    for pn in pn_q.all():
        for ct in pn.chi_tiet:
            k = ct.ten_hang.strip()
            nhap_map[k] = nhap_map.get(k, 0) + float(ct.so_luong or 0)

    kcb_q = db.query(models.KcbDotKham)
    if from_date: kcb_q = kcb_q.filter(models.KcbDotKham.ngay_kham >= from_date)
    if to_date: kcb_q = kcb_q.filter(models.KcbDotKham.ngay_kham <= to_date)
    for dk in kcb_q.all():
        for t in dk.thuoc_ct:
            k = t.ten_thuoc.strip()
            xuat_map[k] = xuat_map.get(k, 0) + float(t.so_luong or 0)

    names = sorted(set(list(nhap_map.keys()) + list(xuat_map.keys())))
    items = []
    for name in names:
        t = db.query(models.DmThuoc).filter(models.DmThuoc.ten_thuoc == name).first()
        n = nhap_map.get(name, 0)
        x = xuat_map.get(name, 0)
        items.append({
            "ten_thuoc": name,
            "dvt": t.dvt if t else "",
            "nhap": n,
            "xuat": x,
            "ton_hien_tai": float(t.ton_kho or 0) if t else 0
        })
    return items

@app.get("/api/khothuoc/baocao/export")
def export_baocao_nhap_xuat(from_date: str = "", to_date: str = "", db: Session = Depends(get_db)):
    items = baocao_nhap_xuat(from_date=from_date, to_date=to_date, db=db)
    data = [[i+1, r["ten_thuoc"], r["dvt"], r["nhap"], r["xuat"], r["ton_hien_tai"]] for i, r in enumerate(items)]
    return _make_xlsx_response(["STT", "Tên thuốc", "ĐVT", "SL Nhập", "SL Xuất", "SL Tồn hiện tại"], data, "Bao_cao_Nhap_Xuat_Thuoc.xlsx", "BaoCao")


# ==================== TRANG & API: BÁO CÁO ====================
@app.get("/baocao", response_class=HTMLResponse)
def page_baocao(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    return templates.TemplateResponse(request=request, name="baocao.html", context={"user": user})

def _query_chuyentuyen_rows(from_date: str, to_date: str, tuyen: str, benh_vien: str, bac_si: str, don_vi: str, db: Session):
    from sqlalchemy import or_
    query = db.query(models.KcbDotKham).filter(
        or_(
            models.KcbDotKham.ct_benh_vien != "",
            models.KcbDotKham.ct_tinh_trang != "",
            models.KcbDotKham.ct_chan_doan != "",
            models.KcbDotKham.ct_phuong_tien != "",
        )
    )
    if from_date:
        query = query.filter(models.KcbDotKham.ngay_kham >= from_date)
    if to_date:
        query = query.filter(models.KcbDotKham.ngay_kham <= to_date)
    if tuyen == "dung":
        query = query.filter(models.KcbDotKham.ct_dung_tuyen == True)
    elif tuyen == "trai":
        query = query.filter(models.KcbDotKham.ct_dung_tuyen == False)
    if benh_vien:
        query = query.filter(models.KcbDotKham.ct_benh_vien.ilike(f"%{benh_vien}%"))
    if bac_si:
        like_bs = f"%{bac_si}%"
        query = query.filter(or_(models.KcbDotKham.ct_bac_si.ilike(like_bs), models.KcbDotKham.bac_si_ten.ilike(like_bs)))
    if don_vi:
        query = query.filter(models.KcbDotKham.don_vi_bn.ilike(f"%{don_vi}%"))
    return query.order_by(models.KcbDotKham.ngay_kham.desc(), models.KcbDotKham.id.desc()).all()

@app.get("/api/baocao/chuyentuyen")
def api_baocao_chuyentuyen(
    from_date: str = "",
    to_date: str = "",
    tuyen: str = "all",
    benh_vien: str = "",
    bac_si: str = "",
    don_vi: str = "",
    db: Session = Depends(get_db)
):
    rows = _query_chuyentuyen_rows(from_date, to_date, tuyen, benh_vien, bac_si, don_vi, db)
    return [
        {
            "id": r.id,
            "ma_kcb": r.ma_kcb or "",
            "ngay_kham": r.ngay_kham or "",
            "ho_ten_bn": r.ho_ten_bn or "",
            "nam_sinh": r.nam_sinh or "",
            "cap_bac": r.cap_bac or "",
            "don_vi_bn": r.don_vi_bn or "",
            "ct_chan_doan": r.ct_chan_doan or r.chan_doan or "",
            "ct_tinh_trang": r.ct_tinh_trang or "",
            "ct_phuong_tien": r.ct_phuong_tien or "",
            "ct_thoi_gian": (r.ct_thoi_gian or "").replace("T", " "),
            "ct_benh_vien": r.ct_benh_vien or "",
            "ct_dung_tuyen": True if r.ct_dung_tuyen is None else bool(r.ct_dung_tuyen),
            "ct_bac_si": r.ct_bac_si or r.bac_si_ten or "",
        }
        for r in rows
    ]

@app.get("/api/baocao/chuyentuyen/export")
def export_baocao_chuyentuyen(
    from_date: str = "",
    to_date: str = "",
    tuyen: str = "all",
    benh_vien: str = "",
    bac_si: str = "",
    don_vi: str = "",
    db: Session = Depends(get_db)
):
    rows = _query_chuyentuyen_rows(from_date, to_date, tuyen, benh_vien, bac_si, don_vi, db)
    data = [
        [
            i + 1,
            r.ma_kcb or "",
            r.ngay_kham or "",
            r.ho_ten_bn or "",
            r.nam_sinh or "",
            r.cap_bac or "",
            r.don_vi_bn or "",
            r.ct_chan_doan or r.chan_doan or "",
            r.ct_tinh_trang or "",
            r.ct_phuong_tien or "",
            (r.ct_thoi_gian or "").replace("T", " "),
            r.ct_benh_vien or "",
            "Đúng tuyến" if (True if r.ct_dung_tuyen is None else bool(r.ct_dung_tuyen)) else "Trái tuyến",
            r.ct_bac_si or r.bac_si_ten or "",
        ]
        for i, r in enumerate(rows)
    ]
    return _make_xlsx_response(
        ["STT", "Mã KCB", "Ngày khám", "Họ tên BN", "Năm sinh", "Cấp bậc", "Đơn vị", "Chẩn đoán", "Tình trạng lúc đi", "Phương tiện", "Thời gian chuyển", "Bệnh viện chuyển đến", "Tuyến", "Bác sĩ khám"],
        data,
        "Bao_cao_Chuyen_tuyen.xlsx",
        "ChuyenTuyen"
    )


# ==================== BÁO CÁO TỔNG HỢP DỊCH VỤ KỸ THUẬT ====================
def _resolve_period(mode: str, from_date: str, to_date: str, month: int, quarter: int, year: int):
    now = datetime.now()
    y = year or now.year
    if mode == "month":
        import calendar
        m = max(1, min(12, month or now.month))
        last_d = calendar.monthrange(y, m)[1]
        return f"{y:04d}-{m:02d}-01", f"{y:04d}-{m:02d}-{last_d:02d}", f"THÁNG {m:02d} NĂM {y:04d}"
    elif mode == "quarter":
        q = max(1, min(4, quarter or ((now.month - 1) // 3 + 1)))
        roman = {1: "I", 2: "II", 3: "III", 4: "IV"}[q]
        sm = (q - 1) * 3 + 1
        em = sm + 2
        import calendar
        last_d = calendar.monthrange(y, em)[1]
        return f"{y:04d}-{sm:02d}-01", f"{y:04d}-{em:02d}-{last_d:02d}", f"QUÝ {roman} NĂM {y:04d}"
    elif mode == "year":
        return f"{y:04d}-01-01", f"{y:04d}-12-31", f"NĂM {y:04d}"
    else:
        fd = (from_date or "").strip()
        td = (to_date or "").strip()
        if fd and td:
            f_fmt = "/".join(reversed(fd[:10].split("-"))) if "-" in fd else fd
            t_fmt = "/".join(reversed(td[:10].split("-"))) if "-" in td else td
            lbl = f"TỪ NGÀY {f_fmt} ĐẾN NGÀY {t_fmt}"
        elif fd:
            lbl = f"TỪ NGÀY {fd}"
        elif td:
            lbl = f"ĐẾN NGÀY {td}"
        else:
            lbl = "TẤT CẢ THỜI GIAN"
        return fd, td, lbl

def _extract_province(dia_chi: str) -> str:
    dc = (dia_chi or "").strip()
    if not dc:
        return ""
    if "," in dc:
        return dc.rsplit(",", 1)[-1].strip()
    return dc

def _build_dvkt_summary(mode: str, from_date: str, to_date: str, month: int, quarter: int, year: int, bac_si: str, db: Session, group_by: str = "all"):
    fd, td, period_label = _resolve_period(mode, from_date, to_date, month, quarter, year)
    q = db.query(models.KcbDotKham)
    if fd:
        q = q.filter(models.KcbDotKham.ngay_kham >= fd)
    if td:
        q = q.filter(models.KcbDotKham.ngay_kham <= td)
    if bac_si and bac_si.strip():
        q = q.filter(models.KcbDotKham.bac_si_ten.ilike(f"%{bac_si.strip()}%"))

    gb = "staff" if (group_by or "").strip().lower() == "staff" else "all"

    # Chỉ tính DVKT đã trả kết quả (da_tra_kq == True) là DVKT đã thực hiện, tiêu hao
    summary = {}
    staff_totals = {}
    staff_qty_totals = {}
    staff_order = []
    total_qty = 0.0
    grand_total = 0.0

    for dk in q.all():
        for d in dk.dvkt_ct:
            if not d.da_tra_kq:
                continue
            ten = (d.ten_dvkt or "").strip()
            if not ten:
                continue
            dg = float(d.don_gia or 0)
            sl = float(d.so_luong or 0)
            tt = float(d.thanh_tien if d.thanh_tien is not None else sl * dg)
            key = (ten, dg)
            if key not in summary:
                summary[key] = {"sl": 0.0, "tt": 0.0, "by_staff": {}}
            summary[key]["sl"] += sl
            summary[key]["tt"] += tt
            total_qty += sl
            grand_total += tt

            staff_name = (d.nguoi_thuc_hien or "").strip() or "Chưa gán"
            if staff_name not in staff_totals:
                staff_totals[staff_name] = 0.0
                staff_qty_totals[staff_name] = 0.0
                staff_order.append(staff_name)
            staff_totals[staff_name] += tt
            staff_qty_totals[staff_name] += sl
            if staff_name not in summary[key]["by_staff"]:
                summary[key]["by_staff"][staff_name] = {"sl": 0.0, "tt": 0.0}
            summary[key]["by_staff"][staff_name]["sl"] += sl
            summary[key]["by_staff"][staff_name]["tt"] += tt

    rows = []
    for idx, ((ten, dg), info) in enumerate(sorted(summary.items(), key=lambda x: (x[0][0], x[0][1])), start=1):
        rows.append({
            "stt": idx,
            "ten_dvkt": ten,
            "don_gia": dg,
            "sl": info["sl"],
            "tt": info["tt"],
            "by_staff": info["by_staff"],
        })

    # Danh sách nhận tiền theo từng nhân viên (giữ thứ tự xuất hiện, đẩy "Chưa gán" xuống cuối)
    staff_list = [s for s in staff_order if s != "Chưa gán"]
    if "Chưa gán" in staff_order:
        staff_list.append("Chưa gán")

    nhantien_rows = []
    for idx, sname in enumerate(staff_list, start=1):
        amt = staff_totals.get(sname, 0.0)
        nhantien_rows.append({
            "stt": idx,
            "ho_ten": sname,
            "so_tien": amt,
            "so_luong": staff_qty_totals.get(sname, 0.0),
            "bang_chu": number_to_vnd_words(amt),
        })

    return {
        "group_by": gb,
        "period_label": period_label,
        "from_date": fd,
        "to_date": td,
        "staff_list": staff_list,
        "staff_totals": staff_totals,
        "staff_qty_totals": staff_qty_totals,
        "nhantien_rows": nhantien_rows,
        "rows": rows,
        "total_qty": total_qty,
        "grand_total": grand_total,
        "grand_total_words": number_to_vnd_words(grand_total),
    }

@app.get("/api/baocao/dvkt")
def api_baocao_dvkt(
    mode: str = "range",
    from_date: str = "",
    to_date: str = "",
    month: int = 0,
    quarter: int = 0,
    year: int = 0,
    bac_si: str = "",
    group_by: str = "all",
    db: Session = Depends(get_db)
):
    return _build_dvkt_summary(mode, from_date, to_date, month, quarter, year, bac_si, db, group_by=group_by)

@app.get("/api/baocao/dvkt/export")
def export_baocao_dvkt(
    mode: str = "range",
    from_date: str = "",
    to_date: str = "",
    month: int = 0,
    quarter: int = 0,
    year: int = 0,
    bac_si: str = "",
    group_by: str = "all",
    db: Session = Depends(get_db)
):
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment
    res = _build_dvkt_summary(mode, from_date, to_date, month, quarter, year, bac_si, db, group_by=group_by)
    cfg = db.query(models.DonViConfig).order_by(models.DonViConfig.id.asc()).first()
    wb = Workbook()
    ws = wb.active
    ws.title = "TongHopDVKT"

    is_staff = (res["group_by"] == "staff" and len(res["staff_list"]) > 0)
    total_cols = (4 + len(res["staff_list"]) * 2) if is_staff else 6

    ws.cell(1, 1, (cfg.ten_don_vi_ql if cfg and cfg.ten_don_vi_ql else "").upper())
    ws.cell(2, 1, (cfg.ten_don_vi if cfg and cfg.ten_don_vi else "").upper()).font = Font(bold=True)
    ws.merge_cells(start_row=3, start_column=1, end_row=3, end_column=total_cols)
    t_cell = ws.cell(3, 1, f"BẢNG KÊ TỔNG HỢP TIỀN DỊCH VỤ KỸ THUẬT {res['period_label']}")
    t_cell.font = Font(bold=True, size=13)
    t_cell.alignment = Alignment(horizontal="center")

    ws.merge_cells(start_row=5, start_column=1, end_row=6, end_column=1)
    ws.cell(5, 1, "STT").font = Font(bold=True)
    ws.merge_cells(start_row=5, start_column=2, end_row=6, end_column=2)
    ws.cell(5, 2, "Tên dịch vụ kỹ thuật").font = Font(bold=True)
    ws.merge_cells(start_row=5, start_column=3, end_row=6, end_column=3)
    ws.cell(5, 3, "Đơn giá dịch vụ kỹ thuật").font = Font(bold=True)

    if is_staff:
        col = 4
        for sname in res["staff_list"]:
            ws.merge_cells(start_row=5, start_column=col, end_row=5, end_column=col + 1)
            sc = ws.cell(5, col, sname)
            sc.font = Font(bold=True)
            sc.alignment = Alignment(horizontal="center")
            ws.cell(6, col, "Số lượng DVKT").font = Font(bold=True)
            ws.cell(6, col + 1, "Thành tiền").font = Font(bold=True)
            col += 2
        ws.merge_cells(start_row=5, start_column=col, end_row=6, end_column=col)
        ws.cell(5, col, "Ghi chú").font = Font(bold=True)
    else:
        ws.merge_cells(start_row=5, start_column=4, end_row=5, end_column=5)
        ws.cell(5, 4, "Tổng").font = Font(bold=True)
        ws.cell(5, 4).alignment = Alignment(horizontal="center")
        ws.cell(6, 4, "Số lượng DVKT").font = Font(bold=True)
        ws.cell(6, 5, "Thành tiền").font = Font(bold=True)
        ws.merge_cells(start_row=5, start_column=6, end_row=6, end_column=6)
        ws.cell(5, 6, "Ghi chú").font = Font(bold=True)

    r_idx = 7
    for row in res["rows"]:
        ws.cell(r_idx, 1, row["stt"])
        ws.cell(r_idx, 2, row["ten_dvkt"])
        ws.cell(r_idx, 3, row["don_gia"])
        if is_staff:
            col = 4
            for sname in res["staff_list"]:
                st_info = row["by_staff"].get(sname)
                ws.cell(r_idx, col, st_info["sl"] if st_info and st_info["sl"] else "")
                ws.cell(r_idx, col + 1, st_info["tt"] if st_info and st_info["tt"] else "")
                col += 2
        else:
            ws.cell(r_idx, 4, row["sl"] if row["sl"] else "")
            ws.cell(r_idx, 5, row["tt"] if row["tt"] else "")
        r_idx += 1

    if is_staff:
        ws.merge_cells(start_row=r_idx, start_column=1, end_row=r_idx, end_column=3)
        ws.cell(r_idx, 1, "Cộng:").font = Font(bold=True)
        col = 4
        for sname in res["staff_list"]:
            ws.cell(r_idx, col, "")
            ws.cell(r_idx, col + 1, res["staff_totals"].get(sname, 0)).font = Font(bold=True)
            col += 2
        r_idx += 1
        ws.merge_cells(start_row=r_idx, start_column=1, end_row=r_idx, end_column=3)
        ws.cell(r_idx, 1, "Tổng cộng:").font = Font(bold=True)
        ws.merge_cells(start_row=r_idx, start_column=4, end_row=r_idx, end_column=total_cols - 1)
        gt = ws.cell(r_idx, 4, res["grand_total"])
        gt.font = Font(bold=True)
        gt.alignment = Alignment(horizontal="center")
        r_idx += 1
    else:
        ws.merge_cells(start_row=r_idx, start_column=1, end_row=r_idx, end_column=3)
        ws.cell(r_idx, 1, "Tổng cộng:").font = Font(bold=True)
        ws.cell(r_idx, 4, res["total_qty"]).font = Font(bold=True)
        ws.cell(r_idx, 5, res["grand_total"]).font = Font(bold=True)
        r_idx += 1

    ws.merge_cells(start_row=r_idx, start_column=1, end_row=r_idx, end_column=total_cols)
    ws.cell(r_idx, 1, f"Bằng chữ: {res['grand_total_words']}").font = Font(italic=True, bold=True)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=Bang_ke_tong_hop_DVKT.xlsx"}
    )

@app.get("/baocao/dvkt/print", response_class=HTMLResponse)
def print_baocao_dvkt(
    request: Request,
    mode: str = "range",
    from_date: str = "",
    to_date: str = "",
    month: int = 0,
    quarter: int = 0,
    year: int = 0,
    bac_si: str = "",
    group_by: str = "all",
    db: Session = Depends(get_db)
):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    res = _build_dvkt_summary(mode, from_date, to_date, month, quarter, year, bac_si, db, group_by=group_by)
    cfg = db.query(models.DonViConfig).order_by(models.DonViConfig.id.asc()).first()
    now = datetime.now()
    province = _extract_province(cfg.dia_chi if cfg else "")
    return templates.TemplateResponse(
        request=request,
        name="print_baocao_dvkt.html",
        context={
            "res": res,
            "cfg": cfg,
            "user": user,
            "province": province,
            "ngay_str": now.strftime("%d"),
            "thang_str": now.strftime("%m"),
            "nam_str": now.strftime("%Y"),
        }
    )

@app.get("/baocao/dvkt/print-nhantien", response_class=HTMLResponse)
def print_baocao_dvkt_nhantien(
    request: Request,
    mode: str = "range",
    from_date: str = "",
    to_date: str = "",
    month: int = 0,
    quarter: int = 0,
    year: int = 0,
    bac_si: str = "",
    db: Session = Depends(get_db)
):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    res = _build_dvkt_summary(mode, from_date, to_date, month, quarter, year, bac_si, db, group_by="staff")
    cfg = db.query(models.DonViConfig).order_by(models.DonViConfig.id.asc()).first()
    now = datetime.now()
    province = _extract_province(cfg.dia_chi if cfg else "")
    return templates.TemplateResponse(
        request=request,
        name="print_baocao_dvkt_nhantien.html",
        context={
            "res": res,
            "cfg": cfg,
            "user": user,
            "province": province,
            "ngay_str": now.strftime("%d"),
            "thang_str": now.strftime("%m"),
            "nam_str": now.strftime("%Y"),
        }
    )


# ==================== BÁO CÁO THỐNG KÊ KHÁM BỆNH, CẤP THUỐC HÀNG NGÀY ====================
def _build_kcb_thuoc_report(from_date: str, to_date: str, q: str, db: Session):
    query = db.query(models.KcbDotKham)
    if from_date:
        query = query.filter(models.KcbDotKham.ngay_kham >= from_date)
    if to_date:
        query = query.filter(models.KcbDotKham.ngay_kham <= to_date)
    if q and q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(models.KcbDotKham.ho_ten_bn.ilike(like))
    records = query.order_by(models.KcbDotKham.ngay_kham.asc(), models.KcbDotKham.id.asc()).all()

    now_year = datetime.now().year
    grouped = {}
    order_dates = []
    stt = 0
    for r in records:
        stt += 1
        dkey = (r.ngay_kham or "").strip() or "Khác"
        if dkey not in grouped:
            grouped[dkey] = []
            order_dates.append(dkey)
        # Tính tuổi nếu năm sinh có 4 chữ số
        tuoi = ""
        m_y = re.search(r"(\d{4})", r.nam_sinh or "")
        if m_y:
            try:
                y = int(m_y.group(1))
                if 1900 <= y <= now_year:
                    tuoi = str(now_year - y)
            except Exception:
                pass
        # Ghép triệu chứng & chẩn đoán
        parts = []
        if r.trieu_chung and r.trieu_chung.strip():
            parts.append("Triệu chứng: " + r.trieu_chung.strip())
        icd_parts = []
        if r.ma_icd and r.ma_icd.strip():
            icd_parts.append(r.ma_icd.strip())
        if r.ten_icd and r.ten_icd.strip():
            icd_parts.append(r.ten_icd.strip())
        cd_text = " - ".join(icd_parts)
        if r.chan_doan and r.chan_doan.strip():
            cd_text = f"{cd_text} ({r.chan_doan.strip()})" if cd_text else r.chan_doan.strip()
        if cd_text:
            parts.append("Chẩn đoán: " + cd_text)
        thuoc_list = [
            {
                "ten_thuoc": t.ten_thuoc or "",
                "cach_dung": t.cach_dung or "",
                "dvt": t.dvt or "",
                "so_luong": float(t.so_luong or 0),
            }
            for t in r.thuoc_ct
        ]
        grouped[dkey].append({
            "stt": stt,
            "ma_kcb": r.ma_kcb or "",
            "ho_ten_bn": r.ho_ten_bn or "",
            "tuoi": tuoi,
            "cap_bac": r.cap_bac or "",
            "chuc_vu": r.chuc_vu or "",
            "don_vi_bn": r.don_vi_bn or "",
            "trieu_chung_cd": "\n".join(parts),
            "lan_kham": 1,
            "thuoc": thuoc_list,
        })

    groups = []
    for dk in order_dates:
        if re.match(r"^\d{4}-\d{2}-\d{2}$", dk):
            p = dk.split("-")
            label = f"Ngày {p[2]}/{p[1]}/{p[0]}"
        else:
            label = dk
        groups.append({"ngay": dk, "label": label, "items": grouped[dk]})

    return {"groups": groups, "total_patients": stt, "from_date": from_date, "to_date": to_date}

@app.get("/api/baocao/kcb-thuoc")
def api_baocao_kcb_thuoc(from_date: str = "", to_date: str = "", q: str = "", db: Session = Depends(get_db)):
    return _build_kcb_thuoc_report(from_date, to_date, q, db)

@app.get("/api/baocao/kcb-thuoc/export")
def export_baocao_kcb_thuoc(from_date: str = "", to_date: str = "", q: str = "", db: Session = Depends(get_db)):
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment
    res = _build_kcb_thuoc_report(from_date, to_date, q, db)
    wb = Workbook()
    ws = wb.active
    ws.title = "ThongKeKCB"
    ws.merge_cells("A1:I1")
    t = ws.cell(1, 1, "THỐNG KÊ KHÁM BỆNH, CẤP THUỐC HÀNG NGÀY")
    t.font = Font(bold=True, size=14)
    t.alignment = Alignment(horizontal="center")

    headers = ["STT", "Họ tên / Tuổi / Cấp bậc - Chức vụ / Đơn vị", "Triệu chứng và chẩn đoán", "Lần khám", "Tên thuốc và phương pháp điều trị", "ĐVT", "SL", "Ký nhận", "Kết quả"]
    for c_idx, h in enumerate(headers, start=1):
        cell = ws.cell(3, c_idx, h)
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal="center", wrap_text=True)

    r_idx = 4
    for g in res["groups"]:
        ws.merge_cells(start_row=r_idx, start_column=1, end_row=r_idx, end_column=9)
        gc = ws.cell(r_idx, 1, g["label"])
        gc.font = Font(bold=True)
        r_idx += 1
        for it in g["items"]:
            info = f"{it['ho_ten_bn']} ({it['tuoi']}t)" if it["tuoi"] else it["ho_ten_bn"]
            sub = " - ".join([x for x in [it["cap_bac"], it["chuc_vu"], it["don_vi_bn"]] if x])
            if sub:
                info += f"\n{sub}"
            thuoc_text = "\n".join(
                [f"- {t['ten_thuoc']}" + (f" ({t['cach_dung']})" if t["cach_dung"] else "") for t in it["thuoc"]]
            )
            dvt_text = "\n".join([t["dvt"] for t in it["thuoc"]])
            sl_text = "\n".join([str(int(t["so_luong"])) if t["so_luong"] == int(t["so_luong"]) else str(t["so_luong"]) for t in it["thuoc"]])
            ws.cell(r_idx, 1, it["stt"])
            ws.cell(r_idx, 2, info)
            ws.cell(r_idx, 3, it["trieu_chung_cd"])
            ws.cell(r_idx, 4, it["lan_kham"])
            ws.cell(r_idx, 5, thuoc_text)
            ws.cell(r_idx, 6, dvt_text)
            ws.cell(r_idx, 7, sl_text)
            r_idx += 1

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=Thong_ke_kham_benh_cap_thuoc.xlsx"}
    )

@app.get("/baocao/kcb-thuoc/print", response_class=HTMLResponse)
def print_baocao_kcb_thuoc(request: Request, from_date: str = "", to_date: str = "", q: str = "", db: Session = Depends(get_db)):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    res = _build_kcb_thuoc_report(from_date, to_date, q, db)
    cfg = db.query(models.DonViConfig).first()
    now = datetime.now()
    province = _extract_province(cfg.dia_chi if cfg else "")
    return templates.TemplateResponse(
        request=request,
        name="print_baocao_kcb_thuoc.html",
        context={
            "res": res,
            "cfg": cfg,
            "user": user,
            "province": province,
            "ngay_str": now.strftime("%d"),
            "thang_str": now.strftime("%m"),
            "nam_str": now.strftime("%Y"),
        }
    )


@app.get("/baocao/chuyentuyen/print", response_class=HTMLResponse)
def print_baocao_chuyentuyen(
    request: Request,
    from_date: str = "",
    to_date: str = "",
    tuyen: str = "all",
    benh_vien: str = "",
    bac_si: str = "",
    don_vi: str = "",
    db: Session = Depends(get_db)
):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    rows = _query_chuyentuyen_rows(from_date, to_date, tuyen, benh_vien, bac_si, don_vi, db)
    cfg = db.query(models.DonViConfig).first()
    now = datetime.now()
    province = _extract_province(cfg.dia_chi if cfg else "")
    _, _, period_label = _resolve_period("range", from_date, to_date, 0, 0, now.year)
    items = [
        {
            "stt": i + 1,
            "ma_kcb": r.ma_kcb or "",
            "ngay_kham": r.ngay_kham or "",
            "ho_ten_bn": r.ho_ten_bn or "",
            "nam_sinh": r.nam_sinh or "",
            "cap_bac": r.cap_bac or "",
            "don_vi_bn": r.don_vi_bn or "",
            "ct_chan_doan": r.ct_chan_doan or r.chan_doan or "",
            "ct_tinh_trang": r.ct_tinh_trang or "",
            "ct_phuong_tien": r.ct_phuong_tien or "",
            "ct_thoi_gian": (r.ct_thoi_gian or "").replace("T", " "),
            "ct_benh_vien": r.ct_benh_vien or "",
            "ct_dung_tuyen": True if r.ct_dung_tuyen is None else bool(r.ct_dung_tuyen),
            "ct_bac_si": r.ct_bac_si or r.bac_si_ten or "",
        }
        for i, r in enumerate(rows)
    ]
    return templates.TemplateResponse(
        request=request,
        name="print_baocao_chuyentuyen.html",
        context={
            "items": items,
            "total_count": len(items),
            "period_label": period_label,
            "cfg": cfg,
            "user": user,
            "province": province,
            "ngay_str": now.strftime("%d"),
            "thang_str": now.strftime("%m"),
            "nam_str": now.strftime("%Y"),
        }
    )

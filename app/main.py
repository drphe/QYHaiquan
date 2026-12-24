import io
import os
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
        add_col("kcb_dot_kham", "gio_kham", "VARCHAR(10) DEFAULT ''")
        add_col("kcb_dot_kham", "cap_bac", "VARCHAR(50) DEFAULT ''")
        add_col("kcb_dot_kham", "chuc_vu", "VARCHAR(100) DEFAULT ''")
        add_col("kcb_dot_kham", "trieu_chung", "TEXT DEFAULT ''")
        add_col("kcb_dot_kham", "ten_icd", "VARCHAR(255) DEFAULT ''")
        add_col("kcb_dot_kham", "is_locked", "BOOLEAN DEFAULT 0")

ensure_schema_migrations()


BASE_DIR = os.environ.get("QY_BASE_DIR", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
STATIC_DIR = os.path.join(BASE_DIR, "static")
TEMPLATES_DIR = os.path.join(BASE_DIR, "templates")
os.makedirs(STATIC_DIR, exist_ok=True)
os.makedirs(TEMPLATES_DIR, exist_ok=True)

app = FastAPI(title="Chăm sóc sức khỏe bộ đội - QYHaiquan")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
templates = Jinja2Templates(directory=TEMPLATES_DIR)

# In-memory session store (reset on server restart)
SESSIONS = {}

def hash_pw(pw: str) -> str:
    return hashlib.sha256(pw.encode("utf-8")).hexdigest()

def get_current_user(request: Request):
    token = request.cookies.get("qy_session")
    if token and token in SESSIONS:
        return SESSIONS[token]
    return None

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
    cfg = db.query(models.DonViConfig).first()
    return templates.TemplateResponse(
        request=request,
        name="home_portal.html",
        context={
            "user": user,
            "ten_don_vi": cfg.ten_don_vi if cfg and cfg.ten_don_vi else "Viện Y học Hải quân",
            "ten_don_vi_ql": cfg.ten_don_vi_ql if cfg and cfg.ten_don_vi_ql else "",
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
    return templates.TemplateResponse(request=request, name="nhapkho.html", context={"user": user})

@app.get("/kcb", response_class=HTMLResponse)
def page_kcb(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    return templates.TemplateResponse(request=request, name="kcb.html", context={"user": user})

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
        },
        "phong_ban": [
            {"id": p.id, "ten_phong_ban": p.ten_phong_ban, "ten_viet_tat": p.ten_viet_tat, "ds_don_vi_cap_duoi": p.ds_don_vi_cap_duoi}
            for p in pbs
        ]
    }

@app.post("/api/donvi")
def save_donvi(data: dict, db: Session = Depends(get_db)):
    cfg = db.query(models.DonViConfig).first()
    if not cfg:
        cfg = models.DonViConfig()
        db.add(cfg)
    cfg.ma_don_vi_ql = data.get("ma_don_vi_ql", "")
    cfg.ten_don_vi_ql = data.get("ten_don_vi_ql", "")
    cfg.ma_don_vi = data.get("ma_don_vi", "")
    cfg.ten_don_vi = data.get("ten_don_vi", "")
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
def save_nhanvien(data: dict, db: Session = Depends(get_db)):
    nv_id = data.get("id")
    if nv_id:
        nv = db.query(models.NhanVien).get(nv_id)
        if not nv:
            raise HTTPException(404)
        nv.ho_ten = data.get("ho_ten", nv.ho_ten)
        nv.so_cchn = data.get("so_cchn", "")
        nv.chuc_vu = data.get("chuc_vu", "")
        nv.so_dien_thoai = data.get("so_dien_thoai", "")
        nv.username = data.get("username", nv.username)
        if data.get("password"):
            nv.password_hash = hash_pw(data["password"])
    else:
        if db.query(models.NhanVien).filter_by(username=data.get("username")).first():
            raise HTTPException(400, "Tên đăng nhập đã tồn tại")
        nv = models.NhanVien(
            ho_ten=data.get("ho_ten", ""),
            so_cchn=data.get("so_cchn", ""),
            chuc_vu=data.get("chuc_vu", ""),
            so_dien_thoai=data.get("so_dien_thoai", ""),
            username=data.get("username", ""),
            password_hash=hash_pw(data.get("password") or "123456"),
            is_admin=bool(data.get("is_admin", False)),
            is_active=bool(data.get("is_active", True)),
        )
        db.add(nv)
    db.commit()
    return {"status": "ok", "id": nv.id}

@app.post("/api/nhanvien/{nv_id}/toggle")
def toggle_nhanvien(nv_id: int, data: dict, db: Session = Depends(get_db)):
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
def reset_pw_nhanvien(nv_id: int, db: Session = Depends(get_db)):
    nv = db.query(models.NhanVien).get(nv_id)
    if not nv:
        raise HTTPException(404)
    nv.password_hash = hash_pw("123456")
    db.commit()
    return {"status": "ok", "msg": "Đã reset mật khẩu về 123456"}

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
        {"id": r.id, "ma_thuoc": r.ma_thuoc, "ten_thuoc": r.ten_thuoc, "hoat_chat": r.hoat_chat,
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
    phieu = models.PhieuNhapKho(
        kho_nhap_ten=data.get("kho_nhap_ten", ""),
        loai_nhap=data.get("loai_nhap", "Nhập kho"),
        so_ct=data.get("so_ct", ""),
        theo_hoa_don=bool(data.get("theo_hoa_don", False)),
        so_hoa_don=data.get("so_hoa_don", ""),
        ngay_thang=data.get("ngay_thang", ""),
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
        ct = models.PhieuNhapKhoCT(
            loai=item.get("loai", "Thuốc"),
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
            thuoc.ton_kho = (thuoc.ton_kho or 0) + sl
            thuoc.don_gia = dg if dg > 0 else thuoc.don_gia
            thuoc.ngay_nhap = data.get("ngay_thang", "") or datetime.now().strftime("%Y-%m-%d")
            thuoc.han_sd = item.get("han_sd", "") or thuoc.han_sd
        else:
            db.add(models.DmThuoc(
                ten_thuoc=ten, hoat_chat=item.get("hoat_chat", ""),
                cach_dung=item.get("cach_dung", ""), dvt=item.get("dvt", "Viên"),
                don_gia=dg, ton_kho=sl, nuoc_sx=item.get("nuoc_sx", ""),
                lo_sx=item.get("lo_sx", ""), han_sd=item.get("han_sd", "")
            ))
    phieu.tong_tt = tong
    db.add(phieu)
    db.commit()
    return {"status": "ok", "id": phieu.id, "tong_tt": tong}

# ==================== API: ĐĂNG KÝ KCB ====================
@app.get("/api/kcb")
def list_kcb(ngay: str = "", q: str = "", db: Session = Depends(get_db)):
    query = db.query(models.KcbDotKham)
    if ngay:
        query = query.filter(models.KcbDotKham.ngay_kham == ngay)
    if q:
        like = f"%{q}%"
        query = query.filter((models.KcbDotKham.ho_ten_bn.ilike(like)) | (models.KcbDotKham.don_vi_bn.ilike(like)))
    rows = query.order_by(models.KcbDotKham.id.desc()).all()
    return [
        {"id": r.id, "ngay_kham": r.ngay_kham, "ho_ten_bn": r.ho_ten_bn, "nam_sinh": r.nam_sinh,
         "don_vi_bn": r.don_vi_bn, "bac_si_ten": r.bac_si_ten, "ma_icd": r.ma_icd,
         "chan_doan": r.chan_doan, "tong_cong": r.tong_cong, "is_locked": bool(r.is_locked), "gio_kham": r.gio_kham or ""}
        for r in rows
    ]

@app.post("/api/kcb")
def save_kcb(data: dict, db: Session = Depends(get_db)):
    kid = data.get("id")
    if kid:
        dk = db.query(models.KcbDotKham).get(kid)
        if not dk:
            raise HTTPException(404)
        if dk.is_locked:
            raise HTTPException(400, "Hồ sơ đang bị khóa, không thể sửa!")
        dk.thuoc_ct.clear()
        dk.dvkt_ct.clear()
    else:
        dk = models.KcbDotKham()
        db.add(dk)
    dk.ngay_kham = data.get("ngay_kham", datetime.now().strftime("%Y-%m-%d"))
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
        if not t.get("ten_thuoc"): continue
        sl = float(t.get("so_luong") or 0)
        dg = float(t.get("don_gia") or 0)
        tt = sl * dg
        t_thuoc += tt
        dk.thuoc_ct.append(models.KcbThuocCT(
            ten_thuoc=t["ten_thuoc"], dvt=t.get("dvt", ""), cach_dung=t.get("cach_dung", ""),
            so_luong=sl, don_gia=dg, thanh_tien=tt
        ))
    t_dvkt = 0.0
    for d in data.get("dvkt", []):
        if not d.get("ten_dvkt"): continue
        sl = float(d.get("so_luong") or 0)
        dg = float(d.get("don_gia") or 0)
        tt = sl * dg
        t_dvkt += tt
        dk.dvkt_ct.append(models.KcbDvktCT(
            ma_dvkt=d.get("ma_dvkt", ""), ten_dvkt=d["ten_dvkt"], dvt=d.get("dvt", ""),
            so_luong=sl, don_gia=dg, thanh_tien=tt
        ))
    dk.tong_tien_thuoc = t_thuoc
    dk.tong_tien_dvkt = t_dvkt
    dk.tong_cong = t_thuoc + t_dvkt
    db.commit()
    return {"status": "ok", "id": dk.id, "tong_cong": dk.tong_cong}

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
        "id": r.id, "ngay_kham": r.ngay_kham, "gio_kham": r.gio_kham or "",
        "ho_ten_bn": r.ho_ten_bn, "nam_sinh": r.nam_sinh or "", "gioi_tinh": r.gioi_tinh or "Nam",
        "cap_bac": r.cap_bac or "", "chuc_vu": r.chuc_vu or "", "don_vi_bn": r.don_vi_bn or "",
        "so_the_bhyt": r.so_the_bhyt or "", "noi_dk_kcb_ten": r.noi_dk_kcb_ten or "",
        "trieu_chung": r.trieu_chung or "", "bac_si_ten": r.bac_si_ten or "",
        "ma_icd": r.ma_icd or "", "ten_icd": r.ten_icd or "", "chan_doan": r.chan_doan or "",
        "is_locked": bool(r.is_locked), "tong_cong": r.tong_cong or 0,
        "dvkt": [{"ma_dvkt": d.ma_dvkt, "ten_dvkt": d.ten_dvkt, "dvt": d.dvt, "so_luong": d.so_luong, "don_gia": d.don_gia} for d in r.dvkt_ct],
        "thuoc": [{"ten_thuoc": t.ten_thuoc, "cach_dung": t.cach_dung, "dvt": t.dvt, "so_luong": t.so_luong, "don_gia": t.don_gia} for t in r.thuoc_ct],
    }

@app.post("/api/kcb/{kcb_id}/toggle-lock")
def toggle_lock_kcb(kcb_id: int, db: Session = Depends(get_db)):
    r = db.query(models.KcbDotKham).get(kcb_id)
    if not r:
        raise HTTPException(404)
    r.is_locked = not bool(r.is_locked)
    db.commit()
    return {"status": "ok", "is_locked": r.is_locked}

@app.delete("/api/kcb/{kcb_id}")
def delete_kcb(kcb_id: int, db: Session = Depends(get_db)):
    r = db.query(models.KcbDotKham).get(kcb_id)
    if not r:
        raise HTTPException(404)
    if r.is_locked:
        raise HTTPException(400, "Hồ sơ đang bị khóa, không thể xóa!")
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

@app.get("/api/khothuoc")
def list_khothuoc(exp: str = "all", q: str = "", db: Session = Depends(get_db)):
    from datetime import timedelta
    query = db.query(models.DmThuoc)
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
            "id": r.id, "ten_thuoc": r.ten_thuoc, "hoat_chat": r.hoat_chat or "",
            "dvt": r.dvt or "", "cach_dung": r.cach_dung or "",
            "ngay_nhap": r.ngay_nhap or "", "ton_kho": sl, "don_gia": dg,
            "thanh_tien": sl * dg, "han_sd": r.han_sd or "", "days_left": days_left
        })
    return result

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

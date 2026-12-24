from datetime import datetime
from sqlalchemy import Column, Integer, String, Float, Boolean, Text, DateTime, ForeignKey
from sqlalchemy.orm import relationship
from app.database import Base

class DonViConfig(Base):
    __tablename__ = "don_vi_config"
    id = Column(Integer, primary_key=True, index=True)
    ma_don_vi_ql = Column(String(50), default="")
    ten_don_vi_ql = Column(String(255), default="")
    ma_don_vi = Column(String(50), default="")
    ten_don_vi = Column(String(255), default="Phòng Quân y - Đơn vị")
    dia_chi = Column(String(255), default="")
    logo_url = Column(String(255), default="")
    app_author = Column(String(255), default="Bs. Nguyễn Văn Phê")
    app_phone = Column(String(100), default="")
    app_version = Column(String(50), default="1.0.0")

class PhongBanTrucThuoc(Base):
    __tablename__ = "phong_ban_truc_thuoc"
    id = Column(Integer, primary_key=True, index=True)
    ten_phong_ban = Column(String(255), nullable=False)
    ten_viet_tat = Column(String(50), default="")
    ds_don_vi_cap_duoi = Column(Text, default="")

class NhanVien(Base):
    __tablename__ = "nhan_vien"
    id = Column(Integer, primary_key=True, index=True)
    ho_ten = Column(String(255), nullable=False)
    so_cchn = Column(String(100), default="")
    chuc_vu = Column(String(100), default="Quân y đơn vị")
    so_dien_thoai = Column(String(30), default="")
    username = Column(String(100), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    is_admin = Column(Boolean, default=False)
    is_active = Column(Boolean, default=True)

class DmKho(Base):
    __tablename__ = "dm_kho"
    id = Column(Integer, primary_key=True, index=True)
    ma_kho = Column(String(50), nullable=False, index=True)
    ten_kho = Column(String(255), nullable=False)
    dia_chi = Column(String(255), default="")
    is_kho_tong = Column(Boolean, default=False)
    ly_do = Column(String(255), default="")
    is_active = Column(Boolean, default=True)

class DmDvkt(Base):
    __tablename__ = "dm_dvkt"
    id = Column(Integer, primary_key=True, index=True)
    ngay_ap_dung = Column(String(20), default="")
    is_active = Column(Boolean, default=True)
    khoa_nhom = Column(String(150), default="")
    ma_dvkt = Column(String(100), nullable=False, index=True)
    ten_dvkt = Column(String(255), nullable=False)
    phong_thuc_hien = Column(String(150), default="")
    ten_bao_hiem = Column(String(255), default="")
    don_gia = Column(Float, default=0.0)
    dvt = Column(String(50), default="Lần")
    nhom_bv = Column(String(150), default="")

class DmNoiDkKcb(Base):
    __tablename__ = "dm_noi_dk_kcb"
    id = Column(Integer, primary_key=True, index=True)
    ma_noi_dk = Column(String(50), nullable=False, index=True)
    ten_noi_dk = Column(String(255), nullable=False)
    is_dung_tuyen = Column(Boolean, default=True)

class DmThuoc(Base):
    __tablename__ = "dm_thuoc"
    id = Column(Integer, primary_key=True, index=True)
    ma_thuoc = Column(String(100), index=True, default="")
    loai = Column(String(50), default="Thuốc")
    ten_thuoc = Column(String(255), nullable=False)
    hoat_chat = Column(String(255), default="")
    cach_dung = Column(String(255), default="")
    dvt = Column(String(50), default="Viên")
    don_gia = Column(Float, default=0.0)
    ton_kho = Column(Float, default=0.0)
    nuoc_sx = Column(String(100), default="")
    lo_sx = Column(String(100), default="")
    han_sd = Column(String(50), default="")
    ngay_nhap = Column(String(20), default="")

class DmIcd(Base):
    __tablename__ = "dm_icd"
    id = Column(Integer, primary_key=True, index=True)
    ma_icd = Column(String(20), unique=True, index=True)
    ten_icd = Column(String(255), nullable=False)

class PhieuNhapKho(Base):
    __tablename__ = "phieu_nhap_kho"
    id = Column(Integer, primary_key=True, index=True)
    kho_nhap_id = Column(Integer, ForeignKey("dm_kho.id"), nullable=True)
    kho_nhap_ten = Column(String(255), default="")
    loai_nhap = Column(String(100), default="Nhập kho")
    so_ct = Column(String(100), default="")
    theo_hoa_don = Column(Boolean, default=False)
    so_hoa_don = Column(String(100), default="")
    ngay_thang = Column(String(20), default="")
    gio_phut = Column(String(20), default="")
    ngay_hoa_don = Column(String(20), default="")
    nguoi_nhap_hang = Column(String(150), default="")
    dia_chi_nhap = Column(String(255), default="")
    nha_cung_cap = Column(String(255), default="")
    dia_chi_ncc = Column(String(255), default="")
    nguoi_lap_phieu = Column(String(150), default="")
    tt_don_vi = Column(String(255), default="")
    ghi_chu = Column(Text, default="")
    nguoi_nhan = Column(String(150), default="")
    tong_tt = Column(Float, default=0.0)
    created_at = Column(DateTime, default=datetime.now)
    chi_tiet = relationship("PhieuNhapKhoCT", back_populates="phieu", cascade="all, delete-orphan")

class PhieuNhapKhoCT(Base):
    __tablename__ = "phieu_nhap_kho_ct"
    id = Column(Integer, primary_key=True, index=True)
    phieu_id = Column(Integer, ForeignKey("phieu_nhap_kho.id"))
    loai = Column(String(50), default="Thuốc")
    ten_hang = Column(String(255), nullable=False)
    hoat_chat = Column(String(255), default="")
    cach_dung = Column(String(255), default="")
    dvt = Column(String(50), default="Viên")
    so_luong = Column(Float, default=0.0)
    don_gia_sau_thue = Column(Float, default=0.0)
    thanh_tien = Column(Float, default=0.0)
    nuoc_sx = Column(String(100), default="")
    lo_sx = Column(String(100), default="")
    han_sd = Column(String(50), default="")
    phieu = relationship("PhieuNhapKho", back_populates="chi_tiet")

class KcbDotKham(Base):
    __tablename__ = "kcb_dot_kham"
    id = Column(Integer, primary_key=True, index=True)
    ma_kcb = Column(String(30), default="", index=True)
    ngay_kham = Column(String(20), nullable=False, index=True)
    gio_kham = Column(String(10), default="")
    cap_bac = Column(String(50), default="")
    chuc_vu = Column(String(100), default="")
    trieu_chung = Column(Text, default="")
    ten_icd = Column(String(255), default="")
    is_locked = Column(Boolean, default=False)
    ho_ten_bn = Column(String(255), nullable=False)
    nam_sinh = Column(String(20), default="")
    gioi_tinh = Column(String(20), default="Nam")
    cap_bac_chuc_vu = Column(String(150), default="")
    don_vi_bn = Column(String(255), default="")
    so_the_bhyt = Column(String(50), default="")
    noi_dk_kcb_id = Column(Integer, nullable=True)
    noi_dk_kcb_ten = Column(String(255), default="")
    dung_tuyen = Column(Boolean, default=True)
    bac_si_id = Column(Integer, nullable=True)
    bac_si_ten = Column(String(255), default="")
    ma_icd = Column(String(50), default="")
    chan_doan = Column(Text, default="")
    tong_tien_thuoc = Column(Float, default=0.0)
    tong_tien_dvkt = Column(Float, default=0.0)
    tong_cong = Column(Float, default=0.0)
    ghi_chu = Column(Text, default="")
    ct_tinh_trang = Column(Text, default="")
    ct_chan_doan = Column(Text, default="")
    ct_phuong_tien = Column(String(150), default="")
    ct_thoi_gian = Column(String(50), default="")
    ct_benh_vien = Column(String(255), default="")
    ct_dung_tuyen = Column(Boolean, default=True)
    ct_bac_si = Column(String(255), default="")
    created_at = Column(DateTime, default=datetime.now)
    thuoc_ct = relationship("KcbThuocCT", back_populates="dot_kham", cascade="all, delete-orphan")
    dvkt_ct = relationship("KcbDvktCT", back_populates="dot_kham", cascade="all, delete-orphan")

class KcbThuocCT(Base):
    __tablename__ = "kcb_thuoc_ct"
    id = Column(Integer, primary_key=True, index=True)
    dot_kham_id = Column(Integer, ForeignKey("kcb_dot_kham.id"))
    thuoc_id = Column(Integer, nullable=True)
    loai = Column(String(50), default="Thuốc")
    ten_thuoc = Column(String(255), nullable=False)
    dvt = Column(String(50), default="")
    cach_dung = Column(String(255), default="")
    so_luong = Column(Float, default=1.0)
    don_gia = Column(Float, default=0.0)
    thanh_tien = Column(Float, default=0.0)
    dot_kham = relationship("KcbDotKham", back_populates="thuoc_ct")

class KcbDvktCT(Base):
    __tablename__ = "kcb_dvkt_ct"
    id = Column(Integer, primary_key=True, index=True)
    dot_kham_id = Column(Integer, ForeignKey("kcb_dot_kham.id"))
    dvkt_id = Column(Integer, nullable=True)
    ma_dvkt = Column(String(100), default="")
    ten_dvkt = Column(String(255), nullable=False)
    dvt = Column(String(50), default="")
    so_luong = Column(Float, default=1.0)
    don_gia = Column(Float, default=0.0)
    thanh_tien = Column(Float, default=0.0)
    ket_qua = Column(Text, default="")
    nguoi_thuc_hien = Column(String(255), default="")
    da_tra_kq = Column(Boolean, default=False)
    dot_kham = relationship("KcbDotKham", back_populates="dvkt_ct")


class CanBoNhanVien(Base):
    __tablename__ = "can_bo_nhan_vien"
    id = Column(Integer, primary_key=True, index=True)
    ho_ten = Column(String(200), nullable=False, index=True)
    ngay_sinh = Column(String(20), default="")
    gioi_tinh = Column(String(10), default="Nam")
    ngay_nhap_ngu = Column(String(20), default="")
    cap_bac = Column(String(50), default="")
    chuc_vu = Column(String(100), default="")
    don_vi = Column(String(150), default="")       # ĐVCT
    phong_ban = Column(String(150), default="")    # Phòng/Ban
    dia_chi = Column(String(255), default="")
    so_dien_thoai = Column(String(50), default="")
    so_bhyt = Column(String(50), default="")
    the_tu = Column(String(20), default="")
    the_den = Column(String(20), default="")
    ma_noi_dk_kcb = Column(String(50), default="")


class DonThuocMau(Base):
    __tablename__ = "don_thuoc_mau"
    id = Column(Integer, primary_key=True, index=True)
    ten_benh = Column(String(255), nullable=False, index=True)
    ghi_chu = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.now)
    chi_tiet = relationship("DonThuocMauCT", back_populates="mau", cascade="all, delete-orphan")


class DonThuocMauCT(Base):
    __tablename__ = "don_thuoc_mau_ct"
    id = Column(Integer, primary_key=True, index=True)
    mau_id = Column(Integer, ForeignKey("don_thuoc_mau.id"))
    loai = Column(String(50), default="Thuốc")
    ten_thuoc = Column(String(255), nullable=False)
    dvt = Column(String(50), default="Viên")
    so_luong = Column(Float, default=1.0)
    cach_dung = Column(String(255), default="")
    mau = relationship("DonThuocMau", back_populates="chi_tiet")


class DvktMau(Base):
    __tablename__ = "dvkt_mau"
    id = Column(Integer, primary_key=True, index=True)
    ten_mau = Column(String(255), nullable=False, index=True)
    ghi_chu = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.now)
    chi_tiet = relationship("DvktMauCT", back_populates="mau", cascade="all, delete-orphan")


class DvktMauCT(Base):
    __tablename__ = "dvkt_mau_ct"
    id = Column(Integer, primary_key=True, index=True)
    mau_id = Column(Integer, ForeignKey("dvkt_mau.id"))
    ma_dvkt = Column(String(100), default="")
    ten_dvkt = Column(String(255), nullable=False)
    dvt = Column(String(50), default="Lần")
    so_luong = Column(Float, default=1.0)
    mau = relationship("DvktMau", back_populates="chi_tiet")

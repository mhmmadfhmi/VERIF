from pydantic import BaseModel, ConfigDict
from typing import Any, Dict, List, Optional


class LoginRequest(BaseModel):
    username: str
    password: str


class UserOut(BaseModel):
    id: int
    username: str
    email: str
    nama_lengkap: str
    jabatan: str
    role: str
    is_active: bool = True
    facility_id: int
    facility_nama: str = ""

    model_config = ConfigDict(from_attributes=True)


class UserCreateIn(BaseModel):
    username: str
    email: str
    nama_lengkap: str
    jabatan: str = "Staf Casemix"
    password: str
    role: str = "viewer"


class UserUpdateIn(BaseModel):
    nama_lengkap: Optional[str] = None
    jabatan: Optional[str] = None
    role: Optional[str] = None
    is_active: Optional[bool] = None
    password: Optional[str] = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class ColumnMappingUpdate(BaseModel):
    mapping: Dict[str, str]


class VclaimPreviewRequest(BaseModel):
    password: Optional[str] = None


class VclaimDuplicateCheckRequest(BaseModel):
    column_mapping: Optional[Dict[str, str]] = None
    excel_password: Optional[str] = None


class VclaimImportRequest(BaseModel):
    batch_id: int
    column_mapping: Optional[Dict[str, str]] = None
    excel_password: Optional[str] = None
    duplicate_action: Optional[str] = "overwrite"


class EklaimImportRequest(BaseModel):
    batch_id: int


class RunValidationRequest(BaseModel):
    periode: Optional[str] = None
    categories: Optional[List[str]] = None


class ValidationStatusUpdate(BaseModel):
    status_tindak_lanjut: str
    catatan_tindak_lanjut: Optional[str] = ""


class ValidationBulkStatusUpdate(BaseModel):
    ids: List[int]
    status_tindak_lanjut: str
    catatan_tindak_lanjut: Optional[str] = None


class LaporanTindakanAiResolveRequest(BaseModel):
    periode: Optional[str] = None
    tanggal_awal: Optional[str] = None
    tanggal_akhir: Optional[str] = None
    overwrite_existing: bool = False


class ValidationRuleIn(BaseModel):
    kategori: str
    kode_aturan: str
    nama_aturan: str
    deskripsi: str
    kondisi_json: Dict[str, Any] = {}
    referensi_regulasi: str = ""
    tanggal_berlaku: str = ""
    tingkat_keparahan: str = "tinggi"
    saran_perbaikan: str = ""
    is_active: bool = True


class ValidationRuleToggle(BaseModel):
    is_active: Optional[bool] = None
    tingkat_keparahan: Optional[str] = None
    deskripsi: Optional[str] = None
    saran_perbaikan: Optional[str] = None
    referensi_regulasi: Optional[str] = None
    tanggal_berlaku: Optional[str] = None

import csv
import io
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import pdfplumber

try:
    import pytesseract
    HAS_TESSERACT = True
except Exception:
    HAS_TESSERACT = False


EKLAIM_ALIASES = {
    "no_sep": ["no_sep", "nosep", "sep", "no. sep", "nomor_sep"],
    "no_kartu": ["no_kartu", "nokartu", "no_bpjs", "kartu_bpjs", "noka", "no. kartu"],
    "no_rm": ["no_rm", "norm", "mrn", "rekam_medis", "no. rm"],
    "nama_pasien": ["nama_pasien", "nama", "nama_peserta", "pasien"],
    "tgl_lahir": ["tgl_lahir", "birth_date", "tanggal_lahir"],
    "jenis_kelamin": ["jenis_kelamin", "jk", "gender", "sex", "kelamin"],
    "tgl_masuk": ["tgl_masuk", "admission_date", "tanggal_masuk", "tgl_mrs", "tgl_pelayanan", "tanggal_pelayanan"],
    "tgl_pulang": ["tgl_pulang", "discharge_date", "tanggal_pulang", "tgl_krs"],
    "los_hari": ["los_hari", "los", "lama_rawat"],
    "jenis_rawat": ["jenis_rawat", "ptd", "rawat", "jenis_pelayanan"],
    "kelas_rawat": ["kelas_rawat", "kelas", "kelas_bpjs"],
    "cara_pulang": ["cara_pulang", "discharge_status", "status_pulang"],
    "dpjp": ["dpjp", "dokter", "nama_dokter"],
    "icd10_utama": ["icd10_utama", "diag_utama", "diagnosa_utama", "pdx", "diaglist_utama"],
    "icd10_sekunder": ["icd10_sekunder", "diag_sekunder", "diagnosa_sekunder", "sdx", "diaglist"],
    "icd9_prosedur": ["icd9_prosedur", "prosedur", "proc_list", "proclist", "tindakan", "icd9"],
    "kode_inacbg": ["kode_inacbg", "inacbg", "cbg", "kode_cbg"],
    "deskripsi_inacbg": ["deskripsi_inacbg", "uraian_inacbg", "deskripsi_cbg"],
    "severity_level": ["severity_level", "severity", "level"],
    "tarif_inacbg": ["tarif_inacbg", "tarif_cbg", "klaim_inacbg"],
    "tarif_rs": ["tarif_rs", "tarif_rumah_sakit", "biaya_rs", "total_biaya_rs"],
    "ventilator_jam": ["ventilator_jam", "vent_hour", "ventilator", "lama_ventilator"],
    "icu_hari": ["icu_hari", "icu_los", "lama_icu", "hari_icu"],
    # 78-column E-Klaim TXT extended fields
    "kode_rs": ["kode_rs"],
    "kelas_rs": ["kelas_rs"],
    "kode_tarif": ["kode_tarif"],
    "ptd": ["ptd"],
    "birth_weight": ["birth_weight"],
    "adl1": ["adl1"],
    "adl2": ["adl2"],
    "in_sp": ["in_sp"],
    "in_sr": ["in_sr"],
    "in_si": ["in_si"],
    "in_sd": ["in_sd"],
    "subacute": ["subacute"],
    "chronic": ["chronic"],
    "sp": ["sp"],
    "sr": ["sr"],
    "si": ["si"],
    "sd": ["sd"],
    "tarif_subacute": ["tarif_subacute"],
    "tarif_chronic": ["tarif_chronic"],
    "deskripsi_sp": ["deskripsi_sp"],
    "tarif_sp": ["tarif_sp"],
    "deskripsi_sr": ["deskripsi_sr"],
    "tarif_sr": ["tarif_sr"],
    "deskripsi_si": ["deskripsi_si"],
    "tarif_si": ["tarif_si"],
    "deskripsi_sd": ["deskripsi_sd"],
    "tarif_sd": ["tarif_sd"],
    "total_tarif": ["total_tarif"],
    "tarif_poli_eks": ["tarif_poli_eks"],
    "icu_indikator": ["icu_indikator"],
    "umur_tahun": ["umur_tahun"],
    "umur_hari": ["umur_hari"],
    "payor_id": ["payor_id"],
    "coder_id": ["coder_id"],
    "versi_inacbg": ["versi_inacbg"],
    "versi_grouper": ["versi_grouper"],
    "c1": ["c1"],
    "c2": ["c2"],
    "c3": ["c3"],
    "c4": ["c4"],
    "prosedur_non_bedah": ["prosedur_non_bedah"],
    "prosedur_bedah": ["prosedur_bedah"],
    "konsultasi": ["konsultasi"],
    "tenaga_ahli": ["tenaga_ahli"],
    "keperawatan": ["keperawatan"],
    "penunjang": ["penunjang"],
    "radiologi": ["radiologi"],
    "laboratorium": ["laboratorium"],
    "pelayanan_darah": ["pelayanan_darah"],
    "rehabilitasi": ["rehabilitasi"],
    "kamar_akomodasi": ["kamar_akomodasi"],
    "rawat_intensif": ["rawat_intensif"],
    "obat": ["obat"],
    "alkes": ["alkes"],
    "bmhp": ["bmhp"],
    "sewa_alat": ["sewa_alat"],
    "obat_kronis": ["obat_kronis"],
    "obat_kemo": ["obat_kemo"],
}

DISCHARGE_STATUS_MAP = {
    "1": "Atas Persetujuan Dokter",
    "2": "Dirujuk",
    "3": "Atas Permintaan Sendiri",
    "4": "Meninggal",
    "5": "Lain-lain",
}

VCLAIM_CANONICAL_FIELDS = {
    "no_sep": ["no_sep", "no. sep", "nosep", "nomor sep", "sep", "sep rj/rd", "sep ri"],
    "no_kartu": ["no_kartu", "no. kartu", "nokartu", "nomor kartu", "no kartu bpjs", "noka", "no peserta"],
    "no_rm": ["no_rm", "no. rm", "norm", "no mr", "mr", "rekam medis"],
    "nama_pasien": ["nama_pasien", "nama peserta", "namapeserta", "nama pasien", "nama"],
    "tgl_sep": ["tgl_sep", "tgl. sep", "tglsep", "tanggal sep", "tgl reg", "tgl. reg", "tanggal reg", "tgl kunjungan", "tgl masuk", "tgl pelayanan"],
    "tgl_pulang": ["tgl_pulang", "tgl. pulang", "tglpulang", "tanggal pulang", "tgl keluar"],
    "poli_tujuan": ["poli_tujuan", "unit pelayanan", "poli", "poliklinik", "poli tujuan", "ruang akhir", "instalasi"],
    "jenis_pelayanan": ["jenis_pelayanan", "jenis rawat", "pelayanan", "layanan", "jns pelayanan", "rirj", "ri/rj"],
    "kelas_rawat": ["kelas_rawat", "kelas", "hak kelas", "kls rawat"],
    "diagnosa_awal": ["diagnosa_awal", "diagnosa / icd 10", "diagnosa", "diag awal", "kode icd", "icd10"],
    "faskes_perujuk": ["faskes_perujuk", "perujuk", "ppk perujuk", "asal rujukan"],
    "dpjp": ["dpjp", "dokter", "nama dpjp"],
    "status_klaim": ["status_klaim", "status grouping", "status", "status verifikasi"],
    "status_pulang": ["status_pulang", "cara_pulang", "kondisi_pulang", "status_keluar", "discharge_status", "ket_pulang"],
    "tgl_meninggal": ["tgl_meninggal", "tgl. meninggal", "tanggal meninggal", "tglmeninggal", "tgl wafat", "tanggal wafat"],
    "biaya_diajukan": ["biaya_diajukan", "tarif rs", "biaya", "tagihan", "tarif diajukan"],
    "biaya_disetujui": ["biaya_disetujui", "tarif inacbg", "biaya disetujui", "tarif cbg"],
    "pcare_kode_faskes": ["pcare_kode_faskes", "kode pcare", "faskes pcare", "ppk pcare"],
    "pcare_diagnosa": ["pcare_diagnosa", "diagnosa pcare", "icd pcare"],
}


def _normalize_header(h: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(h).strip().lower()).strip("_")


def _parse_float(val: Any) -> float:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return 0.0
    s = str(val).strip()
    if not s or s.lower() in {"nan", "none", "-", "null"}:
        return 0.0
    s = re.sub(r"[^\d,.\-]", "", s)
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        parts = s.split(",")
        if len(parts[-1]) == 2:
            s = s.replace(",", ".")
        else:
            s = s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        return 0.0


def _parse_int(val: Any, default: int = 0) -> int:
    try:
        return int(round(_parse_float(val)))
    except Exception:
        return default


def _split_codes(val: Any) -> List[str]:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return []
    s = str(val).strip()
    if not s or s.lower() in {"nan", "none", "-", "null"}:
        return []
    tokens = re.split(r"[;,|\s]+", s)
    return [t.strip().upper() for t in tokens if t.strip() and t.strip() not in {"-", "NONE", "NULL"}]


def _calc_los(tgl_masuk: str, tgl_pulang: str, jenis_rawat: str) -> int:
    if not tgl_masuk or not tgl_pulang:
        return 1 if jenis_rawat == "RJ" else 1
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            d1 = datetime.strptime(tgl_masuk[:10], fmt)
            d2 = datetime.strptime(tgl_pulang[:10], fmt)
            diff = (d2 - d1).days + 1
            return max(1, diff) if diff >= 0 else diff
        except ValueError:
            continue
    return 1


def _normalize_date(val: Any) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    if isinstance(val, datetime):
        return val.strftime("%Y-%m-%d")
    s = str(val).strip()
    if not s or s.lower() in {"nan", "none", "nat", "-"}:
        return ""
    date_part = s.split()[0]
    for candidate in (date_part, s[:10]):
        for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d", "%Y%m%d"):
            try:
                return datetime.strptime(candidate, fmt).strftime("%Y-%m-%d")
            except ValueError:
                continue
    return s[:20]


def parse_eklaim_txt(raw_bytes: bytes) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Parse E-Klaim TXT (supports tab, pipe '|', or semicolon ';' delimited files,
    with standard header names or positional INA-CBG TXT layout).
    Returns (parsed_claims, error_rows).
    """
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw_bytes.decode("latin-1", errors="replace")

    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return [], [{"row": 0, "raw": "", "reason": "File TXT kosong atau tidak memiliki baris data."}]

    sample = lines[0]
    delimiter = "\t"
    for cand in ["\t", "|", ";", ","]:
        if sample.count(cand) >= 3:
            delimiter = cand
            break

    reader = csv.reader(lines, delimiter=delimiter)
    rows = list(reader)
    if not rows:
        return [], [{"row": 0, "raw": "", "reason": "Tidak ada baris yang dapat dibaca."}]

    first_norm = [_normalize_header(c) for c in rows[0]]
    all_alias_tokens = {a for aliases in EKLAIM_ALIASES.values() for a in aliases}
    has_header = any(tok in all_alias_tokens for tok in first_norm)

    col_index_map: Dict[str, int] = {}
    data_start_idx = 0
    if has_header:
        data_start_idx = 1
        for idx, col in enumerate(first_norm):
            for field, aliases in EKLAIM_ALIASES.items():
                if col in aliases and field not in col_index_map:
                    col_index_map[field] = idx
    else:
        # Fallback positional INA-CBG export layout
        positional_fields = [
            "no_sep", "no_kartu", "no_rm", "nama_pasien", "tgl_lahir", "jenis_kelamin",
            "tgl_masuk", "tgl_pulang", "jenis_rawat", "kelas_rawat", "cara_pulang",
            "dpjp", "icd10_utama", "icd10_sekunder", "icd9_prosedur", "kode_inacbg",
            "deskripsi_inacbg", "severity_level", "tarif_inacbg", "tarif_rs",
        ]
        for idx, field in enumerate(positional_fields):
            col_index_map[field] = idx

    parsed: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []

    for row_num, cols in enumerate(rows[data_start_idx:], start=data_start_idx + 1):
        if len(cols) < 5:
            errors.append({
                "row": row_num,
                "raw": delimiter.join(cols)[:200],
                "reason": f"Jumlah kolom terlalu sedikit ({len(cols)} kolom). Minimal 5 kolom diperlukan.",
            })
            continue

        def get_val(field: str, default: str = "") -> str:
            idx = col_index_map.get(field)
            if idx is None or idx >= len(cols):
                return default
            return cols[idx].strip()

        no_sep = get_val("no_sep")
        if not no_sep:
            errors.append({
                "row": row_num,
                "raw": delimiter.join(cols)[:200],
                "reason": "Kolom No. SEP kosong sehingga klaim tidak dapat diidentifikasi.",
            })
            continue

        jenis_rawat_raw = get_val("jenis_rawat", "RI").upper()
        if jenis_rawat_raw in {"1", "RI", "RAWAT INAP", "INAP"}:
            jenis_rawat = "RI"
        elif jenis_rawat_raw in {"2", "RJ", "RAWAT JALAN", "JALAN"}:
            jenis_rawat = "RJ"
        else:
            jenis_rawat = jenis_rawat_raw[:20] or "RI"

        tgl_masuk = _normalize_date(get_val("tgl_masuk"))
        tgl_pulang = _normalize_date(get_val("tgl_pulang")) or tgl_masuk
        los_from_col = _parse_int(get_val("los_hari", "0"))
        los_hari = los_from_col if los_from_col > 0 else _calc_los(tgl_masuk, tgl_pulang, jenis_rawat)

        sex_raw = get_val("jenis_kelamin", "L").strip().upper()
        if sex_raw in {"1", "L", "LAKI-LAKI", "M"}:
            jenis_kelamin = "L"
        elif sex_raw in {"2", "P", "PEREMPUAN", "F"}:
            jenis_kelamin = "P"
        else:
            jenis_kelamin = (sex_raw[:1] or "L")

        cara_raw = get_val("cara_pulang", "1").strip()
        cara_pulang = DISCHARGE_STATUS_MAP.get(cara_raw, cara_raw or "Atas Persetujuan Dokter")

        diaglist_raw = get_val("icd10_sekunder")
        proclist_raw = get_val("icd9_prosedur")
        icd10_utama = get_val("icd10_utama").upper()
        if icd10_utama in {"-", "NONE", "NULL"}:
            icd10_utama = ""
        icd10_sekunder = _split_codes(diaglist_raw)
        # Handle if diaglist includes primary diag first when icd10_utama is empty
        if not icd10_utama and icd10_sekunder:
            icd10_utama = icd10_sekunder[0]
            icd10_sekunder = icd10_sekunder[1:]

        icd9_prosedur = _split_codes(proclist_raw)
        kode_inacbg = get_val("kode_inacbg").upper()
        if kode_inacbg in {"-", "NONE", "NULL"}:
            kode_inacbg = ""
        severity_level = get_val("severity_level").upper()
        if not severity_level and kode_inacbg:
            if kode_inacbg.endswith("-III"):
                severity_level = "III"
            elif kode_inacbg.endswith("-II"):
                severity_level = "II"
            elif kode_inacbg.endswith("-I"):
                severity_level = "I"
            else:
                severity_level = "I"

        tarif_inacbg = _parse_float(get_val("tarif_inacbg"))
        total_tarif = _parse_float(get_val("total_tarif"))
        if tarif_inacbg <= 0 and total_tarif > 0:
            tarif_inacbg = total_tarif
        tarif_rs = _parse_float(get_val("tarif_rs"))

        row_errors = []
        if not icd10_utama:
            row_errors.append("Diagnosis utama (ICD-10) kosong")
        if tarif_inacbg <= 0 and tarif_rs <= 0:
            row_errors.append("Tarif INA-CBG dan Tarif RS bernilai 0")

        raw_dict = {}
        if has_header:
            for idx, h in enumerate(rows[0]):
                if idx < len(cols):
                    raw_dict[h.strip()] = cols[idx].strip()
        else:
            raw_dict = {f"kolom_{i+1}": c.strip() for i, c in enumerate(cols)}

        parsed.append({
            "no_sep": no_sep,
            "no_kartu": get_val("no_kartu"),
            "no_rm": get_val("no_rm"),
            "nama_pasien": get_val("nama_pasien"),
            "tgl_lahir": _normalize_date(get_val("tgl_lahir")),
            "jenis_kelamin": jenis_kelamin,
            "tgl_masuk": tgl_masuk,
            "tgl_pulang": tgl_pulang,
            "los_hari": los_hari,
            "jenis_rawat": jenis_rawat,
            "kelas_rawat": get_val("kelas_rawat", "3"),
            "cara_pulang": cara_pulang,
            "dpjp": get_val("dpjp"),
            "icd10_utama": icd10_utama,
            "icd10_sekunder": icd10_sekunder,
            "icd9_prosedur": icd9_prosedur,
            "kode_inacbg": kode_inacbg,
            "deskripsi_inacbg": get_val("deskripsi_inacbg"),
            "severity_level": severity_level or "I",
            "tarif_inacbg": tarif_inacbg,
            "tarif_rs": tarif_rs,
            "ventilator_jam": _parse_int(get_val("ventilator_jam", "0")),
            "icu_hari": _parse_int(get_val("icu_hari", "0")),
            # Full 78-column TXT parity fields
            "kode_rs": get_val("kode_rs"),
            "kelas_rs": get_val("kelas_rs"),
            "kode_tarif": get_val("kode_tarif"),
            "ptd": get_val("ptd") or jenis_rawat_raw,
            "birth_weight": _parse_float(get_val("birth_weight", "0")),
            "diaglist_raw": diaglist_raw,
            "proclist_raw": proclist_raw,
            "adl1": _parse_int(get_val("adl1", "0")),
            "adl2": _parse_int(get_val("adl2", "0")),
            "in_sp": get_val("in_sp"),
            "in_sr": get_val("in_sr"),
            "in_si": get_val("in_si"),
            "in_sd": get_val("in_sd"),
            "subacute": get_val("subacute"),
            "chronic": get_val("chronic"),
            "sp": get_val("sp"),
            "sr": get_val("sr"),
            "si": get_val("si"),
            "sd": get_val("sd"),
            "tarif_subacute": _parse_float(get_val("tarif_subacute", "0")),
            "tarif_chronic": _parse_float(get_val("tarif_chronic", "0")),
            "deskripsi_sp": get_val("deskripsi_sp"),
            "tarif_sp": _parse_float(get_val("tarif_sp", "0")),
            "deskripsi_sr": get_val("deskripsi_sr"),
            "tarif_sr": _parse_float(get_val("tarif_sr", "0")),
            "deskripsi_si": get_val("deskripsi_si"),
            "tarif_si": _parse_float(get_val("tarif_si", "0")),
            "deskripsi_sd": get_val("deskripsi_sd"),
            "tarif_sd": _parse_float(get_val("tarif_sd", "0")),
            "total_tarif": total_tarif or tarif_inacbg,
            "tarif_poli_eks": _parse_float(get_val("tarif_poli_eks", "0")),
            "icu_indikator": _parse_int(get_val("icu_indikator", "0")),
            "umur_tahun": _parse_int(get_val("umur_tahun", "0")),
            "umur_hari": _parse_int(get_val("umur_hari", "0")),
            "payor_id": get_val("payor_id"),
            "coder_id": get_val("coder_id"),
            "versi_inacbg": get_val("versi_inacbg"),
            "versi_grouper": get_val("versi_grouper"),
            "c1": get_val("c1"),
            "c2": get_val("c2"),
            "c3": get_val("c3"),
            "c4": get_val("c4"),
            "prosedur_non_bedah": _parse_float(get_val("prosedur_non_bedah", "0")),
            "prosedur_bedah": _parse_float(get_val("prosedur_bedah", "0")),
            "konsultasi": _parse_float(get_val("konsultasi", "0")),
            "tenaga_ahli": _parse_float(get_val("tenaga_ahli", "0")),
            "keperawatan": _parse_float(get_val("keperawatan", "0")),
            "penunjang": _parse_float(get_val("penunjang", "0")),
            "radiologi": _parse_float(get_val("radiologi", "0")),
            "laboratorium": _parse_float(get_val("laboratorium", "0")),
            "pelayanan_darah": _parse_float(get_val("pelayanan_darah", "0")),
            "rehabilitasi": _parse_float(get_val("rehabilitasi", "0")),
            "kamar_akomodasi": _parse_float(get_val("kamar_akomodasi", "0")),
            "rawat_intensif": _parse_float(get_val("rawat_intensif", "0")),
            "obat": _parse_float(get_val("obat", "0")),
            "alkes": _parse_float(get_val("alkes", "0")),
            "bmhp": _parse_float(get_val("bmhp", "0")),
            "sewa_alat": _parse_float(get_val("sewa_alat", "0")),
            "obat_kronis": _parse_float(get_val("obat_kronis", "0")),
            "obat_kemo": _parse_float(get_val("obat_kemo", "0")),
            "raw_data": raw_dict,
            "is_valid": len(row_errors) == 0,
            "parse_errors": row_errors,
        })

    return parsed, errors


def _decrypt_excel_if_needed(raw_bytes: bytes, password: str = "") -> bytes:
    """Decrypt password-protected OLE2/OOXML Excel files when encrypted."""
    try:
        import msoffcrypto

        office_file = msoffcrypto.OfficeFile(io.BytesIO(raw_bytes))
        if not office_file.is_encrypted():
            return raw_bytes
        if not (password or "").strip():
            raise ValueError(
                "File Excel terproteksi password. Masukkan password file Excel terlebih dahulu."
            )
        decrypted = io.BytesIO()
        try:
            office_file.load_key(password=password)
            office_file.decrypt(decrypted)
        except Exception as exc:
            raise ValueError(
                "Password file Excel salah atau gagal membuka proteksi file."
            ) from exc
        return decrypted.getvalue()
    except ValueError:
        raise
    except Exception:
        # Plain unencrypted OOXML (.xlsx) files are ZIP archives, not OLE2
        return raw_bytes


def _read_csv_dataframe(raw_bytes: bytes) -> pd.DataFrame:
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw_bytes.decode("latin-1", errors="replace")
    try:
        df = pd.read_csv(io.StringIO(text), sep=None, engine="python", dtype=str)
    except Exception:
        df = pd.read_csv(io.StringIO(text), dtype=str)
    df = df.dropna(how="all")
    df.columns = [str(c).strip() for c in df.columns]
    return df


def read_excel_dataframe(
    raw_bytes: bytes, filename: str = "", password: str = ""
) -> pd.DataFrame:
    ext = filename.lower().split(".")[-1] if "." in filename else "xlsx"
    if ext == "csv":
        return _read_csv_dataframe(raw_bytes)
    raw_bytes = _decrypt_excel_if_needed(raw_bytes, password=password)
    if raw_bytes[:4] == b"PK\x03\x04":
        engine = "openpyxl"
    else:
        engine = "xlrd" if ext == "xls" else "openpyxl"
    try:
        df = pd.read_excel(io.BytesIO(raw_bytes), engine=engine, dtype=str)
    except Exception:
        try:
            df = pd.read_excel(io.BytesIO(raw_bytes), dtype=str)
        except Exception:
            # Handle plain CSV text exported with an .xls extension
            if b"\x00" not in raw_bytes[:512] and (b"," in raw_bytes[:512] or b";" in raw_bytes[:512]):
                return _read_csv_dataframe(raw_bytes)
            raise
    df = df.dropna(how="all")
    df.columns = [str(c).strip() for c in df.columns]
    return df


def _clean_vclaim_diagnosa_awal(raw: str) -> str:
    s = (raw or "").strip()
    if not s or s.lower() in {"-", "--", "belum koding", "none", "null", "nan"}:
        return ""
    m = re.match(r"^([A-Z]\d{2}(?:\.[0-9A-Z]{1,2})?)\s*-\s*\[", s, re.IGNORECASE)
    if m:
        return m.group(1).upper()
    return s.upper()[:20]


def read_vclaim_dataframe(
    raw_bytes: bytes,
    filename: str = "",
    password: str = "",
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """
    Read V-Claim or SIMGOS Kunjungan ('LaporanPengunjungPerPasien') spreadsheets into
    a clean DataFrame plus source metadata:
      {"source_format": "simgos"|"vclaim", "default_jenis_pelayanan": str, "prefer_sep": "rj"|"ri", "header_row": int}
    """
    rows = _iter_spreadsheet_raw_rows(
        raw_bytes, filename=filename, password=password, max_sheets=1
    )
    if rows:
        header_idx: Optional[int] = None
        banner_lines: List[str] = []
        for r_idx, row in enumerate(rows[:25]):
            vals = [_cell_to_str(c) for c in row]
            norms = {_normalize_header(v) for v in vals if v}
            has_simgos_sep = bool({"sep_rj_rd", "sep_ri"} & norms)
            has_any_sep = has_simgos_sep or bool({"no_sep", "nosep", "nomor_sep"} & norms)
            has_simgos_cols = bool(
                {"nama_pasien", "nomor_kartu", "unit_pelayanan", "nopen"} & norms
            )
            banner_joined = " ".join(banner_lines).upper()
            is_simgos_banner = (
                "LAPORAN PENGUNJUNG" in banner_joined
                or "LAPORAN KUNJUNGAN" in banner_joined
            )
            if (has_simgos_sep and has_simgos_cols) or (
                is_simgos_banner and has_any_sep and has_simgos_cols
            ):
                header_idx = r_idx
                break
            non_empty_text = " ".join(v for v in vals if v)
            if non_empty_text:
                banner_lines.append(non_empty_text)

        if header_idx is not None:
            banner_up = " ".join(banner_lines).upper()
            if "RAWAT INAP" in banner_up and "RAWAT JALAN" not in banner_up:
                default_layanan = "Rawat Inap"
                prefer_sep = "ri"
            elif "RAWAT JALAN" in banner_up:
                default_layanan = "Rawat Jalan"
                prefer_sep = "rj"
            elif any(k in banner_up for k in ("GAWAT DARURAT", "RAWAT DARURAT", "IGD")):
                default_layanan = "Rawat Jalan"
                prefer_sep = "rj"
            else:
                default_layanan = ""
                prefer_sep = "rj"

            raw_header = rows[header_idx]
            kept_indices: List[int] = []
            raw_names: List[str] = []
            for c_idx, cell in enumerate(raw_header):
                name = _cell_to_str(cell)
                if name:
                    kept_indices.append(c_idx)
                    raw_names.append(name)

            # Collect non-empty data rows after header (skipping JasperReports blank spacers)
            raw_data_rows: List[List[str]] = []
            for row in rows[header_idx + 1 :]:
                vals = [
                    _cell_to_str(row[c_idx]) if c_idx < len(row) else ""
                    for c_idx in kept_indices
                ]
                if not any(vals):
                    continue
                raw_data_rows.append(vals)

            # Disambiguate duplicate header names (especially SIMGOS's two 'Status' columns)
            status_positions = [
                i for i, nm in enumerate(raw_names) if _normalize_header(nm) == "status"
            ]
            clean_names = list(raw_names)
            if len(status_positions) >= 2:
                for order_idx, col_pos in enumerate(status_positions):
                    samples = [
                        r[col_pos].strip().lower()
                        for r in raw_data_rows[:25]
                        if col_pos < len(r) and r[col_pos].strip()
                    ]
                    if samples and all(s in {"lama", "baru"} for s in samples[:10]):
                        clean_names[col_pos] = "Status Pengunjung"
                    elif any(
                        tok in s
                        for s in samples[:10]
                        for tok in ("grouping", "kirim", "klaim", "verif", "final")
                    ):
                        clean_names[col_pos] = "Status Grouping"
                    elif order_idx == 0:
                        clean_names[col_pos] = "Status Pengunjung"
                    else:
                        clean_names[col_pos] = "Status Grouping"

            seen_counts: Dict[str, int] = {}
            final_headers: List[str] = []
            for nm in clean_names:
                cnt = seen_counts.get(nm, 0) + 1
                seen_counts[nm] = cnt
                final_headers.append(nm if cnt == 1 else f"{nm} ({cnt})")

            df_simgos = pd.DataFrame(raw_data_rows, columns=final_headers)
            return df_simgos, {
                "source_format": "simgos",
                "default_jenis_pelayanan": default_layanan,
                "prefer_sep": prefer_sep,
                "header_row": header_idx + 1,
            }

    df = read_excel_dataframe(raw_bytes, filename, password=password)
    return df, {
        "source_format": "vclaim",
        "default_jenis_pelayanan": "",
        "prefer_sep": "rj",
        "header_row": 1,
    }


def detect_vclaim_column_mapping(
    columns: List[str],
    prefer_sep: str = "rj",
) -> Dict[str, str]:
    """
    Returns {canonical_field: source_column_name} for detected V-Claim or SIMGOS headers.
    """
    mapping: Dict[str, str] = {}
    norm_cols = {col: _normalize_header(col) for col in columns}

    for canonical, aliases in VCLAIM_CANONICAL_FIELDS.items():
        if canonical == "no_sep" and prefer_sep == "ri":
            ordered_aliases = [
                "sep ri",
                "no_sep",
                "no. sep",
                "nosep",
                "nomor sep",
                "sep",
                "sep rj/rd",
            ]
        else:
            ordered_aliases = list(aliases)
        norm_aliases = [_normalize_header(a) for a in ordered_aliases]
        # Exact match first (respecting alias priority)
        matched = None
        for alias in norm_aliases:
            for col, ncol in norm_cols.items():
                if ncol == alias and col not in mapping.values():
                    matched = col
                    break
            if matched:
                break
        # Substring fallback
        if not matched:
            for col, ncol in norm_cols.items():
                if any(
                    a in ncol or (len(ncol) >= 4 and ncol in a)
                    for a in norm_aliases
                    if len(a) >= 4
                ):
                    if col not in mapping.values():
                        matched = col
                        break
        if matched:
            mapping[canonical] = matched
    return mapping


def parse_vclaim_excel(
    raw_bytes: bytes,
    filename: str,
    custom_mapping: Optional[Dict[str, str]] = None,
    password: str = "",
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, str], List[str]]:
    df, source_meta = read_vclaim_dataframe(raw_bytes, filename, password=password)
    source_format = source_meta.get("source_format", "vclaim")
    default_layanan = source_meta.get("default_jenis_pelayanan", "")
    prefer_sep = source_meta.get("prefer_sep", "rj")
    header_row = int(source_meta.get("header_row", 1) or 1)

    columns = list(df.columns)
    detected_mapping = detect_vclaim_column_mapping(columns, prefer_sep=prefer_sep)
    active_mapping = dict(detected_mapping)
    if custom_mapping:
        for k, v in custom_mapping.items():
            if v and v in columns:
                active_mapping[k] = v
            elif v == "":
                active_mapping.pop(k, None)

    norm_to_col = {_normalize_header(c): c for c in columns}
    sep_rj_col = norm_to_col.get("sep_rj_rd")
    sep_ri_col = norm_to_col.get("sep_ri")

    parsed: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []

    for idx, row in df.iterrows():
        row_num = int(idx) + header_row + 1
        row_dict = {str(k): ("" if pd.isna(v) else str(v).strip()) for k, v in row.items()}

        def get_field(canonical: str, default: str = "") -> str:
            col = active_mapping.get(canonical)
            if not col:
                return default
            return row_dict.get(col, default)

        no_sep = get_field("no_sep")
        used_fallback_layanan = ""
        if not no_sep and source_format == "simgos":
            mapped_sep_col = active_mapping.get("no_sep", "")
            if sep_ri_col and sep_ri_col != mapped_sep_col and row_dict.get(sep_ri_col):
                no_sep = row_dict[sep_ri_col]
                used_fallback_layanan = "Rawat Inap"
            elif sep_rj_col and sep_rj_col != mapped_sep_col and row_dict.get(sep_rj_col):
                no_sep = row_dict[sep_rj_col]
                used_fallback_layanan = "Rawat Jalan"

        if not no_sep:
            nama_val = get_field("nama_pasien")
            kartu_val = get_field("no_kartu")
            if source_format == "simgos" and not nama_val and not kartu_val:
                continue
            errors.append({
                "row": row_num,
                "raw": str(row_dict)[:200],
                "reason": "Kolom No. SEP kosong atau belum terpetakan.",
            })
            continue

        raw_layanan = get_field("jenis_pelayanan").strip()
        layanan_up = raw_layanan.upper()
        if layanan_up in {"1", "RI", "RAWAT INAP", "INAP"}:
            jenis_pelayanan = "Rawat Inap"
        elif layanan_up in {"2", "RJ", "RAWAT JALAN", "JALAN"}:
            jenis_pelayanan = "Rawat Jalan"
        elif raw_layanan:
            jenis_pelayanan = raw_layanan
        elif used_fallback_layanan:
            jenis_pelayanan = used_fallback_layanan
        elif default_layanan:
            jenis_pelayanan = default_layanan
        elif source_format == "simgos":
            mapped_sep_norm = _normalize_header(active_mapping.get("no_sep", ""))
            jenis_pelayanan = "Rawat Inap" if mapped_sep_norm == "sep_ri" else "Rawat Jalan"
        else:
            jenis_pelayanan = ""

        stored_raw = dict(row_dict)
        stored_raw["_sumber_import"] = source_format
        stored_raw["_from_vclaim"] = source_format != "simgos"

        parsed.append({
            "no_sep": no_sep,
            "no_kartu": get_field("no_kartu"),
            "no_rm": get_field("no_rm"),
            "nama_pasien": get_field("nama_pasien"),
            "tgl_sep": _normalize_date(get_field("tgl_sep")),
            "tgl_pulang": _normalize_date(get_field("tgl_pulang")),
            "poli_tujuan": get_field("poli_tujuan"),
            "jenis_pelayanan": jenis_pelayanan,
            "kelas_rawat": get_field("kelas_rawat"),
            "diagnosa_awal": _clean_vclaim_diagnosa_awal(get_field("diagnosa_awal")),
            "faskes_perujuk": get_field("faskes_perujuk"),
            "dpjp": get_field("dpjp"),
            "status_klaim": get_field("status_klaim"),
            "status_pulang": get_field("status_pulang"),
            "tgl_meninggal": _normalize_date(get_field("tgl_meninggal")),
            "biaya_diajukan": _parse_float(get_field("biaya_diajukan")),
            "biaya_disetujui": _parse_float(get_field("biaya_disetujui")),
            "pcare_kode_faskes": get_field("pcare_kode_faskes"),
            "pcare_diagnosa": get_field("pcare_diagnosa").upper(),
            "raw_data": stored_raw,
        })

    return parsed, errors, active_mapping, columns


def _detect_sheet_titles(pages_text: List[str], full_text: str) -> Tuple[Dict[str, bool], List[Dict[str, Any]], Dict[str, str], Dict[str, List[Tuple[int, str]]]]:
    """
    Detect standard hospital claim bundle sheets from SEP through Rincian Biaya Pelayanan Pasien,
    including Lembar Konsultasi and Hasil Penunjang (Radiologi/Lab/USG), recording matched page
    numbers, actual headings, and per-page text slices.
    """
    sheet_specs = [
        ("sep", "1. SEP (SURAT ELEGIBILITAS PESERTA)", ["surat elegibilitas peserta", "surat eligibilitas peserta"]),
        ("pengkajian", "2. PENGKAJIAN HARIAN PASIEN RAWAT JALAN", ["pengkajian harian pasien", "pengkajian awal", "pengkajian medis", "resume medis"]),
        ("konsultasi", "3. LEMBAR KONSULTASI", ["lembar konsultasi", "jawaban konsul", "formulir assesmen layanan kedokteran fisik"]),
        ("penunjang", "4. HASIL PENUNJANG (RADIOLOGI / LAB / USG)", ["hasil laboratorium", "hasil radiologi", "hasil pemeriksaan :", "hasil pemeriksaan usg", "hasil pemeriksaan radiologi", "pemeriksaan ultrasonografi", "usg abdomen", "dpjp laboratorium", "dokter radiologi", "nilai normal"]),
        ("rincian_biaya", "5. RINCIAN BIAYA PELAYANAN PASIEN", ["rincian biaya pelayanan pasien", "rincian biaya", "total tagihan"]),
        ("tindakan", "TINDAKAN MEDIS JKN / UMUM", ["tindakan medis jkn", "tindakan medis", "laporan tindakan", "laporan operasi"]),
        ("resep", "RESEP RAWAT JALAN / INAP", ["resep rawat jalan", "resep rawat inap", "resep obat", "daftar resep"]),
    ]

    non_penunjang_headers = [
        "surat elegibilitas peserta",
        "pengkajian harian pasien",
        "lembar konsultasi",
        "rincian biaya pelayanan pasien",
        "resep rawat jalan",
        "resep rawat inap",
        "tindakan medis jkn",
    ]

    sheet_checks: Dict[str, bool] = {}
    sheets_found: List[Dict[str, Any]] = []
    sheet_texts: Dict[str, str] = {}
    sheet_pages_map: Dict[str, List[Tuple[int, str]]] = {}

    for key, canonical_title, keywords in sheet_specs:
        matched_pages: List[int] = []
        matched_title = ""
        combined_pages: List[str] = []
        page_entries: List[Tuple[int, str]] = []
        for idx, ptxt in enumerate(pages_text, start=1):
            lower_p = (ptxt or "").lower()
            # Prevent Rincian Biaya / SEP / Pengkajian / Konsultasi / Resep pages from falsely matching Penunjang
            if key == "penunjang" and any(h in lower_p for h in non_penunjang_headers):
                continue
            hit_kw = next((kw for kw in keywords if kw in lower_p), None)
            if hit_kw:
                matched_pages.append(idx)
                combined_pages.append(ptxt)
                page_entries.append((idx, ptxt))
                if not matched_title:
                    for line in ptxt.splitlines():
                        if hit_kw in line.lower():
                            matched_title = line.strip()[:100]
                            break
                    if not matched_title:
                        matched_title = canonical_title

        # Fallback for single-page synthetic test PDFs where keywords appear in full_text
        present = len(matched_pages) > 0
        if not present and len(pages_text) <= 2 and key != "penunjang":
            lower_all = full_text.lower()
            if any(kw in lower_all for kw in keywords):
                present = True
                matched_pages = [1]
                matched_title = canonical_title
                combined_pages = [full_text]
                page_entries = [(1, full_text)]

        sheet_checks[key] = present
        sheet_texts[key] = "\n".join(combined_pages)
        sheet_pages_map[key] = page_entries
        sheets_found.append({
            "key": key,
            "label": canonical_title,
            "detected_title": matched_title if present else "",
            "present": present,
            "required": key in {"sep", "pengkajian", "rincian_biaya"},
            "pages": matched_pages,
        })

    return sheet_checks, sheets_found, sheet_texts, sheet_pages_map


def _strip_diagnosa_labels(text: str) -> str:
    """Strip leading 'Diagnosa Primer/Sekunder/Utama/Banding : Diagnosa:' labels and split merged diagnoses."""
    if not text:
        return ""
    from app.services.coding_helper import split_merged_diagnosa
    return split_merged_diagnosa(text)


def _extract_pengkajian_medis_fields(pengkajian_txt: str, full_text: str, page_num: int = 0) -> Dict[str, Any]:
    """
    Extract Klinik/Poli, Dokter, and all 6 mandatory Pengkajian Medis fields:
    Diagnosis (A), Subyektif (S), Obyektif (O), Rencana Terapi (P), Instruksi (I), Tindakan.
    """
    src = pengkajian_txt or full_text

    def _clean_block(m) -> str:
        if not m:
            return ""
        val = re.sub(r"\s+", " ", m.group(1)).strip(" :-\n\t")
        return val[:220]

    # Extract Poli / Klinik Tujuan (may sit 1-3 lines below 'Klinik Tujuan' in table header)
    poli_klinik = ""
    poli_m = re.search(
        r"Klinik\s*Tujuan(?:[^\n]*\n){1,3}[^\n]*?\b(Poli\s+[A-Za-z ]+|Instalasi\s+[A-Za-z ]+|Klinik\s+[A-Za-z ]+|IGD)\b",
        src,
        re.IGNORECASE,
    )
    if poli_m:
        poli_klinik = poli_m.group(1).strip()
    # Keep only the first line so a trailing patient name is never merged into Poli
    if poli_klinik:
        poli_klinik = poli_klinik.split("\n")[0].strip()
    if not poli_klinik:
        poli_m2 = re.search(r"(?:Poli(?:/Ruang)?|Klinik\s*Tujuan)\s*[:\-]\s*([^\n]{3,60})", src, re.IGNORECASE)
        if poli_m2:
            poli_klinik = poli_m2.group(1).strip()

    tgl_w_m = re.search(r"(\d{2}[-/]\d{2}[-/]\d{4}\s+\d{2}:\d{2}:\d{2})", src)
    tanggal_waktu = tgl_w_m.group(1) if tgl_w_m else ""

    diag_a_m = re.search(
        r"Diagnosis\s*\(A\)\s*[:\-]\s*(.*?)(?=\n\s*Subyektif\s*\(S\)|$)",
        src,
        re.IGNORECASE | re.DOTALL,
    )
    raw_diag_a = diag_a_m.group(1).strip(" :-\n\t")[:300] if diag_a_m else ""
    if not raw_diag_a:
        icd10_m = re.search(r"ICD\s*10\s*Utama\s*[:\-]?\s*([^\n]+)", src, re.IGNORECASE)
        raw_diag_a = icd10_m.group(1).strip() if icd10_m else ""
    # Preserve multi-line breaks & split merged diagnoses like 'LBPOA Genu' / 'SciaticaOA genu'
    diagnosis_a = _strip_diagnosa_labels(raw_diag_a)

    subyektif_m = re.search(
        r"Subyektif\s*\(S\)\s*[:\-]\s*(.*?)(?=\n\s*Obyektif\s*\(O\)|$)",
        src,
        re.IGNORECASE | re.DOTALL,
    )
    subyektif_s = _clean_block(subyektif_m)
    if not subyektif_s:
        keluhan_m = re.search(r"Keluhan\s*Utama\s*[:\-]\s*([^\n]+)", src, re.IGNORECASE)
        subyektif_s = keluhan_m.group(1).strip() if keluhan_m else ""

    obyektif_m = re.search(
        r"Obyektif\s*\(O\)\s*[:\-]\s*(.*?)(?=\n\s*Rencana\s*Terapi\s*\(P\)|$)",
        src,
        re.IGNORECASE | re.DOTALL,
    )
    obyektif_o = _clean_block(obyektif_m)

    rencana_m = re.search(
        r"Rencana\s*Terapi\s*\(P\)\s*[:\-]\s*(.*?)(?=\n\s*Instruksi\s*\(I\)|$)",
        src,
        re.IGNORECASE | re.DOTALL,
    )
    rencana_terapi_p = _clean_block(rencana_m)

    instruksi_m = re.search(
        r"Instruksi\s*\(I\)\s*[:\-]\s*(.*?)(?=\n\s*Tindakan|\n\s*Dirujuk|$)",
        src,
        re.IGNORECASE | re.DOTALL,
    )
    instruksi_i = _clean_block(instruksi_m)

    tindakan_m = re.search(
        r"(?:\n|^)\s*Tindakan\s*[:\-]?\s*(.*?)(?=\n\s*Dirujuk\s*/\s*Konsul|\n\s*Nama\s*Obat|$)",
        src,
        re.IGNORECASE | re.DOTALL,
    )
    tindakan_pengkajian = _clean_block(tindakan_m)

    dokter_ttd_m = re.search(
        r"Nama\s+dan\s+Tanda\s+Tangan\s+Dokter[^\n]*\n\s*(dr\.?[^\n]+)",
        src,
        re.IGNORECASE,
    )
    dokter_pengkajian = dokter_ttd_m.group(1).strip() if dokter_ttd_m else ""
    if dokter_pengkajian:
        # Trim patient name if it sits on the same extracted OCR line after Sp.XXX
        dokter_pengkajian = re.sub(r"\s+[A-Z]{2,}(?:\s+[A-Z]{2,})+,\s*(?:TN|NY|AN|NN|DRS).*$", "", dokter_pengkajian).strip()

    return {
        "halaman": page_num,
        "poli": poli_klinik,
        "tanggal_waktu": tanggal_waktu,
        "diagnosis_a": diagnosis_a,
        "subyektif_s": subyektif_s,
        "obyektif_o": obyektif_o,
        "rencana_terapi_p": rencana_terapi_p,
        "instruksi_i": instruksi_i,
        "tindakan": tindakan_pengkajian,
        "dokter_pengkajian": dokter_pengkajian,
    }


def _extract_penunjang_results(penunjang_txt: str) -> Tuple[List[Dict[str, str]], str]:
    """
    Extract structured lab parameters (e.g. Glukosa, Kolestrol Total, FT4, Hb, dll.)
    and narrative radiology/USG findings from penunjang sheets.
    """
    if not penunjang_txt:
        return [], ""

    hasil_list: List[Dict[str, str]] = []
    # Pattern 1: Tabular Lab row e.g. "Kolestrol Total 200 mg/dL 0.00 - 200.00" or "Glukosa Puasa 112 mg/dL 70 - 110"
    lab_row_re = re.compile(
        r"^([A-Za-z][A-Za-z0-9\s\-\/\(\)\.]{2,40}?)\s+([<>]?\d+(?:[.,]\d+)?|Positif|Negatif|Reaktif|Non[\s\-]?Reaktif)\s+([A-Za-z\?/%µ\^0-9\.\*]+(?:\s*/\s*[A-Za-z0-9]+)?)(?:\s+([0-9\.,\s\-<>]+))?$",
        re.IGNORECASE,
    )
    skip_words = {"tanggal", "jam", "no. rm", "no. lab", "nip.", "page", "sample", "telp", "kode pos", "dokter"}

    for raw_line in penunjang_txt.splitlines():
        line = raw_line.strip()
        if not line or len(line) < 6:
            continue
        low = line.lower()
        if any(sw in low for sw in skip_words):
            continue
        m = lab_row_re.match(line)
        if m:
            param = m.group(1).strip()
            val = m.group(2).strip()
            unit = (m.group(3) or "").strip()
            norm = (m.group(4) or "").strip()
            if param.lower() not in {"pemeriksaan", "hasil", "satuan", "nilai normal", "kimia", "tiroid", "hematologi"}:
                hasil_list.append({
                    "parameter": param,
                    "hasil": val,
                    "satuan": unit,
                    "nilai_normal": norm,
                })

    # Pattern 2: Narrative Radiology / USG ("HASIL PEMERIKSAAN : ... Kesan : ...")
    ringkasan_hasil = ""
    nar_m = re.search(
        r"HASIL\s*PEMERIKSAAN\s*[:\-]\s*(.*?)(?=\n\s*(?:Banjarmasin|Dokter|DPJP|Powered)|$)",
        penunjang_txt,
        re.IGNORECASE | re.DOTALL,
    )
    if nar_m:
        ringkasan_hasil = re.sub(r"\s+", " ", nar_m.group(1)).strip()[:360]
    elif hasil_list:
        ringkasan_hasil = "; ".join(
            f"{h['parameter']}: {h['hasil']} {h['satuan']}".strip()
            for h in hasil_list[:6]
        )

    return hasil_list, ringkasan_hasil


def _extract_rincian_items(rincian_txt: str) -> List[Dict[str, str]]:
    """
    Extract itemized service/action rows from 'RINCIAN BIAYA PELAYANAN PASIEN'
    (e.g. 'Konsul Dokter Rawat Jalan Dengan Rujukan (Spesialis) ( dr. ... )').
    """
    if not rincian_txt:
        return []

    items: List[Dict[str, str]] = []
    in_table = False
    current_unit = ""
    current_lines: List[str] = []
    current_total = ""

    date_row_re = re.compile(
        r"^(.*?)\s*(\d{2}/\d{2}/\d{4}\s+\d{2}:\d{2}:\d{2})\s+[\d,\.]+\s+Rp\.?\s*[\d\.]+\s+Rp\.?\s*([\d\.]+)\s*$",
        re.IGNORECASE,
    )
    stop_prefixes = ("total rs", "total tagihan", "penjamin", "perawat / bidan", "banjarmasin", "halaman ", "pasien / keluarga", "catatan:")

    def _flush_item():
        if current_lines:
            joined = re.sub(r"\s+", " ", " ".join(current_lines)).strip()
            if joined:
                items.append({
                    "unit": current_unit,
                    "nama_item": joined,
                    "total": current_total,
                })
        current_lines.clear()

    for raw_ln in rincian_txt.splitlines():
        ln = raw_ln.strip()
        if not ln:
            continue
        low = ln.lower()
        if "unit layanan" in low and "item/tindakan" in low:
            in_table = True
            continue
        if not in_table:
            continue
        if any(low.startswith(sp) for sp in stop_prefixes):
            _flush_item()
            if low.startswith("total rs") or low.startswith("penjamin"):
                in_table = False
            continue
        if low.startswith("rawat jalan [") or low.startswith("rawat inap ["):
            continue
        if low.startswith("jumlah "):
            _flush_item()
            current_total = ""
            continue

        m = date_row_re.match(ln)
        if m:
            _flush_item()
            first_part = m.group(1).strip()
            current_total = m.group(3).strip()
            if first_part:
                current_lines.append(first_part)
            continue

        # Continuation line of current item unless a clear unit header starts
        is_unit_header = bool(
            re.match(
                r"^(?:Poli(?:\s|$)|Instalasi(?:\s|$)|Depo\s|Radiologi|Laboratorium|Farmasi|IGD|Hemodialisa|Kamar\s)",
                ln,
                re.IGNORECASE,
            )
        )
        if current_lines and not is_unit_header:
            current_lines.append(ln)
        else:
            # New unit header (e.g. "Poli THT", "Instalasi Rehab Medik", "Radiologi", "Laboratorium Klinis", "Depo Obat Sentral")
            _flush_item()
            current_unit = ln

    _flush_item()
    return items


def extract_pdf_text_and_analyze(raw_bytes: bytes, filename: str) -> Dict[str, Any]:
    """
    Extract text page-by-page from PDF using pdfplumber; if image-only scan, try Tesseract OCR
    (graceful fallback if binary unavailable), detect the 5 anti-pending Rekam Medis sheets:
    1. SEP (Surat Elegibilitas Peserta: No SEP, Nama, No RM, DPJP)
    2. Pengkajian Harian Pasien Rawat Jalan (Diagnosis A, Subyektif S, Obyektif O, Rencana Terapi P, Instruksi I, Tindakan)
    3. Lembar Konsultasi (when referenced/required or attached)
    4. Hasil Penunjang (Radiologi, Lab, USG, dll. when ordered/billed or attached)
    5. Rincian Biaya Pelayanan Pasien
    and produce anti-pending notes to avoid BPJS claim pending.
    """
    pages_text: List[str] = []
    ocr_used = False
    ocr_error = ""

    try:
        with pdfplumber.open(io.BytesIO(raw_bytes)) as pdf:
            for page in pdf.pages:
                txt = page.extract_text() or ""
                if len(txt.strip()) < 25 and HAS_TESSERACT:
                    try:
                        img = page.to_image(resolution=200).original
                        ocr_txt = pytesseract.image_to_string(img, lang="ind+eng")
                        if len(ocr_txt.strip()) > len(txt.strip()):
                            txt = ocr_txt
                            ocr_used = True
                    except Exception as exc:
                        ocr_error = str(exc)
                pages_text.append(txt)
    except Exception as exc:
        return {
            "readable": False,
            "ocr_used": False,
            "text": "",
            "error": f"Gagal membaca PDF {filename}: {exc}",
        }

    full_text = "\n".join(pages_text).strip()
    readable = len(full_text) >= 40

    # Extract No. SEP
    sep_match = re.search(
        r"\b([0-9]{4}[A-Z][0-9]{3}[0-9]{2}[0-9]{2}[A-Z0-9]{7,8}|SEP[-:\s]*([A-Z0-9]{15,22}))\b",
        full_text,
        re.IGNORECASE,
    )
    no_sep = ""
    if sep_match:
        no_sep = (sep_match.group(2) or sep_match.group(1)).strip().upper()
    else:
        labeled_sep = re.search(r"No\.?\s*SEP(?:/Klaim)?\s*[:\-]\s*([A-Z0-9\-]{8,25})", full_text, re.IGNORECASE)
        if labeled_sep:
            no_sep = labeled_sep.group(1).strip().upper()

    m_rm_fmt = re.search(r"\b(\d{2}[-\.]\d{2}[-\.]\d{2}[-\.]\d{2})\b", full_text)
    rm_match = re.search(
        r"(?:No\.?\s*(?:RM|Rekam\s*Medis)|Nomor\s*Rekam\s*Medis|MR\.?)\s*[:\.\-]?\s*([0-9A-Z\-\.]{4,20})",
        full_text,
        re.IGNORECASE,
    )
    no_rm = m_rm_fmt.group(1).strip() if m_rm_fmt else (rm_match.group(1).strip() if rm_match else "")

    kartu_match = re.search(r"No\.?\s*Kartu(?:/Jaminan)?\s*[:\-]\s*([0-9]{8,20})", full_text, re.IGNORECASE)
    no_kartu = kartu_match.group(1).strip() if kartu_match else ""

    nama_match = re.search(r"Nama\s*(?:Pasien|Peserta)?\s*[:\-]\s*([A-Za-z\s\.,']{3,60})", full_text, re.IGNORECASE)
    nama_pasien = ""
    if nama_match:
        raw_name = nama_match.group(1).split("\n")[0].strip()
        raw_name = re.sub(r"\s+(?:Jns\.?\s*Rawat|Cara\s*Bayar|Tgl\.?\s*Lahir|No\.?\s*Registrasi).*$", "", raw_name, flags=re.IGNORECASE).strip()
        nama_pasien = raw_name

    # Detect sheets
    sheet_checks, sheets_found, sheet_texts, sheet_pages_map = _detect_sheet_titles(pages_text, full_text)

    sep_txt = sheet_texts.get("sep") or full_text
    pengkajian_txt = sheet_texts.get("pengkajian") or ""
    konsultasi_txt = sheet_texts.get("konsultasi") or ""
    penunjang_txt = sheet_texts.get("penunjang") or ""
    rincian_txt = sheet_texts.get("rincian_biaya") or ""
    tindakan_txt = sheet_texts.get("tindakan") or ""
    resep_txt = sheet_texts.get("resep") or ""

    # Extract ALL Pengkajian Harian sheets (Item #5: if 2+ sheets, show all with their Poli)
    pengkajian_pages = sheet_pages_map.get("pengkajian") or []
    if pengkajian_pages:
        pengkajian_medis_list = [
            _extract_pengkajian_medis_fields(ptxt, full_text, page_num=pno)
            for pno, ptxt in pengkajian_pages
        ]
    else:
        pengkajian_medis_list = []

    pengkajian_medis = pengkajian_medis_list[0] if pengkajian_medis_list else _extract_pengkajian_medis_fields(pengkajian_txt, full_text)

    # Determine contextual necessity of Konsultasi & Penunjang (Item #4)
    lower_text = full_text.lower()
    lower_pengkajian = (pengkajian_txt or "").lower()
    lower_rincian = (rincian_txt or "").lower()
    lower_tindakan = (tindakan_txt or "").lower()

    konsultasi_required = bool(
        sheet_checks.get("konsultasi")
        or "nomor konsul" in lower_pengkajian
        or "rujuk rehab" in lower_pengkajian
        or "jawaban konsul" in lower_pengkajian
        or len(pengkajian_pages) > 1
    )
    rincian_penunjang_keywords = [
        "laboratorium",
        "radiologi",
        "usg",
        "ct scan",
        "mri",
        "ekg",
        "ekokardiografi",
        "patologi",
        "rontgen",
        "immuno-serologi",
        "kimia klinik",
        "hematologi",
    ]
    rincian_penunjang_hits = [k for k in rincian_penunjang_keywords if k in lower_rincian]
    penunjang_order_keywords = rincian_penunjang_keywords + ["- lab", "p) : lab"]
    penunjang_ordered = any(k in lower_pengkajian or k in lower_tindakan for k in penunjang_order_keywords)
    penunjang_required = bool(
        sheet_checks.get("penunjang")
        or bool(rincian_penunjang_hits)
        or penunjang_ordered
    )

    for sf in sheets_found:
        if sf["key"] == "konsultasi":
            sf["required"] = konsultasi_required
        elif sf["key"] == "penunjang":
            sf["required"] = penunjang_required

    # Extract SEP DPJP & fields
    dokter_m = re.search(r"(?:Dokter(?:\s*Perujuk)?)\s*[:\-]\s*([^\n]{4,80})", sep_txt or full_text, re.IGNORECASE)
    dokter_pdf = ""
    if dokter_m:
        dokter_pdf = re.sub(r"\s+(?:Poli\s*Perujuk|Diagnosa|Jns\.?\s*Kunjungan).*$", "", dokter_m.group(1), flags=re.IGNORECASE).strip()

    poli_m = re.search(r"(?:Sub/Spesialis|Klinik\s*Tujuan|Poli(?:/Ruang)?)\s*[:\-]\s*([^\n]{3,70})", sep_txt or full_text, re.IGNORECASE)
    poli_pdf = ""
    if poli_m:
        poli_pdf = re.sub(r"\s+(?:Assesment|Tujuan).*$", "", poli_m.group(1), flags=re.IGNORECASE).strip()

    faskes_m = re.search(r"Faskes\s*Perujuk\s*[:\-]\s*([^\n]{3,80})", sep_txt or full_text, re.IGNORECASE)
    faskes_perujuk_pdf = ""
    if faskes_m:
        faskes_perujuk_pdf = re.sub(r"\s+Kelas\s+Hak.*$", "", faskes_m.group(1), flags=re.IGNORECASE).strip()

    diag_sep_m = re.search(r"Diagnosa\s*Awal\s*[:\-]\s*([^\n]{2,100})", sep_txt, re.IGNORECASE)
    diagnosa_sep_pdf = ""
    if diag_sep_m:
        diagnosa_sep_pdf = re.sub(r"\s+Kelas\s+Rawat.*$", "", diag_sep_m.group(1), flags=re.IGNORECASE).strip()

    tgl_m = re.search(r"(?:Tgl\.?\s*SEP|Tanggal\s*(?:Pelayanan|Masuk|SEP)|Tanggal)\s*[:\-]\s*([0-9]{2}[\-\/][0-9]{2}[\-\/][0-9]{2,4}|[0-9]{4}[\-\/][0-9]{2}[\-\/][0-9]{2})", sep_txt or full_text, re.IGNORECASE)
    tanggal_text = _normalize_date(tgl_m.group(1)) if tgl_m else ""

    # Check 4 Medical Record clinical components + Pengkajian Medis A, S, O, P, I, Tindakan
    anamnesis_ok = bool(pengkajian_medis["subyektif_s"]) or any(k in lower_text for k in ["anamnesis", "keluhan utama", "riwayat penyakit", "subjektif", "subyektif"])
    pemeriksaan_fisik_ok = bool(pengkajian_medis["obyektif_o"]) or any(k in lower_text for k in ["pemeriksaan fisik", "tanda vital", "tekanan darah", "tekanan :", "nadi", "suhu", "objektif", "obyektif"])
    diagnosis_ok = bool(pengkajian_medis["diagnosis_a"]) or any(k in lower_text for k in ["diagnosis (a)", "diagnosis", "diagnosa", "icd 10 utama", "icd-10", "icd 10"])
    rencana_terapi_ok = bool(pengkajian_medis["rencana_terapi_p"] or pengkajian_medis["instruksi_i"]) or any(k in lower_text for k in ["rencana terapi", "instruksi (i)", "tatalaksana", "medikamentosa", "resep", "aturan pakai"])

    # Build komponen_kurang & anti_pending_notes
    komponen_kurang: List[str] = []
    anti_pending_notes: List[str] = []

    if not sheet_checks.get("sep"):
        komponen_kurang.append("1. Lembar SEP (SURAT ELEGIBILITAS PESERTA) tidak ditemukan")
    else:
        if not no_sep:
            komponen_kurang.append("SEP: Nomor SEP kosong")
        if not nama_pasien:
            komponen_kurang.append("SEP: Nama Pasien kosong")
        if not no_rm:
            komponen_kurang.append("SEP: Nomor RM kosong")
        if not dokter_pdf:
            komponen_kurang.append("SEP: Nama DPJP kosong")

    if not sheet_checks.get("pengkajian"):
        komponen_kurang.append("2. Lembar PENGKAJIAN HARIAN PASIEN RAWAT JALAN tidak ditemukan")
    else:
        if not pengkajian_medis["diagnosis_a"]:
            komponen_kurang.append("Pengkajian Medis: Diagnosis (A) kosong")
        if not pengkajian_medis["subyektif_s"]:
            komponen_kurang.append("Pengkajian Medis: Subyektif (S) / Keluhan Utama kosong")
        if not pengkajian_medis["obyektif_o"]:
            komponen_kurang.append("Pengkajian Medis: Obyektif (O) / Pemeriksaan Fisik kosong")
        if not pengkajian_medis["rencana_terapi_p"]:
            anti_pending_notes.append("Rencana Terapi (P) pada Pengkajian Medis kosong (hanya Instruksi (I) terisi) — lengkapi untuk mencegah pending.")
        if not pengkajian_medis["instruksi_i"] and not pengkajian_medis["rencana_terapi_p"]:
            komponen_kurang.append("Pengkajian Medis: Rencana Terapi (P) & Instruksi (I) kosong")
        if not pengkajian_medis["tindakan"] and not sheet_checks.get("tindakan"):
            anti_pending_notes.append("Kolom Tindakan pada Pengkajian Medis kosong.")
        if "0.00/0.00" in (pengkajian_medis["obyektif_o"] + " " + (pengkajian_txt or "")):
            anti_pending_notes.append("Tanda Vital tekanan darah tercatat 0.00/0.00 mmHg — verifikasi pengisian tanda vital sebelum pengajuan klaim.")

    if konsultasi_required and not sheet_checks.get("konsultasi"):
        komponen_kurang.append("3. Lembar Konsultasi (rujukan konsul internal tercatat namun lampiran tidak ditemukan)")

    if penunjang_required and not sheet_checks.get("penunjang"):
        if rincian_penunjang_hits:
            jenis_tagihan = ", ".join(h.title() for h in rincian_penunjang_hits[:4])
            komponen_kurang.append(
                f"4. Hasil Penunjang tidak ditemukan padahal terdapat penunjang ({jenis_tagihan}) di Rincian Biaya Pelayanan Pasien"
            )
            anti_pending_notes.append(
                f"Rincian Biaya menagihkan pemeriksaan penunjang ({jenis_tagihan}), tetapi lembar Hasil Penunjang tidak ada — status Tidak Lengkap & berisiko klaim pending."
            )
        else:
            komponen_kurang.append("4. Hasil Penunjang (Radiologi/Lab/USG diorder namun lampiran hasil tidak ditemukan)")
            anti_pending_notes.append(
                "Order pemeriksaan penunjang tercatat pada pengkajian/tindakan namun lembar Hasil Penunjang belum dilampirkan."
            )

    if not sheet_checks.get("rincian_biaya"):
        komponen_kurang.append("5. Lembar RINCIAN BIAYA PELAYANAN PASIEN tidak ditemukan")

    if not anamnesis_ok and "Anamnesis" not in " ".join(komponen_kurang):
        komponen_kurang.append("Anamnesis / Subyektif (S)")
    if not pemeriksaan_fisik_ok and "Obyektif" not in " ".join(komponen_kurang):
        komponen_kurang.append("Pemeriksaan Fisik / Obyektif (O)")
    if not diagnosis_ok and "Diagnosis" not in " ".join(komponen_kurang):
        komponen_kurang.append("Diagnosis (A)")
    if not rencana_terapi_ok and "Rencana Terapi" not in " ".join(komponen_kurang):
        komponen_kurang.append("Rencana Terapi (P) / Instruksi (I)")

    # Extract Konsultasi metadata (all pages matching Konsultasi / Assesmen)
    konsultasi_pages = sheet_pages_map.get("konsultasi") or []
    konsultasi_list: List[Dict[str, Any]] = []
    for pno, ktxt in konsultasi_pages:
        k_no_m = re.search(r"Nomor(?:\s*Konsul)?\s*[:\-]\s*([0-9]{8,30})", ktxt, re.IGNORECASE)
        k_asal_m = re.search(r"Poliklinik\s*Asal\s*[:\-]\s*([^\n]+)", ktxt, re.IGNORECASE)
        k_tujuan_m = re.search(r"Poliklinik\s*Tujuan\s*[:\-]\s*([^\n]+)", ktxt, re.IGNORECASE)
        k_perujuk_m = re.search(r"Dokter\s*Perujuk\s*[:\-]\s*([^\n]+)", ktxt, re.IGNORECASE)
        k_dokter_m = re.search(r"(?:Jawaban\s*Konsul[\s\S]{0,160}?Dokter|Diisi\s*oleh\s*Dokter|Cap\s*dan\s*Tanda\s*Tangan)\s*[:\-]?\s*([^\n]+)", ktxt, re.IGNORECASE)
        k_hasil_m = re.search(r"(?:Hasil\s*Konsul|Tatalaksana\s*KFR)\s*[:\-]?\s*([^\n]+(?:\n[^\n]+)?)", ktxt, re.IGNORECASE)
        first_title = next((ln.strip() for ln in ktxt.splitlines() if any(t in ln.lower() for t in ["lembar konsultasi", "formulir assesmen", "jawaban konsul"])), "Lembar Konsultasi")
        konsultasi_list.append({
            "halaman": pno,
            "judul": first_title[:80],
            "nomor_konsul": k_no_m.group(1).strip() if k_no_m else "",
            "poli_asal": k_asal_m.group(1).strip() if k_asal_m else "",
            "poli_tujuan": k_tujuan_m.group(1).strip() if k_tujuan_m else ("Poli Rehabilitasi Medik" if "rehabilitas" in ktxt.lower() else ""),
            "dokter_perujuk": k_perujuk_m.group(1).strip() if k_perujuk_m else "",
            "dokter_konsulen": k_dokter_m.group(1).strip() if k_dokter_m else "",
            "hasil_konsul": re.sub(r"\s+", " ", k_hasil_m.group(1)).strip() if k_hasil_m else "",
        })

    konsul_no_m = re.search(r"Nomor(?:\s*Konsul)?\s*[:\-]\s*([0-9]{8,30})", konsultasi_txt or pengkajian_txt, re.IGNORECASE)
    konsul_asal_m = re.search(r"Poliklinik\s*Asal\s*[:\-]\s*([^\n]+)", konsultasi_txt, re.IGNORECASE)
    konsul_tujuan_m = re.search(r"Poliklinik\s*Tujuan\s*[:\-]\s*([^\n]+)", konsultasi_txt, re.IGNORECASE)
    konsul_dokter_m = re.search(r"Jawaban\s*Konsul[\s\S]{0,160}?Dokter\s*[:\-]\s*([^\n]+)", konsultasi_txt, re.IGNORECASE)
    konsul_hasil_m = re.search(r"Hasil\s*Konsul\s*[:\-]\s*([^\n]+(?:\n[^\n]+)?)", konsultasi_txt, re.IGNORECASE)

    # Extract Penunjang metadata + actual numeric/narrative results (Item #6)
    no_lab_m = re.search(r"No\.?\s*(?:Lab|Registrasi)\s*[:\-][ \t]*([A-Z0-9 \-]{4,40})", penunjang_txt, re.IGNORECASE)
    ket_klinis_m = re.search(r"(?:Ket\.?\s*Klinis|KLINIS|Diagnosa)\s*[:\-][ \t]*([^\n]{2,100})", penunjang_txt, re.IGNORECASE)
    jenis_pen_m = re.search(r"(Hasil\s*Laboratorium|Pemeriksaan\s*Ultrasonografi[^\n]*|HASIL\s*PEMERIKSAAN[^\n]*|Radiologi[^\n]*)", penunjang_txt, re.IGNORECASE)
    dpjp_pen_m = re.search(r"(?:DPJP\s*Laboratorium|Dokter\s*Radiologi|Dokter\s*Perujuk)[^\n]*\n\s*(dr\.?[^\n]+)", penunjang_txt, re.IGNORECASE)
    penunjang_hasil_list, penunjang_ringkasan = _extract_penunjang_results(penunjang_txt)

    # Extract Rincian Biaya metadata + itemized services
    no_tagihan_m = re.search(r"No\.?\s*Tagihan\s*[:\-]\s*([A-Z0-9\-]{4,30})", rincian_txt or full_text, re.IGNORECASE)
    diag_rincian_m = re.search(r"Diagnos[ae]\s*[:\-]\s*([^\n]{2,80})", rincian_txt, re.IGNORECASE)
    diagnosa_rincian_pdf = diag_rincian_m.group(1).strip() if diag_rincian_m else ""
    rincian_items = _extract_rincian_items(rincian_txt)
    rincian_items_summary = " ; ".join(it["nama_item"] for it in rincian_items)

    total_biaya_m = re.search(r"Total\s*(?:RS|Tagihan)\s*[:\-]\s*Rp\.?\s*([0-9\.,]+)", rincian_txt or full_text, re.IGNORECASE)
    total_biaya_pdf = 0.0
    if total_biaya_m:
        raw_rp = total_biaya_m.group(1).strip().rstrip(".")
        if re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", raw_rp):
            raw_rp = raw_rp.replace(".", "").replace(",", ".")
        total_biaya_pdf = _parse_float(raw_rp)

    diag_tindakan_m = re.search(r"Diagnos[ae](?:/DD)?\s*[:\-]\s*([^\n]{2,80})", tindakan_txt, re.IGNORECASE)
    diagnosa_tindakan_pdf = diag_tindakan_m.group(1).strip() if diag_tindakan_m else ""

    diagnosa_pengkajian_pdf = pengkajian_medis["diagnosis_a"]
    tindakan_m = re.search(r"(?:Jenis\s*Tindakan|Nama\s*Tindakan|Tindakan|Prosedur|ICD\s*9)\s*[:\-]\s*([^\n]{2,120})", tindakan_txt or pengkajian_txt or full_text, re.IGNORECASE)
    tindakan_pdf = (tindakan_m.group(1).strip() if tindakan_m else "") or pengkajian_medis["tindakan"]
    if not tindakan_pdf and penunjang_txt:
        t_pen = re.search(r"Nama\s*Tindakan\s*[:\-]\s*([^\n]{2,120})", penunjang_txt, re.IGNORECASE)
        if t_pen:
            tindakan_pdf = t_pen.group(1).strip()

    # Cross-sheet anti-pending diagnosis check inside PDF
    sep_diag_code = diagnosa_sep_pdf.split()[0].upper() if diagnosa_sep_pdf else ""
    rincian_diag_code = diagnosa_rincian_pdf.split()[0].upper() if diagnosa_rincian_pdf else ""
    if sep_diag_code and diagnosa_pengkajian_pdf and sep_diag_code not in diagnosa_pengkajian_pdf.upper():
        anti_pending_notes.append(
            f"Perbedaan diagnosa antar lembar PDF: SEP/Rincian ({diagnosa_sep_pdf}) vs Pengkajian Medis ({diagnosa_pengkajian_pdf}) — sesuaikan koding atau lampirkan klarifikasi agar tidak pending."
        )
    if sheet_checks.get("resep") and re.search(r"Diagnosa\s*:\s*\n", resep_txt, re.IGNORECASE):
        anti_pending_notes.append("Kolom Diagnosa pada lembar Resep Rawat Jalan masih kosong.")
    if rincian_txt and total_biaya_pdf <= 0:
        komponen_kurang.append("Rincian Biaya: Total RS / Tagihan bernilai 0")

    if not readable:
        status_rm = "Tidak Terbaca"
        komponen_kurang = ["Dokumen PDF hasil scan tidak terbaca / teks kosong"]
    elif not komponen_kurang:
        status_rm = "Lengkap"
    else:
        status_rm = "Tidak Lengkap"

    icd_codes = list(dict.fromkeys(re.findall(r"\b([A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?)\b", full_text.upper())))
    proc_codes = list(dict.fromkeys(re.findall(r"\b([0-9]{2}\.[0-9]{1,2})\b", full_text)))
    resep_items = re.findall(r"R/\s*\n?([^\n]+)", resep_txt, re.IGNORECASE)

    extracted_metadata = {
        "page_count": len(pages_text),
        "no_sep": no_sep,
        "no_kartu": no_kartu,
        "no_rm": no_rm,
        "nama_pasien": nama_pasien,
        "tgl_sep_pdf": tanggal_text,
        "poli_pdf": poli_pdf,
        "dokter_pdf": dokter_pdf,
        "faskes_perujuk_pdf": faskes_perujuk_pdf,
        "diagnosa_sep_pdf": diagnosa_sep_pdf,
        "diagnosa_pengkajian_pdf": diagnosa_pengkajian_pdf,
        "diagnosa_tindakan_pdf": diagnosa_tindakan_pdf,
        "diagnosa_rincian_pdf": diagnosa_rincian_pdf,
        "tindakan_pdf": tindakan_pdf,
        "resep_items": [r.strip() for r in resep_items if r.strip()],
        "total_biaya_pdf": total_biaya_pdf,
        "no_tagihan_pdf": no_tagihan_m.group(1).strip() if no_tagihan_m else "",
        "rincian_items": rincian_items,
        "rincian_items_summary": rincian_items_summary,
        "pengkajian_medis": pengkajian_medis,
        "pengkajian_medis_list": pengkajian_medis_list,
        "konsultasi_info": {
            "ada": bool(sheet_checks.get("konsultasi")),
            "wajib": konsultasi_required,
            "nomor_konsul": konsul_no_m.group(1).strip() if konsul_no_m else "",
            "poli_asal": konsul_asal_m.group(1).strip() if konsul_asal_m else "",
            "poli_tujuan": konsul_tujuan_m.group(1).strip() if konsul_tujuan_m else "",
            "dokter_konsulen": konsul_dokter_m.group(1).strip() if konsul_dokter_m else "",
            "hasil_konsul": re.sub(r"\s+", " ", konsul_hasil_m.group(1)).strip() if konsul_hasil_m else "",
            "konsultasi_list": konsultasi_list,
        },
        "penunjang_info": {
            "ada": bool(sheet_checks.get("penunjang")),
            "wajib": penunjang_required,
            "jenis": jenis_pen_m.group(1).strip() if jenis_pen_m else "",
            "nomor_penunjang": no_lab_m.group(1).strip() if no_lab_m else "",
            "ket_klinis": ket_klinis_m.group(1).strip() if ket_klinis_m else "",
            "dpjp_penunjang": dpjp_pen_m.group(1).strip() if dpjp_pen_m else "",
            "hasil_list": penunjang_hasil_list,
            "ringkasan_hasil": penunjang_ringkasan,
            "rincian_tagihan_penunjang": rincian_penunjang_hits,
        },
        "anti_pending_notes": anti_pending_notes,
        "icd_codes": icd_codes,
        "proc_codes": proc_codes,
        "sheets_found": sheets_found,
    }

    return {
        "readable": readable,
        "ocr_used": ocr_used,
        "ocr_error": ocr_error,
        "text": full_text,
        "text_preview": full_text[:800],
        "no_sep": no_sep,
        "no_rm": no_rm,
        "nama_pasien": nama_pasien,
        "status_rm": status_rm,
        "anamnesis_ok": anamnesis_ok,
        "pemeriksaan_fisik_ok": pemeriksaan_fisik_ok,
        "diagnosis_ok": diagnosis_ok,
        "rencana_terapi_ok": rencana_terapi_ok,
        "komponen_kurang": komponen_kurang,
        "sheet_checks": sheet_checks,
        "extracted_metadata": extracted_metadata,
        "icd_codes": icd_codes,
        "proc_codes": proc_codes,
        "diagnosa_text": diagnosa_pengkajian_pdf or diagnosa_sep_pdf,
        "tindakan_text": tindakan_pdf,
        "tanggal_text": tanggal_text,
    }


def _read_excel_sheet_rows(wb, sheet_name: str) -> List[Dict[str, str]]:
    """Read a worksheet dynamically finding the header row containing 'No SEP'."""
    ws = wb[sheet_name]
    all_rows = list(ws.iter_rows(values_only=True))
    if not all_rows:
        return []

    header_idx = None
    for idx in range(min(10, len(all_rows))):
        row_vals = [str(c).strip() if c is not None else "" for c in all_rows[idx]]
        norm_vals = {_normalize_header(v) for v in row_vals if v}
        if "no_sep" in norm_vals or "nosep" in norm_vals:
            header_idx = idx
            break
    if header_idx is None:
        return []

    headers = [str(c).strip() if c is not None else f"col_{i}" for i, c in enumerate(all_rows[header_idx])]
    out: List[Dict[str, str]] = []
    for raw in all_rows[header_idx + 1 :]:
        vals = [("" if c is None else str(c).strip()) for c in raw]
        if not any(vals):
            continue
        out.append({headers[i]: vals[i] if i < len(vals) else "" for i in range(len(headers))})
    return out


def is_gabungan_excel(raw_bytes: bytes, filename: str = "") -> bool:
    """Detect whether an uploaded Excel workbook is an extracted GABUNGAN.xlsx report."""
    ext = filename.lower().split(".")[-1] if "." in filename else ""
    if ext not in {"xlsx", "xlsm"}:
        return False
    try:
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
        try:
            names = set(wb.sheetnames)
            if "Rekap Pelayanan" in names or "Verifikasi Berkas" in names:
                return True
            for sname in wb.sheetnames[:3]:
                ws = wb[sname]
                for row in ws.iter_rows(min_row=1, max_row=6, values_only=True):
                    norms = {_normalize_header(str(c)) for c in row if c is not None}
                    if ("no_sep" in norms or "nosep" in norms) and any(
                        k in norms
                        for k in (
                            "diagnosa_awal_sep",
                            "status_verifikasi",
                            "verifikasi_berkas_billing",
                            "rincian_billing",
                            "petunjuk_koding_icd_10_9",
                        )
                    ):
                        return True
        finally:
            wb.close()
    except Exception:
        return False
    return False


def _parse_gabungan_rincian_billing(text: str) -> Tuple[List[Dict[str, str]], str, float]:
    """Parse 'Rincian Billing' summary string from GABUNGAN.xlsx into rincian_items and total_rs."""
    if not text or "tidak terlampir" in text.lower():
        return [], "", 0.0

    total_rs = 0.0
    m_tot = re.search(r"Total\s*RS\s*:\s*Rp\.?\s*([\d.]+)", text, re.IGNORECASE)
    if m_tot:
        total_rs = _parse_float(m_tot.group(1))

    body = re.split(r"\|\s*Total\s*RS\s*:", text, maxsplit=1, flags=re.IGNORECASE)[0].strip()
    parts = re.split(r"\|\s*\[Depo Obat\]\s*", body, maxsplit=1, flags=re.IGNORECASE)
    tind_part = parts[0].strip()
    obat_part = parts[1].strip() if len(parts) > 1 else ""

    rincian_items: List[Dict[str, str]] = []
    for chunk in [x.strip() for x in tind_part.split("; ") if x.strip()]:
        m_item = re.match(r"^\[([^\]]*)\]\s*(.+?)\s*\(Rp\.?\s*([\d.]+)\)\s*$", chunk)
        if m_item:
            rincian_items.append({
                "unit": m_item.group(1).strip(),
                "nama_item": m_item.group(2).strip(),
                "total": m_item.group(3).strip(),
            })
        else:
            rincian_items.append({"unit": "", "nama_item": chunk, "total": ""})

    if obat_part:
        for chunk in [x.strip() for x in obat_part.split("; ") if x.strip()]:
            m_ob = re.match(r"^(.+?)\s*\(Rp\.?\s*([\d.]+)\)\s*$", chunk)
            if m_ob:
                rincian_items.append({
                    "unit": "Depo Obat",
                    "nama_item": m_ob.group(1).strip(),
                    "total": m_ob.group(2).strip(),
                })

    summary = "; ".join(
        it["nama_item"]
        for it in rincian_items
        if it.get("nama_item") and "depo obat" not in (it.get("unit") or "").lower()
    )
    return rincian_items, summary, total_rs


def _parse_gabungan_resep_items(text: str) -> List[str]:
    if not text:
        return []
    out: List[str] = []
    for line in text.splitlines():
        ls = line.strip()
        if ls.lower().startswith("resep:"):
            raw = ls.split(":", 1)[1].strip()
            for item in raw.split(";"):
                s = item.strip()
                if s:
                    out.append(s)
    return out


_SITB_NEGATIVES = {
    "",
    "-",
    "--",
    "0",
    "tidak",
    "tidak ada",
    "belum",
    "belum ada",
    "kosong",
    "none",
    "null",
    "n/a",
    "na",
    "nan",
    "tidak terlampir",
    "tidak ditemukan",
}


def _clean_sitb_value(raw_val: Any) -> str:
    txt = str(raw_val or "").strip()
    if not txt:
        return ""
    low = re.sub(r"\s+", " ", txt.lower()).strip()
    if low in _SITB_NEGATIVES:
        return ""
    if any(neg in low for neg in ("tidak ada", "belum ada", "tidak terlampir", "tanpa sitb")):
        return ""
    return txt


def _extract_gabungan_sitb(
    rows: List[Dict[str, str]],
    vsum: Dict[str, str],
    extra_texts: Optional[List[str]] = None,
) -> str:
    sitb_norms = {
        "sitb",
        "no_sitb",
        "nomor_sitb",
        "nomer_sitb",
        "no_reg_sitb",
        "no_register_sitb",
        "nomor_register_sitb",
        "register_sitb",
        "kode_sitb",
        "id_sitb",
        "id_tb_03",
        "no_tb_03",
    }
    for container in [*rows, vsum]:
        if not isinstance(container, dict):
            continue
        for k, v in container.items():
            nk = _normalize_header(str(k))
            if nk in sitb_norms or ("sitb" in nk and "status" not in nk):
                cleaned = _clean_sitb_value(v)
                if cleaned:
                    return cleaned
    for txt in extra_texts or []:
        if not txt:
            continue
        m = re.search(
            r"\b(?:(?:no\.?|nomor|nomer)\s*[;:]?\s*(?:reg(?:ister)?\.?\s*)?)?(?:sitb|stib)\s*[:;=]?\s*;?\s*([A-Z0-9][A-Z0-9./-]{5,})",
            str(txt),
            re.IGNORECASE,
        )
        if m:
            cleaned = _clean_sitb_value(m.group(1))
            if cleaned and re.search(r"\d", cleaned):
                return cleaned
    return ""


def _clean_penunjang_field(raw_val: Any) -> str:
    txt = str(raw_val or "").strip()
    if not txt:
        return ""
    if txt.lower() in {"-", "--", "none", "null", "nan", "n/a", "na"}:
        return ""
    return txt


def _extract_gabungan_tonometri(
    rows: List[Dict[str, str]],
    vsum: Dict[str, str],
) -> str:
    tono_norms = {"tonometri", "tonometry", "tono", "tio", "nilai_tonometri", "hasil_tonometri"}
    for container in [*rows, vsum]:
        if not isinstance(container, dict):
            continue
        for k, v in container.items():
            nk = _normalize_header(str(k))
            if nk in tono_norms or "tonometri" in nk or "tonometry" in nk:
                cleaned = _clean_penunjang_field(v)
                if cleaned:
                    return cleaned
    return ""


def _parse_age_text(raw_age: str) -> Tuple[Optional[int], Optional[int]]:
    """Parse Indonesian age text such as '14 hari', '2 bulan', '5 tahun' -> (umur_tahun, umur_hari)."""
    s = re.sub(r"\s+", " ", (raw_age or "").strip().lower())
    if not s:
        return None, None
    m_day = re.search(r"(\d+)\s*(?:hari|hr|days?)\b", s)
    if m_day:
        days = int(m_day.group(1))
        return (days // 365), days
    m_mo = re.search(r"(\d+)\s*(?:bulan|bln|months?)\b", s)
    if m_mo:
        months = int(m_mo.group(1))
        return (months // 12), (months * 30)
    m_yr = re.search(r"(\d+)\s*(?:tahun|thn|th|years?|y)\b", s)
    if m_yr:
        yrs = int(m_yr.group(1))
        return yrs, (yrs * 365)
    if s.isdigit():
        yrs = int(s)
        return yrs, (yrs * 365)
    return None, None


def _extract_gabungan_age(
    rows: List[Dict[str, str]],
    vsum: Dict[str, str],
    tgl_sep_iso: str,
) -> Tuple[str, Optional[int], Optional[int]]:
    """Extract (tgl_lahir_iso, umur_tahun, umur_hari) from GABUNGAN Excel columns when present."""
    tgl_lahir_iso = ""
    umur_tahun: Optional[int] = None
    umur_hari: Optional[int] = None

    for container in [*rows, vsum]:
        if not isinstance(container, dict):
            continue
        for k, v in container.items():
            val = str(v or "").strip()
            if not val:
                continue
            nk = _normalize_header(str(k))
            if nk in {"tgl_lahir", "tanggal_lahir", "birth_date"} and not tgl_lahir_iso:
                tgl_lahir_iso = _normalize_date(val)
            elif nk in {"umur_hari", "usia_hari"} and umur_hari is None:
                d_val = _parse_int(val, -1)
                if d_val >= 0:
                    umur_hari = d_val
                    if umur_tahun is None:
                        umur_tahun = d_val // 365
            elif nk in {"umur_tahun", "usia_tahun"} and umur_tahun is None:
                y_val = _parse_int(val, -1)
                if y_val >= 0:
                    umur_tahun = y_val
                    if umur_hari is None:
                        umur_hari = y_val * 365
            elif nk in {"umur", "usia"} and (umur_tahun is None or umur_hari is None):
                y_parsed, d_parsed = _parse_age_text(val)
                if umur_tahun is None and y_parsed is not None:
                    umur_tahun = y_parsed
                if umur_hari is None and d_parsed is not None:
                    umur_hari = d_parsed

    if tgl_lahir_iso and tgl_sep_iso:
        try:
            d_birth = datetime.strptime(tgl_lahir_iso[:10], "%Y-%m-%d")
            d_sep = datetime.strptime(tgl_sep_iso[:10], "%Y-%m-%d")
            diff_days = (d_sep - d_birth).days
            if diff_days >= 0:
                if umur_hari is None:
                    umur_hari = diff_days
                if umur_tahun is None:
                    umur_tahun = diff_days // 365
        except Exception:
            pass

    return tgl_lahir_iso, umur_tahun, umur_hari


def parse_gabungan_excel(
    raw_bytes: bytes,
    filename: str = "GABUNGAN.xlsx",
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Parse GABUNGAN.xlsx produced by ekstrak_gabungan_koding.py into MedicalRecordCheck records.
    Returns (records, errors).
    """
    import openpyxl

    try:
        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
    except Exception as exc:
        raise ValueError(f"Gagal membaca file Excel GABUNGAN: {exc}") from exc

    try:
        rekap_rows: List[Dict[str, str]] = []
        verif_rows: List[Dict[str, str]] = []

        if "Rekap Pelayanan" in wb.sheetnames:
            rekap_rows = _read_excel_sheet_rows(wb, "Rekap Pelayanan")
        if "Verifikasi Berkas" in wb.sheetnames:
            verif_rows = _read_excel_sheet_rows(wb, "Verifikasi Berkas")

        if not rekap_rows and not verif_rows:
            for sname in wb.sheetnames:
                rows = _read_excel_sheet_rows(wb, sname)
                if rows:
                    rekap_rows = rows
                    break
    finally:
        wb.close()

    if not rekap_rows and not verif_rows:
        return [], [{"row": 0, "raw": filename, "reason": "Sheet 'Rekap Pelayanan' / 'Verifikasi Berkas' tidak ditemukan atau kosong."}]

    verif_by_sep: Dict[str, Dict[str, str]] = {}
    for vr in verif_rows:
        sep_v = (vr.get("No SEP") or "").strip()
        if sep_v:
            verif_by_sep[sep_v] = vr

    grouped: Dict[str, List[Dict[str, str]]] = {}
    order_keys: List[str] = []
    errors: List[Dict[str, Any]] = []

    for idx, row in enumerate(rekap_rows, start=1):
        sep = (row.get("No SEP") or "").strip()
        no_rm = (row.get("No RM") or "").strip()
        nama = (row.get("Nama") or "").strip()
        key = sep or (f"{no_rm}_{nama}_{idx}" if (no_rm or nama) else "")
        if not key:
            errors.append({"row": idx, "raw": str(row)[:200], "reason": "Baris tidak memiliki No SEP maupun identitas pasien."})
            continue
        if key not in grouped:
            grouped[key] = []
            order_keys.append(key)
        grouped[key].append(row)

    # Include any SEP present only in Verifikasi Berkas
    for vr in verif_rows:
        sep_v = (vr.get("No SEP") or "").strip()
        if sep_v and sep_v not in grouped:
            grouped[sep_v] = [vr]
            order_keys.append(sep_v)

    records: List[Dict[str, Any]] = []
    for seq, key in enumerate(order_keys, start=1):
        rows = grouped[key]
        first = rows[0]
        no_sep = (first.get("No SEP") or "").strip() or f"GABUNGAN-{seq}"
        vsum = verif_by_sep.get(no_sep, {})

        nama_pasien = (first.get("Nama") or vsum.get("Nama") or "").strip()
        no_rm = (first.get("No RM") or vsum.get("No RM") or "").strip()
        tgl_sep_raw = (first.get("Tgl SEP") or vsum.get("Tgl SEP") or "").strip()
        tgl_sep_iso = _normalize_date(tgl_sep_raw)
        spesialis = (first.get("Sub/Spesialis") or vsum.get("Sub/Spesialis") or "").strip()
        diag_awal_sep = (first.get("Diagnosa Awal SEP") or vsum.get("Diagnosa Awal SEP") or "").strip()
        tindakan_str = (first.get("Tindakan") or vsum.get("Tindakan") or "").strip()
        if tindakan_str == "-":
            tindakan_str = ""
        tind_jkn_str = (first.get("Tindakan Medis JKN") or "").strip()
        lap_op_str = (first.get("Laporan Operasi") or "").strip()
        hasil_penunjang_str = (first.get("Hasil Penunjang") or "").strip()
        rincian_billing_str = (first.get("Rincian Billing") or "").strip()
        keterangan_str = (first.get("Keterangan") or "").strip()
        status_verif = (first.get("Status Verifikasi") or vsum.get("Status Verifikasi") or "").strip().upper()
        detail_verif = (
            first.get("Verifikasi Berkas & Billing")
            or vsum.get("Detail Verifikasi Berkas & Billing")
            or ""
        ).strip()
        petunjuk_koding = (
            first.get("Petunjuk Koding (ICD-10 & 9)")
            or vsum.get("Petunjuk Koding (ICD-10 & 9)")
            or ""
        ).strip()
        resep_dan_riwayat = (first.get("Resep & Riwayat Obat") or "").strip()
        echo_str = next(
            (_clean_penunjang_field(r.get("Echo")) for r in [*rows, vsum] if _clean_penunjang_field(r.get("Echo"))),
            "",
        )
        tonometri_str = _extract_gabungan_tonometri(rows, vsum)
        spiro_str = next(
            (_clean_penunjang_field(r.get("Spirometri")) for r in [*rows, vsum] if _clean_penunjang_field(r.get("Spirometri"))),
            "",
        )
        uji_fungsi_str = next(
            (str(r.get("Uji Fungsi") or "").strip() for r in [*rows, vsum] if str(r.get("Uji Fungsi") or "").strip()),
            "",
        )
        if not uji_fungsi_str and hasil_penunjang_str:
            m_uf = re.search(
                r"\[Uji Fungsi[^\]]*?(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
                hasil_penunjang_str,
                re.IGNORECASE,
            )
            if m_uf:
                uji_fungsi_str = m_uf.group(1).strip()
        sitb_str = _extract_gabungan_sitb(
            rows,
            vsum,
            [
                hasil_penunjang_str,
                detail_verif,
                keterangan_str,
                *(str(r.get("Keluhan & Anamnesis (S)") or "") for r in rows),
                *(str(r.get("Rencana & Instruksi (P/I)") or "") for r in rows),
            ],
        )
        tgl_lahir_iso, umur_tahun, umur_hari = _extract_gabungan_age(rows, vsum, tgl_sep_iso)

        rincian_items, rincian_summary, parsed_total_rs = _parse_gabungan_rincian_billing(rincian_billing_str)
        total_biaya_pdf = _parse_float(vsum.get("Total Billing RS")) or parsed_total_rs

        # Build deduplicated pengkajian_medis_list from Rekap Pelayanan rows
        pengkajian_medis_list: List[Dict[str, Any]] = []
        seen_sheets = set()
        konsul_pairs: List[Dict[str, str]] = []

        for r_idx, r in enumerate(rows):
            p_asal = (r.get("Poliklinik Asal") or "").strip()
            p_tujuan = (r.get("Poliklinik Tujuan") or "").strip()
            if p_asal and p_tujuan and p_asal != p_tujuan:
                pair = {"poli_asal": p_asal, "poli_tujuan": p_tujuan}
                if pair not in konsul_pairs:
                    konsul_pairs.append(pair)

            # Determine sheet's own Poliklinik (ekstrak_gabungan_koding repeats Asal/Tujuan across 2 harian rows)
            if p_tujuan and r_idx >= 1 and p_tujuan != p_asal:
                poli_row = p_tujuan
            else:
                poli_row = p_asal or spesialis or p_tujuan

            diag_row = (r.get("Diagnosa") or r.get("Diagnosa Dokter (A)") or "").strip()
            dpjp_row = (r.get("DPJP") or "").strip()
            subj_row = (r.get("Keluhan & Anamnesis (S)") or "").strip()
            ob_row = (r.get("Obyektif & Vital (O)") or "").strip()
            pi_row = (r.get("Rencana & Instruksi (P/I)") or "").strip()
            icd9_row = (r.get("ICD 9 Dokter") or "").strip()

            dedup_key = (poli_row.lower(), diag_row.lower(), dpjp_row.lower(), subj_row.lower()[:60])
            if dedup_key in seen_sheets:
                continue
            seen_sheets.add(dedup_key)

            p_part = ""
            i_part = ""
            if pi_row:
                m_pi = re.match(r"^P:\s*(.*?)(?:\s*\|\s*I:\s*(.*))?$", pi_row, re.DOTALL)
                if m_pi:
                    p_part = (m_pi.group(1) or "").strip()
                    i_part = (m_pi.group(2) or "").strip()
                else:
                    m_i = re.match(r"^I:\s*(.*)$", pi_row, re.DOTALL)
                    if m_i:
                        i_part = (m_i.group(1) or "").strip()
                    else:
                        p_part = pi_row

            pengkajian_medis_list.append({
                "halaman": len(pengkajian_medis_list) + 1,
                "poli": poli_row,
                "tanggal_waktu": tgl_sep_iso or tgl_sep_raw,
                "diagnosis_a": diag_row,
                "subyektif_s": subj_row,
                "obyektif_o": ob_row,
                "rencana_terapi_p": p_part,
                "instruksi_i": i_part,
                "tindakan": tindakan_str if len(pengkajian_medis_list) == 0 else "",
                "dokter_pengkajian": dpjp_row,
                "icd9_dokter": icd9_row,
            })

        pengkajian_primary = pengkajian_medis_list[0] if pengkajian_medis_list else {}
        dokter_pdf = next(
            (pm.get("dokter_pengkajian") for pm in pengkajian_medis_list if pm.get("dokter_pengkajian")),
            "",
        )
        poli_pdf = next(
            (pm.get("poli") for pm in pengkajian_medis_list if pm.get("poli")),
            spesialis,
        )
        diagnosa_pengkajian_pdf = "; ".join(
            dict.fromkeys(pm["diagnosis_a"] for pm in pengkajian_medis_list if pm.get("diagnosis_a"))
        )

        anamnesis_ok = any(bool(pm.get("subyektif_s")) for pm in pengkajian_medis_list)
        pemeriksaan_fisik_ok = any(bool(pm.get("obyektif_o")) for pm in pengkajian_medis_list)
        diagnosis_ok = bool(diagnosa_pengkajian_pdf or diag_awal_sep)
        rencana_terapi_ok = any(
            bool(pm.get("rencana_terapi_p") or pm.get("instruksi_i"))
            for pm in pengkajian_medis_list
        ) or bool(tindakan_str)

        has_billing = bool(rincian_billing_str and "tidak terlampir" not in rincian_billing_str.lower())
        has_penunjang = bool(hasil_penunjang_str)
        has_konsul = bool(konsul_pairs or len(pengkajian_medis_list) >= 2)
        has_tindakan_jkn = bool(tind_jkn_str and "tidak ada lembar" not in tind_jkn_str.lower())
        has_resep = bool("resep:" in resep_dan_riwayat.lower())

        sheet_checks = {
            "sep": bool(no_sep or diag_awal_sep or tgl_sep_iso),
            "pengkajian": bool(pengkajian_medis_list),
            "konsultasi": has_konsul,
            "penunjang": has_penunjang,
            "rincian_biaya": has_billing,
            "tindakan": has_tindakan_jkn,
            "resep": has_resep,
        }

        komponen_kurang: List[str] = []
        if not anamnesis_ok:
            komponen_kurang.append("Anamnesis / Keluhan Utama (S)")
        if not pemeriksaan_fisik_ok:
            komponen_kurang.append("Pemeriksaan Fisik / Obyektif (O)")
        if not diagnosis_ok:
            komponen_kurang.append("Diagnosis (A)")
        if not rencana_terapi_ok:
            komponen_kurang.append("Rencana Terapi (P) / Tindakan")
        if not has_billing:
            komponen_kurang.append("Rincian Biaya Pelayanan Pasien (Billing)")

        if keterangan_str and ("tidak terlampir" in keterangan_str.lower() or "tidak lengkap" in keterangan_str.lower()):
            for line in keterangan_str.splitlines():
                ls = line.strip()
                if ls and ("tidak terlampir" in ls.lower() or "tidak lengkap" in ls.lower()):
                    komponen_kurang.append(ls)

        anti_pending_notes: List[str] = []
        if detail_verif and status_verif != "SESUAI":
            for line in detail_verif.splitlines():
                ls = line.strip()
                if ls:
                    anti_pending_notes.append(ls)
                    if "tidak terlampir" in ls.lower() and ls not in komponen_kurang:
                        komponen_kurang.append(ls)
        if petunjuk_koding:
            anti_pending_notes.append(petunjuk_koding)

        komponen_kurang = list(dict.fromkeys(komponen_kurang))

        if not (nama_pasien or diagnosa_pengkajian_pdf or diag_awal_sep or rincian_billing_str):
            status_rm = "Tidak Terbaca"
        elif not komponen_kurang and status_verif != "TIDAK SESUAI":
            status_rm = "Lengkap"
        elif not komponen_kurang:
            # All SOAP + attachments present, but minor/billing cross-check warning
            status_rm = "Tidak Lengkap" if "tidak terlampir" in detail_verif.lower() else "Lengkap"
        else:
            status_rm = "Tidak Lengkap"

        # Collect ICD-10 and ICD-9 codes from dokter boxes + SEP + diagnoses
        icd_src = " ".join(
            [
                diag_awal_sep,
                diagnosa_pengkajian_pdf,
                *(r.get("ICD 10 Dokter") or "" for r in rows),
            ]
        ).upper()
        proc_src = " ".join(
            [
                tindakan_str,
                *(r.get("ICD 9 Dokter") or "" for r in rows),
            ]
        )
        icd_codes = list(dict.fromkeys(re.findall(r"\b([A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?)\b", icd_src)))
        proc_codes = list(dict.fromkeys(re.findall(r"\b([0-9]{2}\.[0-9]{1,2})\b", proc_src)))

        resep_items = _parse_gabungan_resep_items(resep_dan_riwayat)
        penunjang_lines = [ln.strip() for ln in hasil_penunjang_str.splitlines() if ln.strip()]

        extracted_metadata = {
            "source_type": "excel_gabungan",
            "source_filename": vsum.get("File PDF") or filename,
            "no_sep": no_sep,
            "no_kartu": "",
            "no_rm": no_rm,
            "nama_pasien": nama_pasien,
            "tgl_lahir": tgl_lahir_iso,
            "umur_tahun": umur_tahun,
            "umur_hari": umur_hari,
            "no_sitb": sitb_str,
            "tgl_sep_pdf": tgl_sep_iso,
            "poli_pdf": poli_pdf,
            "dokter_pdf": dokter_pdf,
            "faskes_perujuk_pdf": "",
            "diagnosa_sep_pdf": diag_awal_sep,
            "diagnosa_pengkajian_pdf": diagnosa_pengkajian_pdf,
            "diagnosa_tindakan_pdf": "",
            "diagnosa_rincian_pdf": "",
            "tindakan_pdf": tindakan_str,
            "resep_items": resep_items,
            "total_biaya_pdf": total_biaya_pdf,
            "rincian_items": rincian_items,
            "rincian_items_summary": rincian_summary,
            "pengkajian_medis": pengkajian_primary,
            "pengkajian_medis_list": pengkajian_medis_list,
            "konsultasi_info": {
                "ada": has_konsul,
                "wajib": False,
                "poli_asal": konsul_pairs[0]["poli_asal"] if konsul_pairs else "",
                "poli_tujuan": konsul_pairs[0]["poli_tujuan"] if konsul_pairs else "",
                "dokter_konsulen": pengkajian_medis_list[1]["dokter_pengkajian"] if len(pengkajian_medis_list) > 1 else "",
                "hasil_konsul": pengkajian_medis_list[1]["diagnosis_a"] if len(pengkajian_medis_list) > 1 else "",
                "konsultasi_list": konsul_pairs,
            },
            "penunjang_info": {
                "ada": has_penunjang,
                "wajib": False,
                "jenis": "; ".join(penunjang_lines)[:220],
                "ringkasan_hasil": hasil_penunjang_str,
                "hasil_list": [],
                "echo": echo_str,
                "tonometri": tonometri_str,
                "spirometri": spiro_str,
                "uji_fungsi": uji_fungsi_str,
                "sitb": sitb_str,
                "laporan_operasi": lap_op_str,
            },
            "anti_pending_notes": anti_pending_notes,
            "petunjuk_koding": petunjuk_koding,
            "status_verifikasi_ekstrak": status_verif,
            "icd_codes": icd_codes,
            "proc_codes": proc_codes,
            "sheets_found": [
                {"key": k, "label": k.upper(), "present": bool(v)}
                for k, v in sheet_checks.items()
            ],
        }

        preview_parts = [
            f"SEP: {no_sep} | Tgl: {tgl_sep_iso or tgl_sep_raw} | RM: {no_rm} | Nama: {nama_pasien}",
            f"Poli: {poli_pdf} | Dokter: {dokter_pdf}",
            f"Diagnosa SEP: {diag_awal_sep} | Diagnosa (A): {diagnosa_pengkajian_pdf}",
            f"Tindakan: {tindakan_str}" if tindakan_str else "",
            f"Penunjang: {hasil_penunjang_str}" if hasil_penunjang_str else "",
            f"Verifikasi ({status_verif}): {detail_verif}" if detail_verif else "",
        ]
        catatan_val = detail_verif or (
            "Diimpor dari rekap Excel GABUNGAN"
            if status_rm == "Lengkap"
            else "Komponen rekam medis/berkas belum lengkap di GABUNGAN.xlsx"
        )

        records.append({
            "no_sep": no_sep,
            "no_rm": no_rm,
            "nama_pasien": nama_pasien,
            "status": status_rm,
            "anamnesis_ok": anamnesis_ok,
            "pemeriksaan_fisik_ok": pemeriksaan_fisik_ok,
            "diagnosis_ok": diagnosis_ok,
            "rencana_terapi_ok": rencana_terapi_ok,
            "komponen_kurang": komponen_kurang,
            "sheet_checks": sheet_checks,
            "extracted_metadata": extracted_metadata,
            "confidence_score": 0.98 if status_rm != "Tidak Terbaca" else 0.2,
            "ocr_used": False,
            "extracted_text_preview": "\n".join(p for p in preview_parts if p)[:800],
            "catatan": catatan_val[:1000],
        })

    return records, errors


VCLAIM_MENINGGAL_FIELDS = {
    "no_sep": ["no_sep", "no. sep", "nosep", "nomor sep", "sep", "no sep"],
    "no_kartu": ["no_kartu", "no. kartu", "nokartu", "no kartu bpjs", "no peserta", "noka", "nomor kartu", "kartu bpjs", "no_bpjs"],
    "nik": ["nik", "no_ktp", "ktp", "nomor induk kependudukan"],
    "no_rm": ["no_rm", "no. rm", "norm", "no mr", "mr", "rekam medis", "no rekam medis"],
    "nama_pasien": ["nama_pasien", "nama peserta", "namapeserta", "nama pasien", "nama", "peserta"],
    "tgl_meninggal": ["tgl_meninggal", "tgl. meninggal", "tanggal meninggal", "tglmeninggal", "tgl wafat", "tanggal wafat", "tgl_kematian", "tanggal kematian"],
    "tgl_pulang": ["tgl_pulang", "tgl. pulang", "tanggal pulang", "tglpulang", "tgl keluar", "tgl krs", "tgl_sep", "tanggal sep", "tglsep"],
    "status_pulang": ["status_pulang", "cara_pulang", "kondisi_pulang", "status_keluar", "discharge_status", "status meninggal", "ket_pulang", "keterangan pulang", "status"],
    "status_kepesertaan": ["status_kepesertaan", "status_peserta", "ket_peserta", "status aktif", "keaktifan", "status kartu"],
    "penyebab_atau_ket": ["penyebab", "penyebab kematian", "sebab meninggal", "keterangan", "ket", "catatan", "diagnosa"],
}


def _promote_table_header_if_needed(df: pd.DataFrame) -> pd.DataFrame:
    """Promote the real header row if an Excel export starts with title/banner rows."""
    cols_str = [str(c) for c in df.columns]
    unnamed_ratio = sum(1 for c in cols_str if c.startswith("Unnamed:")) / max(1, len(cols_str))
    if unnamed_ratio < 0.4 or df.empty:
        return df

    header_tokens = {
        "no_sep", "nosep", "sep", "no_kartu", "nokartu", "noka", "no_peserta",
        "nik", "nama", "nama_peserta", "nama_pasien", "tgl_meninggal",
        "tanggal_meninggal", "status_pulang", "cara_pulang",
    }
    max_scan = min(8, len(df))
    for i in range(max_scan):
        row_vals = ["" if pd.isna(v) else str(v).strip() for v in df.iloc[i].tolist()]
        norms = {_normalize_header(v) for v in row_vals if v}
        if len(norms & header_tokens) >= 2:
            new_cols = [v if v else f"col_{idx + 1}" for idx, v in enumerate(row_vals)]
            sub = df.iloc[i + 1 :].copy()
            sub.columns = new_cols
            return sub.dropna(how="all").reset_index(drop=True)
    return df


def is_vclaim_meninggal_excel(raw_bytes: bytes, filename: str = "") -> bool:
    """Detect whether an Excel/CSV file is a V-Claim patient death dataset."""
    low_name = (filename or "").lower()
    if any(tok in low_name for tok in ("meninggal", "kematian", "wafat")):
        return True
    try:
        df = read_excel_dataframe(raw_bytes, filename)
        df = _promote_table_header_if_needed(df)
        norms = {_normalize_header(c) for c in df.columns}
        death_cols = {"tgl_meninggal", "tanggal_meninggal", "tglmeninggal", "tgl_wafat", "tanggal_wafat", "tgl_kematian", "status_meninggal"}
        if norms & death_cols:
            # Treat as dedicated death list if it lacks general visit columns or lacks No. SEP
            has_sep = bool(norms & {"no_sep", "nosep", "sep", "nomor_sep"})
            has_visit_meta = bool(norms & {"poli", "poli_tujuan", "poliklinik", "diagnosa_awal", "diagnosa"})
            if not has_sep or not has_visit_meta:
                return True
    except Exception:
        return False
    return False


def _detect_meninggal_mapping(columns: List[str]) -> Dict[str, str]:
    mapping: Dict[str, str] = {}
    norm_cols = {col: _normalize_header(col) for col in columns}
    for canonical, aliases in VCLAIM_MENINGGAL_FIELDS.items():
        norm_aliases = [_normalize_header(a) for a in aliases]
        matched = None
        for col, ncol in norm_cols.items():
            if ncol in norm_aliases:
                matched = col
                break
        if not matched:
            for col, ncol in norm_cols.items():
                if any(a in ncol or ncol in a for a in norm_aliases if len(a) >= 4):
                    if col not in mapping.values():
                        matched = col
                        break
        if matched:
            mapping[canonical] = matched
    return mapping


def parse_vclaim_meninggal_excel(
    raw_bytes: bytes,
    filename: str,
    password: str = "",
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, str]]:
    """Parse V-Claim death export (.xls/.xlsx/.csv), supporting No. SEP and/or No. Kartu matching."""
    df = read_excel_dataframe(raw_bytes, filename, password=password)
    df = _promote_table_header_if_needed(df)
    columns = list(df.columns)
    mapping = _detect_meninggal_mapping(columns)

    parsed: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []

    for idx, row in df.iterrows():
        row_num = int(idx) + 2
        row_dict = {str(k): ("" if pd.isna(v) else str(v).strip()) for k, v in row.items()}

        def get_field(canonical: str, default: str = "") -> str:
            col = mapping.get(canonical)
            if not col:
                return default
            val = row_dict.get(col, default).strip()
            return "" if val.lower() in {"nan", "none", "null"} else val

        no_sep = get_field("no_sep")
        no_kartu = re.sub(r"\s+", "", get_field("no_kartu"))
        nik = re.sub(r"\s+", "", get_field("nik"))
        no_rm = get_field("no_rm")
        nama_pasien = get_field("nama_pasien")

        if not any([no_sep, no_kartu, nik, no_rm, nama_pasien]):
            errors.append({
                "row": row_num,
                "raw": str(row_dict)[:200],
                "reason": "Baris tidak memiliki No. SEP, No. Kartu, NIK, No. RM, maupun Nama Pasien.",
            })
            continue

        tgl_meninggal = _normalize_date(get_field("tgl_meninggal"))
        tgl_pulang = _normalize_date(get_field("tgl_pulang")) or tgl_meninggal
        status_pulang = get_field("status_pulang") or "Meninggal"
        status_kepesertaan = get_field("status_kepesertaan")
        penyebab_atau_ket = get_field("penyebab_atau_ket")

        parsed.append({
            "no_sep": no_sep,
            "no_kartu": no_kartu,
            "nik": nik,
            "no_rm": no_rm,
            "nama_pasien": nama_pasien,
            "tgl_meninggal": tgl_meninggal,
            "tgl_pulang": tgl_pulang,
            "status_pulang": status_pulang,
            "status_kepesertaan": status_kepesertaan,
            "penyebab_atau_ket": penyebab_atau_ket[:255],
            "raw_data": row_dict,
        })

    return parsed, errors, mapping


def _cell_to_str(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, bool):
        return str(val)
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        if pd.isna(val):
            return ""
        return str(int(val)) if val.is_integer() else str(val)
    if isinstance(val, datetime):
        return val.strftime("%Y-%m-%d %H:%M:%S")
    s = str(val).strip()
    return "" if s.lower() in {"nan", "none", "null"} else s


def _iter_spreadsheet_raw_rows(
    raw_bytes: bytes,
    filename: str = "",
    password: str = "",
    max_sheets: int = 1,
    max_rows: Optional[int] = None,
) -> List[List[Any]]:
    """
    Read raw 2D cell rows from OOXML (.xlsx/.xls-ZIP), legacy .xls, or CSV
    without dropping banner/header rows.
    """
    ext = filename.lower().split(".")[-1] if "." in filename else ""
    if ext == "csv" or (
        b"\x00" not in raw_bytes[:512]
        and raw_bytes[:4] != b"PK\x03\x04"
        and raw_bytes[:8] != b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
        and (b"," in raw_bytes[:512] or b";" in raw_bytes[:512])
    ):
        try:
            text = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw_bytes.decode("latin-1", errors="replace")
        sample = "\n".join(text.splitlines()[:15])
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
            reader = csv.reader(io.StringIO(text), dialect)
        except Exception:
            reader = csv.reader(io.StringIO(text))
        out_csv: List[List[Any]] = []
        for idx, r in enumerate(reader):
            out_csv.append(list(r))
            if max_rows is not None and idx + 1 >= max_rows:
                break
        return out_csv

    raw_bytes = _decrypt_excel_if_needed(raw_bytes, password=password)
    if raw_bytes[:4] == b"PK\x03\x04":
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
        try:
            rows_out: List[List[Any]] = []
            for sname in wb.sheetnames[:max_sheets]:
                ws = wb[sname]
                ws.reset_dimensions()
                for idx, row in enumerate(ws.iter_rows(values_only=True)):
                    rows_out.append(list(row))
                    if max_rows is not None and len(rows_out) >= max_rows:
                        break
            return rows_out
        finally:
            wb.close()

    # Legacy BIFF .xls via xlrd / pandas
    try:
        df = pd.read_excel(io.BytesIO(raw_bytes), engine="xlrd", header=None, dtype=str, nrows=max_rows)
    except Exception:
        df = pd.read_excel(io.BytesIO(raw_bytes), header=None, dtype=str, nrows=max_rows)
    return df.where(pd.notna(df), None).values.tolist()


def is_laporan_tindakan_excel(
    raw_bytes: bytes,
    filename: str = "",
    password: str = "",
) -> bool:
    """Detect RSUD 'LAPORAN TINDAKAN PER PASIEN' exports (.xls OOXML/legacy, .xlsx, .csv)."""
    try:
        rows = _iter_spreadsheet_raw_rows(
            raw_bytes, filename=filename, password=password, max_sheets=1, max_rows=30
        )
    except Exception:
        return False

    has_laporan_title = False
    for row in rows[:30]:
        row_strs = [_cell_to_str(c) for c in row]
        joined = " ".join(s for s in row_strs if s).lower()
        if "laporan tindakan" in joined:
            has_laporan_title = True
        norms = {_normalize_header(s) for s in row_strs if s}
        has_sep = bool({"no_sep", "nosep", "nomor_sep"} & norms)
        has_tindakan = "tindakan" in norms
        is_gabungan_cols = bool(
            {"diagnosa_awal_sep", "verifikasi_berkas_billing", "status_verifikasi"} & norms
        )
        if has_sep and has_tindakan and not is_gabungan_cols:
            return True
    return has_laporan_title


def parse_laporan_tindakan_excel(
    raw_bytes: bytes,
    filename: str = "laporan_tindakan.xls",
    password: str = "",
    icd9_refs: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    """
    Parse SIMRS 'LAPORAN TINDAKAN PER PASIEN' into per-SEP records for Underklaim ICD-9 audit.
    Excludes drug costs ('BIAYA OBAT') and doctor consultations ('Konsul/Konsultasi Dokter').
    Returns (records, errors, stats).
    """
    from app.services.coding_helper import classify_excluded_tindakan, suggest_icd9_for_text

    rows = _iter_spreadsheet_raw_rows(raw_bytes, filename=filename, password=password, max_sheets=1)
    if not rows:
        return [], [{"row": 0, "raw": filename, "reason": "File Laporan Tindakan kosong."}], {
            "total_input_rows": 0,
            "excluded_obat_count": 0,
            "excluded_konsul_count": 0,
            "kept_tindakan_count": 0,
            "unique_seps_in_file": 0,
            "seps_with_tindakan": 0,
        }

    header_idx: Optional[int] = None
    col_map: Dict[str, int] = {}
    HEADER_ALIASES = {
        "no": ["no", "no_"],
        "no_rm": ["norm", "no_rm", "mrn", "rekam_medis"],
        "nama_pasien": ["nama_pasien", "nama", "pasien"],
        "no_transaksi": ["no_transaksi", "notransaksi"],
        "no_pendaftaran": ["no_pendaftaran", "nopendaftaran"],
        "asal_order": ["asal_order"],
        "no_sep": ["no_sep", "nosep", "nomor_sep"],
        "tgl_transaksi": ["tgl_transaksi", "tanggal_transaksi"],
        "tindakan": ["tindakan", "nama_tindakan", "layanan"],
        "tarif": ["tarif", "biaya", "nominal"],
        "cara_bayar": ["carabayar", "cara_bayar"],
        "unit_ruang": ["unit_ruang", "unit", "ruang", "poli", "poliklinik"],
        "dokter": ["dokter", "dpjp", "nama_dokter"],
        "tgl_masuk": ["tgl_masuk", "tanggal_masuk"],
        "tgl_keluar": ["tgl_keluar", "tanggal_keluar", "tgl_pulang"],
    }

    for r_idx, row in enumerate(rows[:35]):
        norm_to_idx: Dict[str, int] = {}
        for c_idx, cell in enumerate(row):
            s = _cell_to_str(cell)
            if s:
                norm_to_idx[_normalize_header(s)] = c_idx
        if ({"no_sep", "nosep", "nomor_sep"} & set(norm_to_idx)) and ("tindakan" in norm_to_idx):
            header_idx = r_idx
            for canonical, aliases in HEADER_ALIASES.items():
                for al in aliases:
                    if al in norm_to_idx:
                        col_map[canonical] = norm_to_idx[al]
                        break
            break

    if header_idx is None:
        return [], [{
            "row": 0,
            "raw": filename,
            "reason": "Header kolom 'No. SEP' dan 'Tindakan' tidak ditemukan pada Laporan Tindakan.",
        }], {
            "total_input_rows": 0,
            "excluded_obat_count": 0,
            "excluded_konsul_count": 0,
            "kept_tindakan_count": 0,
            "unique_seps_in_file": 0,
            "seps_with_tindakan": 0,
        }

    def _get(row: List[Any], key: str) -> str:
        c_idx = col_map.get(key)
        if c_idx is None or c_idx >= len(row):
            return ""
        return _cell_to_str(row[c_idx])

    grouped: Dict[str, Dict[str, Any]] = {}
    sep_order: List[str] = []
    all_seps_seen = set()
    sep_excl_counts: Dict[str, Dict[str, int]] = {}
    icd9_cache: Dict[str, Tuple[List[str], str]] = {}
    errors: List[Dict[str, Any]] = []
    total_input_rows = 0
    excluded_obat_count = 0
    excluded_konsul_count = 0
    kept_tindakan_count = 0

    for offset, row in enumerate(rows[header_idx + 1 :], start=header_idx + 2):
        no_sep = _get(row, "no_sep")
        tindakan_name = _get(row, "tindakan")
        nama_pasien = _get(row, "nama_pasien")
        no_rm = _get(row, "no_rm")
        if not any([no_sep, tindakan_name, nama_pasien, no_rm]):
            continue

        total_input_rows += 1
        if not no_sep:
            errors.append({
                "row": offset,
                "raw": f"{no_rm} | {nama_pasien} | {tindakan_name}"[:200],
                "reason": "Baris tindakan tidak memiliki No. SEP.",
            })
            continue

        all_seps_seen.add(no_sep)
        counts = sep_excl_counts.setdefault(no_sep, {"obat": 0, "konsul": 0})
        if not tindakan_name or tindakan_name in {"-", "--"}:
            continue

        excl_kind = classify_excluded_tindakan(tindakan_name)
        if excl_kind == "biaya_obat":
            excluded_obat_count += 1
            counts["obat"] += 1
            continue
        if excl_kind == "konsul_dokter":
            excluded_konsul_count += 1
            counts["konsul"] += 1
            continue

        tarif_val = _parse_float(_get(row, "tarif"))
        unit_ruang = _get(row, "unit_ruang")
        dokter = _get(row, "dokter")
        tgl_masuk = _normalize_date(_get(row, "tgl_masuk"))
        tgl_keluar = _normalize_date(_get(row, "tgl_keluar"))
        tgl_transaksi = _normalize_date(_get(row, "tgl_transaksi"))
        no_transaksi = _get(row, "no_transaksi")
        no_pendaftaran = _get(row, "no_pendaftaran")
        asal_order = _get(row, "asal_order")

        # Suggest expected ICD-9 from procedure text (cached per unique tindakan name)
        if tindakan_name in icd9_cache:
            expected_codes, expected_desc = icd9_cache[tindakan_name]
        else:
            clean_proc = re.sub(
                r"\s*\((?![0-9]{2}\.[0-9]{1,3}(?:\.[0-9A-Z]{1,2})?\))[^()]*\)",
                " ",
                tindakan_name,
            ).strip() or tindakan_name
            s9 = suggest_icd9_for_text(clean_proc, extra_refs=icd9_refs)
            if not s9 and clean_proc != tindakan_name:
                s9 = suggest_icd9_for_text(tindakan_name, extra_refs=icd9_refs)
            expected_codes = list(
                dict.fromkeys(
                    s["kode"].strip().upper()
                    for s in s9
                    if s.get("kode") and s["kode"].strip().upper() != "89.07"
                )
            )
            expected_desc = s9[0]["deskripsi"] if (s9 and expected_codes) else ""
            icd9_cache[tindakan_name] = (expected_codes, expected_desc)

        if no_sep not in grouped:
            grouped[no_sep] = {
                "no_sep": no_sep,
                "no_rm": no_rm,
                "nama_pasien": nama_pasien,
                "no_pendaftaran": no_pendaftaran,
                "asal_order": asal_order,
                "unit_ruang": unit_ruang,
                "dokter": dokter,
                "tgl_masuk": tgl_masuk or tgl_transaksi,
                "tgl_keluar": tgl_keluar or tgl_masuk or tgl_transaksi,
                "tindakan_items": [],
                "total_tarif": 0.0,
                "_unit_set": [],
                "_dokter_set": [],
            }
            sep_order.append(no_sep)

        rec = grouped[no_sep]
        if unit_ruang and unit_ruang not in rec["_unit_set"]:
            rec["_unit_set"].append(unit_ruang)
        if dokter and dokter not in rec["_dokter_set"]:
            rec["_dokter_set"].append(dokter)
        if not rec["tgl_masuk"] and (tgl_masuk or tgl_transaksi):
            rec["tgl_masuk"] = tgl_masuk or tgl_transaksi
        if not rec["tgl_keluar"] and (tgl_keluar or tgl_masuk or tgl_transaksi):
            rec["tgl_keluar"] = tgl_keluar or tgl_masuk or tgl_transaksi

        rec["tindakan_items"].append({
            "no_transaksi": no_transaksi,
            "tgl_transaksi": tgl_transaksi,
            "tindakan": tindakan_name,
            "tarif": tarif_val,
            "unit_ruang": unit_ruang,
            "dokter": dokter,
            "expected_icd9": expected_codes,
            "deskripsi_icd9": expected_desc,
        })
        rec["total_tarif"] += tarif_val
        kept_tindakan_count += 1

    records: List[Dict[str, Any]] = []
    for sep in sep_order:
        rec = grouped[sep]
        units = rec.pop("_unit_set")
        dokters = rec.pop("_dokter_set")
        rec["unit_ruang"] = ", ".join(units)[:150]
        rec["dokter"] = ", ".join(dokters)[:150]
        counts = sep_excl_counts.get(sep, {"obat": 0, "konsul": 0})
        rec["excluded_obat_count"] = counts["obat"]
        rec["excluded_konsul_count"] = counts["konsul"]
        records.append(rec)

    stats = {
        "total_input_rows": total_input_rows,
        "excluded_obat_count": excluded_obat_count,
        "excluded_konsul_count": excluded_konsul_count,
        "kept_tindakan_count": kept_tindakan_count,
        "unique_seps_in_file": len(all_seps_seen),
        "seps_with_tindakan": len(records),
    }
    return records, errors, stats


def is_sitb_excel(raw_bytes: bytes, filename: str = "", password: str = "") -> bool:
    """Detect whether an uploaded Excel/CSV file is a standalone TB SITB register export."""
    ext = filename.lower().split(".")[-1] if "." in filename else ""
    if ext not in {"xls", "xlsx", "xlsm", "csv"}:
        return False
    rows = _iter_spreadsheet_raw_rows(raw_bytes, filename=filename, password=password, max_sheets=1)
    if not rows:
        return False

    sitb_cols = {
        "no_sitb",
        "nomor_sitb",
        "no_reg_sitb",
        "no_register_sitb",
        "nomor_register_sitb",
        "register_sitb",
        "kode_sitb",
        "sitb",
        "id_sitb",
        "id_tb_03",
        "no_tb_03",
        "no_register_tb_03",
    }
    id_cols = {"no_sep", "nosep", "no_rm", "norm", "nama", "nama_pasien", "nik", "no_kartu", "noka"}
    for row in rows[:25]:
        norms = {_normalize_header(str(c)) for c in row if c is not None and str(c).strip()}
        if {"diagnosa_awal_sep", "verifikasi_berkas_billing", "status_verifikasi"} & norms:
            return False
        has_sitb_col = bool(sitb_cols & norms) or any("sitb" in c for c in norms)
        has_id_col = bool(id_cols & norms)
        if has_sitb_col and has_id_col:
            return True
    return "sitb" in filename.lower()


def parse_sitb_excel(
    raw_bytes: bytes,
    filename: str = "sitb.xlsx",
    password: str = "",
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Parse an uploaded SITB Excel/CSV file into SitbRecord-compatible dicts.
    Supports matching by no_sep, no_rm, no_kartu, nik, or nama_pasien.
    Returns (records, errors).
    """
    rows = _iter_spreadsheet_raw_rows(raw_bytes, filename=filename, password=password, max_sheets=1)
    if not rows:
        return [], [{"row": 0, "raw": filename, "reason": "File SITB Excel kosong atau tidak terbaca."}]

    HEADER_ALIASES = {
        "no_sitb": [
            "no_sitb",
            "nomor_sitb",
            "no_reg_sitb",
            "no_register_sitb",
            "nomor_register_sitb",
            "register_sitb",
            "kode_sitb",
            "sitb",
            "id_sitb",
            "id_tb_03",
            "no_tb_03",
            "no_register_tb_03",
        ],
        "no_sep": ["no_sep", "nosep", "nomor_sep", "sep"],
        "no_rm": ["no_rm", "norm", "mrn", "rekam_medis", "no_rekam_medis"],
        "no_kartu": ["no_kartu", "nokartu", "no_bpjs", "noka", "kartu_bpjs"],
        "nik": ["nik", "no_ktp", "no_identitas"],
        "nama_pasien": ["nama_pasien", "nama", "nama_lengkap", "pasien", "nama_terduga"],
        "tgl_lahir": ["tgl_lahir", "tanggal_lahir", "birth_date"],
        "diagnosis_tb": ["diagnosis_tb", "diagnosa_tb", "diagnosa", "diagnosis", "klasifikasi", "tipe_diagnosis"],
        "status_pengobatan": ["status_pengobatan", "hasil_akhir", "status", "keterangan"],
    }

    header_idx: Optional[int] = None
    col_map: Dict[str, int] = {}
    headers_raw: List[str] = []

    for r_idx, row in enumerate(rows[:35]):
        norm_to_idx: Dict[str, int] = {}
        for c_idx, cell in enumerate(row):
            nh = _normalize_header(str(cell) if cell is not None else "")
            if nh and nh not in norm_to_idx:
                norm_to_idx[nh] = c_idx
        found_map: Dict[str, int] = {}
        for canonical, aliases in HEADER_ALIASES.items():
            for a in aliases:
                if a in norm_to_idx:
                    found_map[canonical] = norm_to_idx[a]
                    break
        if "no_sitb" not in found_map:
            for nh, c_idx in norm_to_idx.items():
                if "sitb" in nh and "status" not in nh and "tgl" not in nh:
                    found_map["no_sitb"] = c_idx
                    break
        if "no_sitb" in found_map and any(k in found_map for k in ("no_sep", "no_rm", "nama_pasien", "nik", "no_kartu")):
            header_idx = r_idx
            col_map = found_map
            headers_raw = [str(c).strip() if c is not None else f"col_{i}" for i, c in enumerate(row)]
            break

    if header_idx is None:
        return [], [
            {
                "row": 0,
                "raw": filename,
                "reason": "Kolom No. SITB dan identitas pasien (No SEP / No RM / Nama / NIK) tidak ditemukan di file Excel.",
            }
        ]

    records: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []

    def _cell(row: List[Any], key: str) -> str:
        c_idx = col_map.get(key)
        if c_idx is None or c_idx >= len(row) or row[c_idx] is None:
            return ""
        return str(row[c_idx]).strip()

    for excel_row_num, row in enumerate(rows[header_idx + 1 :], start=header_idx + 2):
        vals = [str(c).strip() if c is not None else "" for c in row]
        if not any(vals):
            continue
        no_sitb = _clean_sitb_value(_cell(row, "no_sitb"))
        no_sep = _cell(row, "no_sep")
        no_rm = _cell(row, "no_rm")
        no_kartu = _cell(row, "no_kartu")
        nik = _cell(row, "nik")
        nama = _cell(row, "nama_pasien")
        if not no_sitb:
            if no_sep or no_rm or nama:
                errors.append(
                    {
                        "row": excel_row_num,
                        "raw": f"{no_sep or no_rm or nama}",
                        "reason": "Baris tidak memiliki No. SITB yang valid (kosong / tidak ada).",
                    }
                )
            continue
        raw_dict = {
            headers_raw[i]: (vals[i] if i < len(vals) else "")
            for i in range(min(len(headers_raw), 25))
            if headers_raw[i]
        }
        records.append(
            {
                "no_sitb": no_sitb,
                "no_sep": no_sep,
                "no_rm": no_rm,
                "no_kartu": no_kartu,
                "nik": nik,
                "nama_pasien": nama,
                "tgl_lahir": _normalize_date(_cell(row, "tgl_lahir")),
                "diagnosis_tb": _cell(row, "diagnosis_tb")[:255],
                "status_pengobatan": _cell(row, "status_pengobatan")[:100],
                "raw_data": raw_dict,
            }
        )

    return records, errors





from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
import re
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

import httpx
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.config import settings
from app.models import AiCodingCache, EklaimClaim, LaporanTindakan, MedicalRecordCheck, SitbRecord, ValidationRule
from app.services.coding_helper import (
    _is_cerumen_irrigation_proc,
    _is_non_rehab_specialty_procedure,
    _to_iso_date,
    apply_clinical_im_decision_rules,
    apply_dorsopathy_site_code,
    apply_icd10_im_unspecified_rule,
    apply_obgyn_chapter15_rule,
    apply_tb_sitb_rule,
    apply_tonometri_gt20_icd9_rule,
    build_icd10_ref_index,
    build_koding_entry,
    classify_excluded_tindakan,
    extract_echo_ef_value,
    extract_sitb_from_meta,
    extract_supporting_clinical_text,
    extract_tonometri_info,
    filter_mr_by_date_range,
    has_spirometri_evidence,
    is_hf_chf_adhf_diagnosa,
    is_nonorganic_or_drug_insomnia,
    is_numbering_noise_text,
    is_ppok_diagnosa,
    is_pregnancy_context,
    is_rehab_context_text,
    is_vital_signs_tindakan_text,
    normalize_clinical_diagnosis_text,
    reconcile_icd9_with_db,
    reconcile_icd10_with_db,
    resolve_age_specific_icd10_override,
    split_neuro_ec_pair,
    resolve_mr_dates,
    resolve_patient_age_context,
    split_dental_fdi_notation,
    split_merged_diagnosa,
    suggest_icd10_for_text,
    validate_doctor_icd9_rows,
)
from app.services.icd_dictionary import get_cached_icd_refs, suggest_from_icd_refs


_SPLIT_CACHE_PREFIX = "__AI_SPLIT__:"

_AI_STATUS_LOCK = threading.Lock()
_LAST_AI_EVENT: Dict[int, Dict[str, Any]] = {}


def classify_ai_error(err: Any, failed_terms: int = 0) -> Dict[str, Any]:
    """Classify an upstream AI error into a clear Indonesian user notification."""
    raw_msg = str(err or "").strip()
    low = raw_msg.lower()
    status_code: Optional[int] = None
    if isinstance(err, httpx.HTTPStatusError) and err.response is not None:
        status_code = err.response.status_code
        try:
            body_txt = (err.response.text or "").strip()
            if body_txt:
                raw_msg = f"HTTP {status_code}: {body_txt[:240]}"
                low = raw_msg.lower()
        except Exception:
            pass
    else:
        m_sc = re.search(r"\bhttp\s*(4\d{2}|5\d{2})\b|\b(401|402|403|429|500|502|503|504)\b", low)
        if m_sc:
            status_code = int(m_sc.group(1) or m_sc.group(2))

    # 1. Quota / credit / balance exhausted (check BEFORE generic 429/403 so insufficient_quota is labeled accurately)
    if (
        status_code == 402
        or any(
            kw in low
            for kw in (
                "insufficient_quota",
                "insufficient balance",
                "insufficient_balance",
                "insufficient credits",
                "quota exceeded",
                "exceeded your current quota",
                "out of credits",
                "credit balance",
                "billing",
                "payment required",
                "kuota",
                "saldo",
                "token habis",
            )
        )
    ):
        return {
            "code": "quota_exceeded",
            "severity": "error",
            "title": "Kuota / Saldo Token AI Habis",
            "message": (
                "Kuota atau saldo token API AI habis sehingga Auto-Koding AI tidak dapat berjalan. "
                "Isi ulang kuota atau ganti API Key di Pengaturan AI, lalu jalankan ulang Auto-Koding AI."
            ),
            "detail": raw_msg[:240],
            "failed_terms": int(failed_terms or 0),
        }

    # 2. Missing / invalid API Key or token
    if (
        status_code in {401, 403}
        or any(
            kw in low
            for kw in (
                "ai_api_key belum dikonfigurasi",
                "invalid api key",
                "invalid_api_key",
                "incorrect api key",
                "unauthorized",
                "authentication",
                "forbidden",
                "api key expired",
                "token expired",
                "token tidak valid",
            )
        )
    ):
        is_missing = "belum dikonfigurasi" in low
        return {
            "code": "unconfigured" if is_missing else "auth_invalid",
            "severity": "error",
            "title": "API Key AI Belum Diisi" if is_missing else "API Key / Token AI Tidak Valid",
            "message": (
                "AI_API_KEY belum dikonfigurasi. Masukkan API Key pada Pengaturan AI agar upload otomatis memakai AI."
                if is_missing
                else "API Key / token AI ditolak atau sudah kedaluwarsa. Periksa atau perbarui API Key di Pengaturan AI."
            ),
            "detail": raw_msg[:240],
            "failed_terms": int(failed_terms or 0),
        }

    # 3. Rate limit (429)
    if status_code == 429 or any(kw in low for kw in ("rate limit", "rate_limit", "too many requests")):
        return {
            "code": "rate_limited",
            "severity": "warning",
            "title": "Batas Permintaan API AI Penuh (Rate Limit)",
            "message": (
                "Server AI membatasi permintaan sementara (429). Tunggu sebentar lalu klik Ulangi AI "
                "untuk melengkapi data yang belum terkoding."
            ),
            "detail": raw_msg[:240],
            "failed_terms": int(failed_terms or 0),
        }

    # 4. Server down / timeout / network unreachable
    if (
        isinstance(err, (httpx.TimeoutException, httpx.NetworkError))
        or (status_code is not None and status_code >= 500)
        or any(
            kw in low
            for kw in (
                "timeout",
                "timed out",
                "connection",
                "connecterror",
                "network",
                "bad gateway",
                "service unavailable",
                "gateway timeout",
                "server error",
                "tidak merespons",
                "name or service not known",
                "getaddrinfo",
            )
        )
    ):
        return {
            "code": "service_down",
            "severity": "error",
            "title": "Layanan AI Sedang Down / Tidak Terjangkau",
            "message": (
                "Server AI sedang gangguan, timeout, atau koneksi internet terputus. "
                "Sistem tetap memecah diagnosa dan menjalankan Uji Kaidah lokal; ulangi AI setelah layanan pulih."
            ),
            "detail": raw_msg[:240],
            "failed_terms": int(failed_terms or 0),
        }

    # 5. Partial failure when some terms succeeded
    if failed_terms > 0:
        return {
            "code": "partial_failure",
            "severity": "warning",
            "title": "Sebagian Diagnosa Gagal Dikoding AI",
            "message": (
                f"{failed_terms} diagnosa/tindakan belum berhasil dikoding AI. "
                "Klik Ulangi AI untuk melengkapi sisanya."
            ),
            "detail": raw_msg[:240],
            "failed_terms": int(failed_terms),
        }

    return {
        "code": "ai_error",
        "severity": "error",
        "title": "Gangguan Proses Auto-Koding AI",
        "message": (
            "Terjadi kendala saat menghubungi layanan AI. "
            "Periksa koneksi / Pengaturan AI lalu coba jalankan ulang Auto-Koding AI."
        ),
        "detail": raw_msg[:240],
        "failed_terms": int(failed_terms or 0),
    }


def record_ai_runtime_event(
    facility_id: int,
    status: str,
    alert: Optional[Dict[str, Any]] = None,
    tokens_used: int = 0,
    source: str = "ai_batch",
) -> None:
    """Record latest AI health event per facility in memory so UI can notify immediately."""
    now_iso = datetime.now(timezone.utc).isoformat()
    with _AI_STATUS_LOCK:
        _LAST_AI_EVENT[facility_id] = {
            "status": status,
            "source": source,
            "tokens_used": int(tokens_used or 0),
            "alert": {**alert, "updated_at": now_iso} if alert else None,
            "updated_at": now_iso,
        }


def clear_ai_runtime_event(facility_id: int) -> None:
    with _AI_STATUS_LOCK:
        _LAST_AI_EVENT.pop(facility_id, None)


def get_ai_runtime_event(facility_id: int) -> Optional[Dict[str, Any]]:
    with _AI_STATUS_LOCK:
        ev = _LAST_AI_EVENT.get(facility_id)
        return dict(ev) if ev else None

# Valid single WHO ICD-10 combination codes that legitimately combine 2 diagnoses into 1 code.
_WHO_COMBINATION_CODES = {
    "I11.0", "I11.9", "I12.0", "I12.9", "I13.0", "I13.1", "I13.2", "I13.9",
    "J44.0", "J44.1",
}


def _split_diagnosis_segments(teks: str) -> Tuple[str, List[str]]:
    """Split merged diagnoses first (e.g. 'GDDDS' -> ('GDD ; DS', ['GDD', 'DS']))."""
    raw = (teks or "").strip()
    if not raw or raw == "-":
        return raw, []
    pre_split = split_merged_diagnosa(raw) or raw
    segments = [
        s.strip()
        for s in re.split(r"\s*;\s*|\n+", pre_split)
        if s.strip() and s.strip() != "-"
    ]
    return pre_split, segments


def _resolve_single_segment_icd10(
    seg: str,
    icd10_refs: Optional[List[Dict[str, Any]]] = None,
    is_rehab_or_pediatric: bool = False,
    clinical_context: str = "",
) -> Optional[Tuple[str, str]]:
    """Resolve one split diagnosis segment via clinical abbreviation rules + WHO Vol.3 lead term."""
    seg_clean = (seg or "").strip()
    if not seg_clean or seg_clean == "-":
        return None
    seg_norm = normalize_clinical_diagnosis_text(
        seg_clean,
        include_dental_expand=True,
        is_rehab_or_pediatric=is_rehab_or_pediatric,
    ) or seg_clean

    # 1. Local Indonesian/hospital clinical dictionary rules (on original & context-expanded text)
    hits = suggest_icd10_for_text(
        seg_clean,
        extra_refs=None,
        use_ref_fallback=False,
        clinical_context=clinical_context,
    )
    if not hits and seg_norm.lower() != seg_clean.lower():
        hits = suggest_icd10_for_text(
            seg_norm,
            extra_refs=None,
            use_ref_fallback=False,
            clinical_context=clinical_context,
        )
    if hits:
        return hits[0]["kode"], hits[0].get("deskripsi") or ""

    # 2. Bundled WHO ICD-10 2010 Vol.3 Lead Term -> Vol.1 verification
    try:
        from app.services.icd10 import get_icd10_service

        who_res = get_icd10_service().suggest_code(seg_norm)
        alts = who_res.get("alternatif") or []
        top_skor = float(alts[0].get("skor") or 0.0) if alts else 0.0
        kode_who = (who_res.get("kode_otomatis") or "").strip()
        if kode_who and who_res.get("status") == "VALID" and top_skor >= 0.75:
            return kode_who, (who_res.get("judul_kode") or "").strip()
    except Exception:
        pass

    # 3. Facility imported ICD-10 reference fallback
    if icd10_refs:
        ref_hits = suggest_from_icd_refs(seg_norm, icd10_refs, limit=1)
        if ref_hits:
            return ref_hits[0]["kode"], ref_hits[0].get("deskripsi") or ""
    return None

_DAGGER_KEYWORDS = (
    "neuropati",
    "neuropaty",
    "neuropathy",
    "retinopati",
    "nefropati",
    "katarak diabet",
    "dm katarak",
    "angiopati",
    "tb meningitis",
    "meningitis tb",
    "meningitis tuberkul",
    "spondilitis tb",
    "spondylitis tb",
    "anemia pada ckd",
    "anemia penyakit kronis",
    "anemia renal",
)


def _normalize_icd_code(raw_code: Any) -> str:
    k = re.sub(r"\s+", " ", str(raw_code or "").strip().upper())
    if not k:
        return ""
    if "*" in k or "†" in k:
        k = re.sub(r"([A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?)\+", r"\1†", k)
    else:
        # Format Chapter XV paired codes cleanly as "O99.0 + D64.9"
        k = re.sub(
            r"\b([A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?)\s*\+\s*([A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?)\b",
            r"\1 + \2",
            k,
        )
    return k


def _needs_dagger_asterisk_upgrade(teks: str, kode: str, sistem: str) -> bool:
    if (sistem or "").upper() != "ICD10":
        return False
    low = (teks or "").strip().lower()
    if not low or not any(kw in low for kw in _DAGGER_KEYWORDS):
        return False
    return "†" not in (kode or "") and "*" not in (kode or "")


def _is_us_icd10_cm_code(kode: str, sistem: str) -> bool:
    if (sistem or "").upper() != "ICD10":
        return False
    return bool(re.search(r"\b(?:O09|K64|G89)(?:\.[0-9A-Z]+)?\b|\bI96\b", (kode or "").upper()))


def _resolve_susp_or_sopt_override(teks: str, current_code: str) -> Optional[Tuple[str, str]]:
    """Enforce facility coding rules: SOPT/sequelae TB -> B90.9, susp/obs TB -> Z03.0, other leading susp/obs -> Z03.8."""
    low = re.sub(r"\s+", " ", (teks or "").strip().lower())
    if not low or low == "-":
        return None
    cur = re.sub(r"[†*]", "", (current_code or "").strip().upper())

    if re.search(r"\b(?:sopt|sindrom obstruksi pasca tb|sequell?(?:a|ae|e)?\s+(?:of\s+)?tb|bekas tb|pasca tb|post tb)\b", low):
        if not cur.startswith("B90"):
            return ("B90.9", "Sequelae of respiratory and unspecified tuberculosis")
        return None

    if re.match(r"^\s*(?:susp(?:ek|ect)?\.?|obs(?:ervasi)?\.?)\b", low):
        if re.search(r"\b(?:tb|tbc|tuberkulosis|tuberculosis|mtb)\b", low):
            if cur != "Z03.0":
                return ("Z03.0", "Observation for suspected tuberculosis")
            return None
        if cur != "Z03.8":
            return ("Z03.8", "Observation for other suspected diseases and conditions")
        return None

    return None


def _is_cross_chapter_collision_code(teks: str, kode: str) -> bool:
    """Detect known single-word / cross-chapter IM or Vol.3 collision mistakes that must be re-coded."""
    tl = (teks or "").strip().lower()
    cu = re.sub(r"[†*+]", "", (kode or "").strip().upper())
    if not tl or not cu:
        return False
    if cu == "K07.64" and not re.search(r"\b(?:tmj|temporomandibular|tm\s+joint)\b", tl):
        return True
    if cu == "K07.60" and not re.search(r"\b(?:tmj|temporomandibular|costen)\b", tl):
        return True
    if cu == "Q87.05" and not re.search(r"\brobin\b", tl):
        return True
    if cu == "N50.7" and not re.search(r"\b(?:ejaculat|ejakulasi|sexual|seksual)\b", tl):
        return True
    if cu == "E66.21" and not re.search(r"\b(?:obes|hypox|hipoks|sleep\s+apnea)\b", tl):
        return True
    if cu == "S02.64" and not re.search(r"\b(?:mandib|ramus|rahang|jaw)\b", tl):
        return True
    if cu == "B33.0" and not re.search(r"\b(?:epidemic|bornholm)\b", tl):
        return True
    if cu == "K59.4" and not re.search(r"\b(?:anal|anus|ani|rektal|rectal)\b", tl):
        return True
    if cu == "Q68.85" and not re.search(r"\b(?:congenital|kongenital|bawaan)\b", tl):
        return True
    if cu == "S33.1" and re.search(r"\bspondylolist?esis\b", tl) and not re.search(r"\b(?:trauma|traumatik|traumatic|akut|acute)\b", tl):
        return True
    if cu == "K00.46" and not re.search(r"\bturner\b", tl):
        return True
    if cu in {"F07.8", "Q21.8"} and re.search(r"\bhemipares[ie]|hemipleg", tl):
        return True
    if cu.startswith("H90") and re.search(r"\bar\s+(?:mild|moderate|severe)\b", tl):
        return True
    if cu == "F84.3" and "disintegrat" not in tl:
        return True
    if cu == "F80.2" and re.search(r"e(?:ks|x)presif|expressive", tl) and not re.search(r"reseptif|receptive|\bgbre\b", tl):
        return True
    if cu == "K02.9" and re.fullmatch(r"(?:gigi|tooth|teeth|elemen(?:t)?)\s*[0-9]{2}(?:\s*[,;&/-]\s*[0-9]{2})*", tl):
        return True
    is_hnp_susp = bool(
        re.match(r"^\s*(?:susp|obs)", tl)
        or re.search(r"\b(?:susp(?:ek|ect)?\.?|obs(?:ervasi)?\.?)\s+(?:[^\s;,()]+\s+){0,2}(?:hnp|hernia)\b", tl)
    )
    if cu.startswith("M54.5") and re.search(r"\b(?:hnp|hernia\s+nucleus\s+pulposus|herniated\s+disc)\b", tl) and not is_hnp_susp:
        return True
    if cu == "M51.2" and re.search(r"\b(?:hnp|hernia\s+nucleus\s+pulposus|herniated\s+disc)\b", tl) and re.search(r"\b(?:radikulopati|radiculopathy|sciatica|is[ck]h?ialgia)\b", tl) and not is_hnp_susp:
        return True
    if re.search(r"\binsomnia\b", tl) and not re.match(r"^\s*(?:susp|obs)", tl):
        is_f51 = is_nonorganic_or_drug_insomnia(tl)
        if cu == "F51.0" and not is_f51:
            return True
        if cu == "G47.0" and is_f51:
            return True
    if cu == "F98.2" and re.search(r"\b(?:gangguan\s+feeding|feeding\s+problem|ggn?\s+oromotor|gangguan\s+oromotor)\b", tl):
        return True
    if cu == "G56.0" and re.search(r"\b(?:hnp|hernia\s+nucleus\s+pulposus|herniated\s+disc)\b", tl) and not re.search(r"\b(?:cts|carpal)\b", tl):
        return True
    if cu == "L28.0" and re.search(r"\b(?:dermatitis\s+alergi|allergic\s+(?:contact\s+)?dermatitis)\b", tl):
        return True
    if cu == "M72.1" and not re.search(r"\bknuckle\b", tl):
        return True
    if cu == "D47.1" and re.search(r"\b(?:ccs|coronary|koroner)\b", tl):
        return True
    if cu == "A06.4" and re.search(r"\bhepatitis\b", tl):
        return True
    if cu == "I31.3" and re.search(r"\bpleura\b", tl) and not re.search(r"\bpericard", tl):
        return True
    if cu == "I45.9" and re.search(r"\b(?:ms|mitral)\b", tl):
        return True
    if cu == "I49.0" and re.search(r"\b(?:af|afrvr|atrial)\b", tl) and not re.search(r"\bventricular\s+fibril", tl):
        return True
    if cu == "I49.2" and re.search(r"\b(?:pvc|vpc|ves|ventricular)\b", tl):
        return True
    if cu == "E27.8" and re.search(r"\b(?:renal|ginjal)\b", tl):
        return True
    if cu == "R50.9" and re.search(r"\b(?:tifoid|typhoid|typhus)\b", tl):
        return True
    if cu == "I87.8" and re.search(r"\bhepatop", tl):
        return True
    if cu == "I69.4" and re.search(r"\b(?:post\s+stroke|sequel[ae]+.*stroke|stroke\s+fase\s+kronik|post\s+snh)\b", tl) and not re.search(r"\b(?:ich|ivh|sah|hemorag|haemorrhag|perdarahan)\b", tl):
        return True
    return False


def _needs_row_upgrade(
    teks: str,
    kode: str,
    sistem: str,
    is_pregnancy: bool,
    age_ctx: Optional[Dict[str, Any]] = None,
    is_rehab: bool = False,
) -> bool:
    if _needs_dagger_asterisk_upgrade(teks, kode, sistem):
        return True
    if _is_us_icd10_cm_code(kode, sistem):
        return True
    if (sistem or "").upper() == "ICD10" and _resolve_susp_or_sopt_override(teks, kode):
        return True
    if (sistem or "").upper() == "ICD10":
        tl = (teks or "").strip().lower()
        cu = re.sub(r"[†*+]", "", (kode or "").strip().upper())
        if re.match(r"^\s*(?:riwayat|rwy\.?|rw\.?)\s+.+$", tl) and cu.startswith(("Z85", "Z86", "Z87")) and not re.search(
            r"\b(?:abortus|iufd|sc|sectio|caesar|kehamilan|partus|melahirkan|hamil|mola|ket)\b", tl
        ):
            return True
        if re.match(r"^\s*(?:kontrol\s+)?post[\s-]*(?:op(?:erasi)?|tindakan)\s+.+$", tl) and cu.startswith(("Z98", "Z48", "Z09")):
            return True
        if apply_dorsopathy_site_code(cu, teks):
            return True
        if apply_clinical_im_decision_rules(cu, teks):
            return True
        if _is_cross_chapter_collision_code(teks, cu):
            return True
        if any(kw in tl for kw in ("oa genu", "osteoarthritis genu", "osteoartritis genu", "gonarthrosis", "oa lutut")) and not re.search(r"\bM17\.0\b", cu):
            return True
        if is_rehab and re.fullmatch(r"id", tl) and (not re.match(r"^F7[0-9]", cu) or cu in {"F79", "F79.9"}):
            return True
        # Force upgrade when diagnosis still contains unsplit glued abbreviations (e.g. 'GDDDS', 'GDDUnderweight', 'ASDISPA')
        # or multiple semicolon-separated diagnoses that were only given a single non-combination code.
        _, segs_sp = _split_diagnosis_segments(teks)
        raw_semi_cnt = len([s for s in re.split(r"\s*;\s*|\n+", (teks or "").strip()) if s.strip() and s.strip() != "-"])
        if len(segs_sp) > raw_semi_cnt:
            return True
        has_dual = any(m in (kode or "") for m in ("†", "*", "+"))
        code_cnt = len(re.findall(r"[A-TV-Z][0-9]{2}", (kode or "").upper()))
        if "," in (kode or "") and (not has_dual or code_cnt >= 3):
            return True
        if len(segs_sp) >= 2 and not has_dual and code_cnt <= 1 and cu not in (_WHO_COMBINATION_CODES | {"I11", "J45.0"}):
            return True
        if kode and kode.strip():
            try:
                from app.services.icd10 import get_icd10_service

                s10 = get_icd10_service()
                for tok10 in re.findall(r"[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?", kode.upper()):
                    if s10.validate_code(tok10).get("status") == "KODE_TIDAK_DITEMUKAN":
                        return True
            except Exception:
                pass
    if (sistem or "").upper() == "ICD10" and age_ctx:
        if resolve_age_specific_icd10_override(kode, teks, age_ctx):
            return True
        if (age_ctx.get("is_child_under15") or age_ctx.get("is_neonate")) and not is_pregnancy:
            if re.match(r"^O[0-9]{2}", re.sub(r"[†*]", "", (kode or "").strip().upper())):
                return True
    if is_pregnancy and (sistem or "").upper() == "ICD10":
        if apply_obgyn_chapter15_rule(kode, teks, True):
            return True
    if is_pregnancy and (sistem or "").upper() == "ICD9":
        if "usg" in (teks or "").lower() and (kode or "").strip() == "88.79":
            return True
    if (sistem or "").upper() == "ICD9" and _is_cerumen_irrigation_proc(teks):
        if (kode or "").strip() not in {"96.52", "98.11"}:
            return True
    if (sistem or "").upper() == "ICD9" and kode and kode.strip():
        try:
            from app.services.icd9 import get_icd9_service

            s9 = get_icd9_service()
            for tok9 in re.findall(r"\b\d{2}(?:\.\d{1,2})?\b", kode):
                if not s9.validate_code(tok9).get("valid", True):
                    return True
        except Exception:
            pass
    return False


def _norm_id_digits(val: Any) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", str(val or "").strip().upper())


def _norm_person_name(val: Any) -> str:
    txt = str(val or "").strip().upper()
    txt = re.sub(r",\s*(?:TN|NY|AN|BY|NN|SDR|SDRA)\.?\s*$", "", txt)
    txt = re.sub(r"[^A-Z0-9]+", " ", txt).strip()
    return txt


def _build_facility_sitb_lookup(db: Session, facility_id: int) -> Dict[str, Dict[str, str]]:
    """Index SitbRecord rows for fast matching by SEP, No RM, No Kartu, or Nama Pasien."""
    records = (
        db.query(SitbRecord)
        .filter(SitbRecord.facility_id == facility_id)
        .order_by(SitbRecord.id.asc())
        .all()
    )
    by_sep: Dict[str, str] = {}
    by_rm: Dict[str, str] = {}
    by_rm_noz: Dict[str, str] = {}
    by_kartu: Dict[str, str] = {}
    by_name: Dict[str, str] = {}
    for rec in records:
        sitb_no = (rec.no_sitb or "").strip()
        if not sitb_no:
            continue
        sep_k = (rec.no_sep or "").strip().upper()
        if sep_k:
            by_sep[sep_k] = sitb_no
        rm_k = _norm_id_digits(rec.no_rm)
        if rm_k:
            by_rm[rm_k] = sitb_no
            rm_noz = rm_k.lstrip("0")
            if rm_noz:
                by_rm_noz[rm_noz] = sitb_no
        ka_k = _norm_id_digits(rec.no_kartu)
        if ka_k:
            by_kartu[ka_k] = sitb_no
        nm_k = _norm_person_name(rec.nama_pasien)
        if nm_k:
            by_name[nm_k] = sitb_no
    return {
        "by_sep": by_sep,
        "by_rm": by_rm,
        "by_rm_noz": by_rm_noz,
        "by_kartu": by_kartu,
        "by_name": by_name,
    }


def _resolve_patient_sitb(
    mr_check: MedicalRecordCheck,
    sitb_lookup: Optional[Dict[str, Dict[str, str]]] = None,
) -> str:
    """Resolve SITB number from GABUNGAN Excel metadata, SOAP notes, or uploaded SitbRecord table."""
    meta = getattr(mr_check, "extracted_metadata", None) or {}
    if isinstance(meta, dict):
        meta_no_matched = {k: v for k, v in meta.items() if k != "matched_no_sitb"}
        direct_sitb = extract_sitb_from_meta(meta_no_matched)
        if direct_sitb:
            return direct_sitb

    if sitb_lookup:
        sep_k = str(getattr(mr_check, "no_sep", "") or meta.get("no_sep") or "").strip().upper()
        if sep_k and sep_k in sitb_lookup.get("by_sep", {}):
            return sitb_lookup["by_sep"][sep_k]
        rm_k = _norm_id_digits(getattr(mr_check, "no_rm", "") or meta.get("no_rm") or "")
        if rm_k:
            if rm_k in sitb_lookup.get("by_rm", {}):
                return sitb_lookup["by_rm"][rm_k]
            rm_noz = rm_k.lstrip("0")
            if rm_noz and rm_noz in sitb_lookup.get("by_rm_noz", {}):
                return sitb_lookup["by_rm_noz"][rm_noz]
        ka_k = _norm_id_digits(meta.get("no_kartu") or "")
        if ka_k and ka_k in sitb_lookup.get("by_kartu", {}):
            return sitb_lookup["by_kartu"][ka_k]
        nm_k = _norm_person_name(getattr(mr_check, "nama_pasien", "") or meta.get("nama_pasien") or "")
        if nm_k and nm_k in sitb_lookup.get("by_name", {}):
            return sitb_lookup["by_name"][nm_k]
        return ""

    return str(meta.get("matched_no_sitb") or "").strip()


def _strip_icd9_doctor_note(teks: str) -> str:
    """Strip trailing doctor/lab/radiology parentheticals (even with nested parens like Sp.JP(K)) so identical procedures share one AI cache key."""
    cleaned = re.sub(
        r"\s*\(\s*(?:dr\.?|dokter|sp\.|subsp\.|laboratorium|radiologi).*\)\s*$",
        "",
        (teks or "").strip(),
        flags=re.IGNORECASE,
    ).strip()
    return cleaned or (teks or "").strip()


def _normalize_term_key(sistem: str, teks: str, context_tag: str = "") -> str:
    raw = _strip_icd9_doctor_note(teks) if (sistem or "").upper() == "ICD9" else (teks or "")
    clean = re.sub(r"\s+", " ", raw.strip().lower())
    prefix = f"{sistem.upper()}:{context_tag.upper()}::" if context_tag else f"{sistem.upper()}:"
    return f"{prefix}{clean}"[:490]


def _is_merged_or_unsplit_text(teks: str, sistem: str = "ICD10") -> bool:
    """Detect whether a clinical text likely contains multiple merged diagnoses/procedures."""
    s = (teks or "").strip()
    if not s or s == "-":
        return False
    # Strip doctor/unit parenthetical annotations like "( dr. NANI ZAITUN, Sp.PD )"
    stripped = re.sub(r"\([^()]*\)", " ", s)
    stripped = re.sub(r"\s+", " ", stripped).strip()
    if not stripped:
        return False
    if ";" in stripped or " + " in stripped or "\n" in stripped:
        return True
    if sistem.upper() == "ICD9":
        return False
    pre_sp = split_merged_diagnosa(stripped)
    if pre_sp and pre_sp != stripped and ";" in pre_sp:
        return True
    if re.search(r"(?<=[a-z]{2})(?=[A-Z][a-z])", stripped):
        return True
    # Single explicit ICD-10 code like "M51.1-[Lumbar...]" or "A91 (Dengue...)" is not an uncoded merge,
    # whereas 2+ explicit ICD-10 codes in one string (e.g. "I50.0 (Gagal Jantung), I10") MUST still be split.
    explicit_icd_codes = re.findall(r"\b[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?\b", stripped.upper())
    if len(explicit_icd_codes) >= 2:
        return True
    if len(explicit_icd_codes) == 1:
        return False
    if "," in stripped and len([p for p in stripped.split(",") if p.strip()]) >= 2:
        return True
    # Multiple standalone clinical abbreviations like "DMT2 HT" or "CHF PPOK"
    abbr_tokens = re.findall(r"\b[A-Z]{2,6}[0-9]?\b", stripped)
    return len(abbr_tokens) >= 2


def _encode_cache_payload(items_list: List[Dict[str, str]], raw_text: str) -> Tuple[str, str]:
    joined_codes = ", ".join(dict.fromkeys(it["kode"] for it in items_list if it.get("kode")))[:64]
    has_lead_meta = any(it.get("lead_term") or it.get("istilah_klinis") for it in items_list)
    needs_structured = len(items_list) > 1 or has_lead_meta or (
        len(items_list) == 1
        and items_list[0].get("nama")
        and items_list[0]["nama"].strip().lower() != raw_text.strip().lower()
    )
    if needs_structured:
        return joined_codes, _SPLIT_CACHE_PREFIX + json.dumps(items_list, ensure_ascii=False)
    desc = items_list[0].get("deskripsi", "") if items_list else ""
    return joined_codes, desc


def _decode_cache_payload(kode_col: str, desc_col: str, fallback_text: str) -> List[Dict[str, str]]:
    if (desc_col or "").startswith(_SPLIT_CACHE_PREFIX):
        try:
            raw_items = json.loads(desc_col[len(_SPLIT_CACHE_PREFIX) :])
            if isinstance(raw_items, list):
                out = []
                for it in raw_items:
                    if isinstance(it, dict) and str(it.get("kode") or "").strip():
                        entry_it: Dict[str, str] = {
                            "nama": str(it.get("nama") or fallback_text).strip(),
                            "kode": str(it.get("kode") or "").strip().upper(),
                            "deskripsi": str(it.get("deskripsi") or "").strip(),
                        }
                        if it.get("lead_term"):
                            entry_it["lead_term"] = str(it.get("lead_term")).strip()
                        if it.get("istilah_klinis"):
                            entry_it["istilah_klinis"] = str(it.get("istilah_klinis")).strip()
                        out.append(entry_it)
                if out:
                    return out
        except Exception:
            pass
    if (kode_col or "").strip():
        return [{
            "nama": fallback_text,
            "kode": kode_col.strip().upper(),
            "deskripsi": (desc_col or "").strip(),
        }]
    return []


def _post_split_merged_icd10_items(
    items: List[Dict[str, str]],
    is_rehab_or_pediatric: bool = False,
    icd10_refs: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, str]]:
    """Safety net: if AI still returns an unsplit merged diagnosis like 'GDDDS', split into 'GDD' & 'DS' and look up lead terms."""
    out: List[Dict[str, str]] = []
    for it in items:
        nama = (it.get("nama") or "").strip()
        kode = (it.get("kode") or "").strip()
        desc = (it.get("deskripsi") or "").strip()
        cu = re.sub(r"[†*+]", "", kode.upper())
        has_dual = any(m in kode for m in ("†", "*", "+"))
        code_cnt = len(re.findall(r"[A-TV-Z][0-9]{2}", kode.upper()))
        _, segs = _split_diagnosis_segments(nama)
        if (
            len(segs) >= 2
            and not has_dual
            and (code_cnt <= 1 or "," in kode)
            and cu not in (_WHO_COMBINATION_CODES | {"I11", "J45.0"})
        ):
            resolved_pairs: List[Tuple[str, Optional[Tuple[str, str]]]] = [
                (
                    seg,
                    _resolve_single_segment_icd10(
                        seg,
                        icd10_refs=icd10_refs,
                        is_rehab_or_pediatric=is_rehab_or_pediatric,
                    ),
                )
                for seg in segs
            ]
            resolved_codes = {pair[1][0].upper() for pair in resolved_pairs if pair[1] and pair[1][0]}
            # Expand if at least one segment resolved cleanly (avoid blind duplication when nothing resolved)
            if resolved_codes:
                orig_first_code = (re.findall(r"[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?", kode.upper()) or [kode])[0]
                orig_claimed = cu in resolved_codes
                for seg, hit_pair in resolved_pairs:
                    if hit_pair and hit_pair[0]:
                        out.append({
                            "nama": seg,
                            "kode": _normalize_icd_code(hit_pair[0]),
                            "deskripsi": hit_pair[1] or "",
                        })
                    elif not orig_claimed and orig_first_code:
                        orig_claimed = True
                        out.append({"nama": seg, "kode": orig_first_code, "deskripsi": desc})
                    else:
                        out.append({"nama": seg, "kode": orig_first_code, "deskripsi": desc})
                continue
        if len(segs) == 1 and not has_dual and "," in kode and code_cnt >= 2:
            m_lead_code = re.match(r"^\s*([A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?)\b", nama.upper())
            if m_lead_code:
                it = {**it, "kode": m_lead_code.group(1)}
            else:
                single_hit = _resolve_single_segment_icd10(
                    segs[0],
                    icd10_refs=icd10_refs,
                    is_rehab_or_pediatric=is_rehab_or_pediatric,
                )
                if single_hit and single_hit[0]:
                    it = {**it, "kode": _normalize_icd_code(single_hit[0]), "deskripsi": single_hit[1] or desc}
                else:
                    first_tok = re.findall(r"[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?", kode.upper())[0]
                    it = {**it, "kode": first_tok}
        out.append(it)
    return out


def _is_valid_code_for_system(kode: str, sistem: str) -> bool:
    """Reject cross-system codes (e.g. ICD-9 '54.11' leaked into ICD-10, or ICD-10 'K35.8' into ICD-9)."""
    k = (kode or "").strip().upper()
    if not k:
        return False
    sys_u = (sistem or "").strip().upper()
    if sys_u == "ICD10":
        # Must contain at least one ICD-10 letter-prefixed code (A00-Z99) and not be pure numeric ICD-9
        if re.fullmatch(r"[0-9]{2}(?:\.[0-9]{1,3})?(?:\s*,\s*[0-9]{2}(?:\.[0-9]{1,3})?)*", k):
            return False
        return bool(re.search(r"[A-TV-Z][0-9]{2}", k))
    if sys_u == "ICD9":
        # Must contain at least one numeric ICD-9-CM code (00-99.xx) and not start with an ICD-10 letter code
        if re.match(r"^[A-TV-Z][0-9]{2}", k):
            return False
        return bool(re.search(r"[0-9]{2}", k))
    return True


def _resolve_icd10_from_leadterm(
    nama: str,
    lead_term: str,
    modifiers: List[str],
    istilah_klinis: str,
    icd10_refs: Optional[List[Dict[str, Any]]] = None,
    is_rehab_or_pediatric: bool = False,
    is_pregnancy: bool = False,
    clinical_context: str = "",
    ai_kode: str = "",
) -> Optional[Tuple[str, str]]:
    """Resolve an AI-extracted split segment + Lead Term strictly from the official ICD-10 2010 + IM dictionary."""
    from app.services.icd_dictionary import (
        _GENERIC_SINGLE_REF_TOKENS,
        _QUALIFIER_MISMATCH_TOKENS,
        _tokenize as _ref_tokenize,
    )

    nama_clean = (nama or "").strip()
    lead_clean = (lead_term or "").strip()
    mods_clean = [str(m).strip() for m in (modifiers or []) if str(m).strip()]
    clin_clean = (istilah_klinis or "").strip()
    combined_lt = " ".join([lead_clean, *mods_clean]).strip()
    ai_kode_clean = _normalize_icd_code(ai_kode)

    try:
        from app.services.icd10 import get_icd10_service

        svc = get_icd10_service()
    except Exception:
        svc = None

    def _is_forbidden_code(kode_c: str, is_im_flag: bool = False) -> bool:
        ku = re.sub(r"[†*+]", "", (kode_c or "").strip().upper())
        if not ku:
            return True
        if is_im_flag and ku.startswith(("A15", "A16", "A17", "A18", "A19")):
            return True
        if is_rehab_or_pediatric and not is_pregnancy and re.match(r"^O[0-9]{2}", ku):
            return True
        if _is_us_icd10_cm_code(ku, "ICD10"):
            return True
        return False

    def _f1_desc_score(q_text: str, target_text: str) -> float:
        q_toks = set(_ref_tokenize(q_text))
        t_toks = set(_ref_tokenize(target_text))
        if not q_toks or not t_toks:
            return 0.0
        if len(q_toks) == 1 and next(iter(q_toks)) in _GENERIC_SINGLE_REF_TOKENS:
            return 0.0
        if (t_toks - q_toks) & _QUALIFIER_MISMATCH_TOKENS:
            return 0.0
        ov = q_toks & t_toks
        if not ov:
            return 0.0
        rec = len(ov) / len(q_toks)
        prec = len(ov) / len(t_toks)
        return (2.0 * rec * prec) / max(rec + prec, 1e-9)

    # 0. Guard bare tooth element labels without any disease/caries word (e.g. "gigi 46" / "Tooth 46")
    # so they never get misclassified as Dental caries (K02.9) even if AI guesses caries in istilah_klinis.
    if re.fullmatch(
        r"(?:gigi|tooth|teeth|elemen(?:t)?)\s*[0-9]{2}(?:\s*[,;&/-]\s*[0-9]{2})*",
        nama_clean.lower(),
    ):
        if svc is not None:
            v_k08 = svc.validate_code("K08.9")
            if v_k08.get("status") != "KODE_TIDAK_DITEMUKAN":
                return "K08.9", (v_k08.get("judul") or "Disorder of teeth and supporting structures, unspecified")
        return "K08.9", "Disorder of teeth and supporting structures, unspecified"

    # 1. Explicit hospital/clinical normalization rules (Rehab ASD/ID/GDD/DS/GBE/GBRE, susp/obs, SOPT,
    #    HNP Lumbal, OA Genu, MGD, ITB syndrome, Joint stiffness, SPD, Hemiparesis, Myalgia, Dental FDI, etc.),
    #    verified in official dictionary.
    for probe_txt in (nama_clean, clin_clean):
        if not probe_txt or probe_txt == "-":
            continue
        norm_probe = normalize_clinical_diagnosis_text(
            probe_txt,
            include_dental_expand=True,
            is_rehab_or_pediatric=is_rehab_or_pediatric,
        ) or probe_txt
        for q_rule in dict.fromkeys([probe_txt, norm_probe]):
            rule_hits = suggest_icd10_for_text(
                q_rule,
                extra_refs=None,
                use_ref_fallback=False,
                clinical_context=clinical_context,
            )
            for rh in rule_hits:
                rk = _normalize_icd_code(rh.get("kode"))
                if not rk or _is_forbidden_code(rk, bool(rh.get("is_im"))):
                    continue
                base_rk = rk.split()[0].rstrip("†+*")
                if svc is not None:
                    v1 = svc.validate_code(base_rk)
                    if v1.get("status") != "KODE_TIDAK_DITEMUKAN":
                        return rk, (v1.get("judul") or rh.get("deskripsi") or "")
                return rk, (rh.get("deskripsi") or "")

    # 2. Official WHO ICD-10 2010 Vol.3 Index -> Vol.1 Tabular + IM lookup driven by AI's Lead Term + Modifiers
    best_candidates: List[Tuple[float, str, str]] = []  # (score, kode, deskripsi)
    seen_codes: set = set()

    def _add_candidate(score: float, kode_raw: str, desc_raw: str, is_im_flag: bool = False, paired_ast: str = "") -> None:
        kode_n = _normalize_icd_code(kode_raw)
        if not kode_n or _is_forbidden_code(kode_n, is_im_flag):
            return
        if paired_ast and "†" not in kode_n and "*" not in kode_n:
            ast_clean = re.sub(r"[†*+\s]+", "", paired_ast.upper())
            if ast_clean and re.match(r"^[A-TV-Z][0-9]{2}", ast_clean):
                # Preserve official dagger+asterisk pairing when clinical phrase matches dual condition
                phrase_l = f"{nama_clean} {clin_clean} {combined_lt}".lower()
                if any(kw in phrase_l for kw in ("neuropath", "neuropat", "retinopath", "retinopat", "nephropath", "nefropat", "cataract", "katarak", "angiopath", "angiopat", "meningitis", "spondyl", "anemia", "anaemia", "glaucoma", "myopath", "arthropath")):
                    kode_n = f"{kode_n}† {ast_clean}*"
        key_c = kode_n.upper()
        if key_c in seen_codes:
            return
        seen_codes.add(key_c)
        # Penalize generic "unspecified body region" T14.* so site-specific S/T codes win when available
        if re.match(r"^T14(?:\.|$)", key_c):
            score -= 0.22
        best_candidates.append((score, kode_n, (desc_raw or "").strip()))

    if svc is not None:
        # 2a. Direct WHO Vol.3 Alphabetical Index lookup using AI's exact (lead_term, modifiers)
        if lead_clean:
            try:
                for cand in svc.search_index(lead_clean, mods_clean)[:12]:
                    ck = (cand.get("kode") or "").strip()
                    base_s = float(cand.get("skor") or 0.0)
                    if not ck or base_s < 0.50:
                        continue
                    v1 = svc.validate_code(ck)
                    st = v1.get("status")
                    if st == "KODE_TIDAK_DITEMUKAN":
                        continue
                    # Strong preference for leaf VALID codes over non-specific 3-char categories
                    adj_s = base_s + (0.12 if st == "VALID" else -0.15)
                    _add_candidate(
                        adj_s,
                        v1.get("kode") or ck,
                        v1.get("judul") or "",
                        bool(v1.get("is_im")),
                        cand.get("paired_asterisk") or v1.get("paired_code") or "",
                    )
            except Exception:
                pass

        # 2b. Full clinical phrase & lead_term+modifiers via WHO suggest_code (includes Pemicu D IM Includes)
        for q_who in dict.fromkeys(q for q in (clin_clean, combined_lt, nama_clean) if q and q != "-"):
            try:
                sug = svc.suggest_code(q_who)
                for alt in (sug.get("alternatif") or [])[:5]:
                    ak = (alt.get("kode") or "").strip()
                    base_s = float(alt.get("skor") or 0.0)
                    title_alt = str(alt.get("judul") or "")
                    f1_alt = _f1_desc_score(q_who, title_alt)
                    if not ak or (base_s < 0.55 and not (base_s >= 0.40 and f1_alt >= 0.70)):
                        continue
                    st = alt.get("status_vol1")
                    if st == "KODE_TIDAK_DITEMUKAN":
                        continue
                    # Strict IM rule: prefer standard WHO ICD-10 2010 over IM unless diagnosis text explicitly triggers IM
                    std_pref = 0.02 if not alt.get("is_im") else -0.04
                    eff_base = max(base_s, 0.50 + 0.35 * f1_alt) if f1_alt >= 0.70 else base_s
                    adj_s = eff_base + (0.08 if st == "VALID" else -0.15) + std_pref
                    _add_candidate(
                        adj_s,
                        ak,
                        title_alt,
                        bool(alt.get("is_im")),
                        alt.get("paired_asterisk") or "",
                    )
            except Exception:
                pass

        # 2c. Direct Vol.1 Tabular title/includes search (strict F1 + qualifier guard; never prefer IM arbitrarily)
        if not best_candidates or max(c[0] for c in best_candidates) < 0.80:
            q_vol1 = clin_clean or combined_lt or (lead_clean if not mods_clean else "")
            if q_vol1 and len(q_vol1) >= 4:
                try:
                    for vh in svc.repo.search_vol1(q_vol1, limit=12):
                        vk = (vh.get("kode") or "").strip()
                        if not vk:
                            continue
                        v1 = svc.validate_code(vk)
                        if v1.get("status") == "KODE_TIDAK_DITEMUKAN":
                            continue
                        title_txt = str(v1.get("judul") or "")
                        f1 = _f1_desc_score(q_vol1, title_txt)
                        if f1 < 0.55:
                            continue
                        std_pref = 0.02 if not v1.get("is_im") else -0.05
                        sc = 0.45 + 0.45 * f1 + (0.08 if v1.get("status") == "VALID" else -0.10) + std_pref
                        _add_candidate(sc, v1.get("kode") or vk, title_txt, bool(v1.get("is_im")))
                except Exception:
                    pass

        # 2d. AI candidate code strictly verified in official WHO ICD-10 2010 Vol.1 DB.
        # Follow Volume 3 flow FIRST: only use AI candidate as fallback when Vol.3 has no strong hit (< 0.80),
        # and NEVER adopt an IM code arbitrarily from AI (fall back to its standard WHO parent if valid).
        max_vol3_score = max((c[0] for c in best_candidates), default=0.0)
        if max_vol3_score < 0.80 and ai_kode_clean and _is_valid_code_for_system(ai_kode_clean, "ICD10"):
            base_ai = ai_kode_clean.split()[0].rstrip("†+*")
            if not _is_forbidden_code(base_ai, False):
                v_ai = svc.validate_code(base_ai)
                if v_ai.get("is_im"):
                    # Do NOT accept an IM code casually from AI; downgrade to standard WHO parent when valid
                    parent_cand = base_ai.split(".")[0] if len(base_ai) == 5 else base_ai[:5]
                    v_parent = svc.validate_code(parent_cand)
                    if v_parent.get("status") == "VALID" and not v_parent.get("is_im"):
                        v_ai = v_parent
                        ai_kode_clean = v_parent["kode"]
                        base_ai = v_parent["kode"]
                if v_ai.get("status") == "KURANG_SPESIFIK":
                    v_ai9 = svc.validate_code(f"{base_ai}.9")
                    if v_ai9.get("status") == "VALID" and not v_ai9.get("is_im"):
                        v_ai = v_ai9
                        ai_kode_clean = v_ai9["kode"]
                if v_ai.get("status") == "VALID" and not v_ai.get("is_im") and not _is_forbidden_code(v_ai.get("kode") or base_ai, False):
                    final_ai_code = ai_kode_clean if ("†" in ai_kode_clean or "*" in ai_kode_clean or "+" in ai_kode_clean) else (v_ai.get("kode") or base_ai)
                    _add_candidate(0.79, final_ai_code, v_ai.get("judul") or "", False)

    # 3. User's imported IcdReference (ICD-10 + IM) table lookup — NEVER query bare single generic lead_clean
    if icd10_refs:
        ref_queries = [q for q in (clin_clean, combined_lt, nama_clean) if q and q != "-"]
        if not ref_queries and lead_clean:
            ref_queries = [lead_clean]
        for q_ref in dict.fromkeys(ref_queries):
            try:
                for rh in suggest_from_icd_refs(q_ref, icd10_refs, limit=3):
                    rk = (rh.get("kode") or "").strip()
                    if not rk or _is_forbidden_code(rk, bool(rh.get("is_im"))):
                        continue
                    f1 = _f1_desc_score(q_ref, rh.get("deskripsi") or "")
                    if f1 < 0.55:
                        continue
                    sc = 0.48 + 0.42 * f1 + (0.01 if rh.get("is_im") else 0.0)
                    _add_candidate(sc, rk, rh.get("deskripsi") or "", bool(rh.get("is_im")))
            except Exception:
                pass

    if best_candidates:
        best_candidates.sort(key=lambda x: x[0], reverse=True)
        top_score, top_code, top_desc = best_candidates[0]
        if top_score >= 0.62:
            # Apply dorsopathy site code (e.g. Spondylolisthesis M43.1 + lumbar -> M43.16)
            site_hit = apply_dorsopathy_site_code(top_code, f"{nama_clean} {clin_clean}")
            if site_hit:
                top_code = site_hit[0]
                if top_desc and site_hit[1] not in top_desc:
                    top_desc = f"{top_desc} ({site_hit[1]})"
            return top_code, top_desc
    return None


def _resolve_icd9_from_leadterm(
    nama: str,
    lead_term: str,
    modifiers: List[str],
    istilah_klinis: str,
    icd9_refs: Optional[List[Dict[str, Any]]] = None,
    is_pregnancy: bool = False,
) -> Optional[Tuple[str, str]]:
    """Resolve an AI-extracted procedure + Lead Term strictly from the official ICD-9-CM dictionary."""
    nama_clean = (nama or "").strip()
    lead_clean = (lead_term or "").strip()
    mods_clean = [str(m).strip() for m in (modifiers or []) if str(m).strip()]
    clin_clean = (istilah_klinis or "").strip()
    combined_lt = " ".join([lead_clean, *mods_clean]).strip()
    all_low = f"{nama_clean} {clin_clean} {combined_lt}".lower()

    try:
        from app.services.icd9 import get_icd9_service

        svc9 = get_icd9_service()
    except Exception:
        svc9 = None

    def _lookup_9(code_c: str) -> Tuple[str, str]:
        if svc9 is not None:
            det = svc9.lookup_code(code_c)
            if det:
                return str(det.get("kode") or code_c), str(det.get("judul") or "")
        return code_c, ""

    # 1. Deterministic high-precision clinical procedure rules verified against icd9.db
    if _is_cerumen_irrigation_proc(nama_clean) or (
        any(w in all_low for w in ("cerumen", "serumen", "earwax"))
        and any(w in all_low for w in ("irrigat", "lavage", "wash", "extract", "remov", "ekstraksi"))
    ):
        return _lookup_9("96.52")
    if re.search(r"\bt[iy]mpanometr[iy]|tympanogram\b", all_low):
        return _lookup_9("95.41")
    if is_pregnancy and any(w in all_low for w in ("usg", "ultrasound", "ultrasonograph", "sonograph")):
        return _lookup_9("88.78")
    if (
        re.search(r"\bkonsul(?:tasi)?\b|\bconsultation\b", all_low)
        and not any(w in all_low for w in ("terapi", "therapy", "diathermy", "stimul", "massage", "latihan", "exercise", "irigasi", "ekstraksi", "usg", "bedah", "operasi"))
    ):
        return _lookup_9("89.07")

    # 2. Official ICD-9-CM Index to Procedures -> Tabular List lookup using AI's Lead Term + Modifiers
    best_candidates: List[Tuple[float, str, str]] = []
    seen_codes: set = set()

    def _pick_leaf_icd9(det_obj: Dict[str, Any]) -> Dict[str, Any]:
        """Resolve a non-leaf 3-digit ICD-9 category to its safest leaf subcode (prefer .x9 / 'Other/Unspecified')."""
        if not det_obj or not det_obj.get("children") or svc9 is None:
            return det_obj
        children = det_obj["children"]
        preferred = next(
            (ch for ch in reversed(children) if str(ch.get("kode") or "").endswith("9")),
            None,
        ) or next(
            (
                ch
                for ch in children
                if any(w in str(ch.get("judul") or "").lower() for w in ("unspecified", "other", "not otherwise"))
            ),
            None,
        ) or children[-1]
        return svc9.lookup_code(preferred["kode"]) or det_obj

    def _add9(score: float, kode_raw: str, desc_raw: str) -> None:
        kn = _normalize_icd_code(kode_raw)
        if not kn or not _is_valid_code_for_system(kn, "ICD9"):
            return
        desc_final = (desc_raw or "").strip()
        if svc9 is not None:
            det_check = svc9.lookup_code(kn)
            if not det_check:
                return
            if det_check.get("children"):
                leaf_det = _pick_leaf_icd9(det_check)
                kn = str(leaf_det.get("kode") or kn)
                desc_final = str(leaf_det.get("judul") or desc_final).strip()
            elif not desc_final:
                desc_final = str(det_check.get("judul") or "").strip()
        if kn in seen_codes:
            return
        seen_codes.add(kn)
        best_candidates.append((score, kn, desc_final))

    if svc9 is not None:
        # 2a. Direct Index strip hierarchy walk using AI's exact (lead_term, modifiers)
        if lead_clean:
            try:
                for hit in svc9._resolve_main_term_subtree(lead_clean, mods_clean)[:10]:
                    if hit.get("omit_code"):
                        continue
                    hk = (hit.get("kode") or "").strip()
                    if not hk:
                        continue
                    det = svc9.lookup_code(hk)
                    if not det:
                        continue
                    if det.get("children"):
                        det = _pick_leaf_icd9(det)
                    _add9(float(hit.get("skor") or 0.6) + 0.08, str(det.get("kode") or hk), str(det.get("judul") or ""))
            except Exception:
                pass

        # 2b. Full phrase & lead_term+modifiers via ICD-9 suggest_code
        for q9 in dict.fromkeys(q for q in (clin_clean, combined_lt, nama_clean) if q and q != "-"):
            try:
                sug9 = svc9.suggest_code(q9)
                for alt in (sug9.get("alternatif") or [])[:4]:
                    ak = (alt.get("kode") or "").strip()
                    if not ak:
                        continue
                    _add9(float(alt.get("skor") or 0.5), ak, str(alt.get("judul") or ""))
            except Exception:
                pass

        # 2c. Direct Tabular search fallback
        if not best_candidates or max(c[0] for c in best_candidates) < 0.72:
            q_tab = clin_clean or combined_lt or lead_clean
            if q_tab and len(q_tab) >= 3:
                q_toks = {t for t in re.findall(r"[a-z0-9]+", q_tab.lower()) if len(t) >= 3}
                try:
                    for th in svc9.repo.search_tabular(q_tab, limit=10):
                        tk = (th.get("kode") or "").strip()
                        if not tk:
                            continue
                        det = svc9.lookup_code(tk)
                        if not det:
                            continue
                        if det.get("children"):
                            det = _pick_leaf_icd9(det)
                        t_toks = set(re.findall(r"[a-z0-9]+", str(det.get("judul") or "").lower()))
                        overlap = len(q_toks & t_toks) / max(len(q_toks), 1)
                        _add9(0.45 + 0.45 * overlap, str(det.get("kode") or tk), str(det.get("judul") or ""))
                except Exception:
                    pass

    # 3. User's imported IcdReference (ICD-9) table lookup
    if icd9_refs:
        for q_ref in dict.fromkeys(q for q in (clin_clean, combined_lt, lead_clean, nama_clean) if q and q != "-"):
            try:
                for rh in suggest_from_icd_refs(q_ref, icd9_refs, limit=3):
                    rk = (rh.get("kode") or "").strip()
                    if not rk or not _is_valid_code_for_system(rk, "ICD9"):
                        continue
                    q_toks = {t for t in re.findall(r"[a-z0-9]+", q_ref.lower()) if len(t) >= 3}
                    d_toks = set(re.findall(r"[a-z0-9]+", (rh.get("deskripsi") or "").lower()))
                    overlap = len(q_toks & d_toks) / max(len(q_toks), 1)
                    _add9(0.46 + 0.40 * overlap, rk, str(rh.get("deskripsi") or ""))
            except Exception:
                pass

    if best_candidates:
        best_candidates.sort(key=lambda x: x[0], reverse=True)
        top_score, top_code, top_desc = best_candidates[0]
        if top_score >= 0.42:
            return top_code, top_desc
    return None


def _normalize_ai_hit(
    hit: Dict[str, Any],
    fallback_text: str,
    sistem: str = "ICD10",
    is_rehab_or_pediatric: bool = False,
    icd10_refs: Optional[List[Dict[str, Any]]] = None,
    icd9_refs: Optional[List[Dict[str, Any]]] = None,
    is_pregnancy: bool = False,
    clinical_context: str = "",
) -> List[Dict[str, str]]:
    sys_u = (sistem or "ICD10").strip().upper()

    def _resolve_sub_entry(sub: Dict[str, Any]) -> Optional[Dict[str, str]]:
        nama = str(sub.get("nama") or sub.get("diagnosa") or sub.get("tindakan") or fallback_text).strip() or fallback_text
        lead_term = str(sub.get("lead_term") or "").strip()
        raw_mods = sub.get("modifiers")
        if isinstance(raw_mods, list):
            modifiers = [str(m).strip() for m in raw_mods if str(m).strip()]
        elif isinstance(raw_mods, str) and raw_mods.strip():
            modifiers = [m.strip() for m in re.split(r"[,;]+", raw_mods) if m.strip()]
        else:
            modifiers = []
        istilah_klinis = str(sub.get("istilah_klinis") or "").strip()
        raw_kode = _normalize_icd_code(sub.get("kode"))
        raw_desc = str(sub.get("deskripsi") or "").strip()

        resolved_kode = ""
        resolved_desc = ""

        # Primary flow: AI provides Split + Lead Term / Istilah Klinis + candidate code -> strictly verified in official dictionary DB.
        if lead_term or istilah_klinis:
            if sys_u == "ICD10":
                dict_hit = _resolve_icd10_from_leadterm(
                    nama=nama,
                    lead_term=lead_term,
                    modifiers=modifiers,
                    istilah_klinis=istilah_klinis,
                    icd10_refs=icd10_refs,
                    is_rehab_or_pediatric=is_rehab_or_pediatric,
                    is_pregnancy=is_pregnancy,
                    clinical_context=clinical_context,
                    ai_kode=raw_kode,
                )
            elif sys_u == "ICD9":
                dict_hit = _resolve_icd9_from_leadterm(
                    nama=nama,
                    lead_term=lead_term,
                    modifiers=modifiers,
                    istilah_klinis=istilah_klinis,
                    icd9_refs=icd9_refs,
                    is_pregnancy=is_pregnancy,
                )
            else:
                dict_hit = None
            if dict_hit and dict_hit[0]:
                resolved_kode, resolved_desc = dict_hit[0], dict_hit[1]

        # Fallback / backward-compatibility (e.g. legacy payload or mocked tests returning explicit code)
        if not resolved_kode and raw_kode and _is_valid_code_for_system(raw_kode, sys_u):
            resolved_kode = raw_kode
            resolved_desc = raw_desc

        if not resolved_kode:
            return None

        out_entry: Dict[str, str] = {
            "nama": nama,
            "kode": resolved_kode,
            "deskripsi": resolved_desc or raw_desc,
        }
        if lead_term:
            out_entry["lead_term"] = lead_term
        if istilah_klinis:
            out_entry["istilah_klinis"] = istilah_klinis
        return out_entry

    raw_items = hit.get("items")
    norm_items: List[Dict[str, str]] = []
    if isinstance(raw_items, list) and raw_items:
        for sub in raw_items:
            if not isinstance(sub, dict):
                continue
            resolved = _resolve_sub_entry(sub)
            if resolved:
                norm_items.append(resolved)

    if not norm_items:
        resolved_top = _resolve_sub_entry(hit)
        if not resolved_top:
            return []
        norm_items = [resolved_top]

    if sys_u == "ICD10":
        return _post_split_merged_icd10_items(
            norm_items,
            is_rehab_or_pediatric=is_rehab_or_pediatric,
            icd10_refs=icd10_refs,
        )
    return norm_items


def _parse_ai_json_response(content: str) -> Any:
    """Parse AI JSON output with resilient cleanup and per-entry recovery on minor LLM syntax glitches."""
    text = (content or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.DOTALL).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    m_json = re.search(r"\{.*\}", text, re.DOTALL)
    cand = m_json.group(0) if m_json else text
    try:
        return json.loads(cand)
    except json.JSONDecodeError:
        pass

    # Repair common LLM JSON glitches: trailing commas, missing commas between objects/lines.
    repaired = re.sub(r",\s*([}\]])", r"\1", cand)
    repaired = re.sub(r"([}\]])\s*(?=[{\[])", r"\1, ", repaired)
    repaired = re.sub(
        r'((?:"(?:\\.|[^"\\])*"|\btrue\b|\bfalse\b|\bnull\b|-?\d+(?:\.\d+)?)\s*)\r?\n(\s*"[^"\r\n]+"\s*:)',
        r"\1,\n\2",
        repaired,
    )
    try:
        return json.loads(repaired)
    except json.JSONDecodeError as orig_err:
        # Recover individual valid {"idx": ...} result objects so one bad entry doesn't fail the chunk.
        decoder = json.JSONDecoder()
        recovered: List[Dict[str, Any]] = []
        for m_obj in re.finditer(r'\{\s*"idx"\s*:', repaired):
            try:
                obj, _ = decoder.raw_decode(repaired, m_obj.start())
                if isinstance(obj, dict) and "idx" in obj:
                    recovered.append(obj)
            except json.JSONDecodeError:
                continue
        if recovered:
            return {"results": recovered}
        raise orig_err


def _call_ai_batch(items: List[Dict[str, Any]], _retry: int = 0) -> Tuple[Dict[int, Dict[str, Any]], int]:
    if not settings.AI_API_KEY:
        raise ValueError("AI_API_KEY belum dikonfigurasi pada environment server.")
    if not items:
        return {}, 0

    prompt_items = []
    for it in items:
        p_it: Dict[str, Any] = {
            "idx": it["idx"],
            "sistem": it["sistem"],
            "teks": it["teks"],
            "poli": it.get("poli", ""),
        }
        if it.get("konteks"):
            p_it["konteks"] = it["konteks"]
        if it.get("bukti_klinis"):
            p_it["bukti_klinis"] = it["bukti_klinis"]
        if it.get("analisis_segmen"):
            p_it["analisis_segmen"] = it["analisis_segmen"]
        if it.get("referensi_cm_im"):
            p_it["referensi_cm_im"] = it["referensi_cm_im"]
        prompt_items.append(p_it)

    systems_in_batch = {str(it.get("sistem") or "").upper() for it in items}
    if systems_in_batch == {"ICD9"}:
        system_prompt = (
            "Anda adalah asisten klinis rumah sakit Indonesia yang membantu tahap SPLIT tindakan dan pencarian LEAD TERM "
            "untuk Kamus Resmi ICD-9-CM (Index to Procedures & Tabular List). "
            "PENTING: Tugas Anda HANYA melakukan 2 hal (JANGAN mengarang kode ICD-9 sendiri — kode resmi akan diambil "
            "dan divalidasi langsung oleh sistem dari Kamus ICD-9-CM rumah sakit berdasarkan Lead Term Anda):\n"
            "1. SPLIT: Pisahkan tindakan yang tergabung menjadi elemen terpisah dalam array 'items', dan PERTAHANKAN "
            "penulisan nama tindakan asli dokter pada field 'nama'.\n"
            "2. CARI LEAD TERM & ISTILAH BAKU (INGGRIS): Untuk tiap tindakan hasil split, tentukan:\n"
            "   - 'lead_term': kata kunci utama tindakan/prosedur bahasa Inggris baku untuk Indeks Alfabetis ICD-9-CM "
            "(mis. 'Irrigation', 'Excision', 'Incision', 'Removal', 'Repair', 'Biopsy', 'Ultrasonography', 'Tympanometry', "
            "'Audiometry', 'Consultation', 'Therapy', 'Extraction', 'Suture'), BUKAN nama organnya (kecuali eponim seperti 'Appendectomy').\n"
            "   - 'modifiers': array kata penjelas bahasa Inggris baku (organ, pendekatan, alat, obstetri/gravid, mis. ['ear', 'canal'] atau ['gravid', 'uterus']).\n"
            "   - 'istilah_klinis': frasa tindakan bahasa Inggris lengkap (mis. 'Irrigation of ear canal', 'Diagnostic ultrasound of gravid uterus', 'Speech therapy').\n"
            "Kembalikan HANYA JSON valid: "
            '{"results": [{"idx": number, "items": [{"nama": string, "lead_term": string, "modifiers": [string], "istilah_klinis": string}]}]}.'
        )
    elif systems_in_batch == {"ICD10"}:
        system_prompt = (
            "Anda adalah asisten klinis rumah sakit Indonesia yang membantu tahap SPLIT diagnosa dan pencarian LEAD TERM "
            "sesuai alur resmi WHO ICD-10 Tahun 2010 Volume 3 (Alphabetical Index) -> Volume 1 (Tabular List) di Kamus Resmi rumah sakit:\n"
            "ATURAN WAJIB (SANGAT KETAT):\n"
            "A. FOKUS 100% PADA DIAGNOSA TERTULIS DOKTER: JANGAN menambah diagnosa baru, JANGAN mengurangi/menghapus diagnosa dokter, "
            "dan JANGAN mengubah makna klinis apa yang diketik dokter pada 'teks'.\n"
            "B. DILARANG MEMPERKIRAKAN / MENCARI LOKASI ANATOMI: Jika dokter TIDAK menulis lokasi anatomi pada diagnosa "
            "(mis. hanya 'OA', 'STT', 'LBP', 'Impaksi', 'Fraktur'), JANGAN PERNAH menebak atau menambahkan lokasi (biarkan unspecified sesuai Volume 3).\n"
            "C. IKUTI ALUR WHO ICD-10 VOLUME 3: Tentukan 'lead_term' (kata benda kondisi/penyakit utama bahasa Inggris baku sesuai Volume 3) "
            "dan 'modifiers' HANYA dari kata penjelas yang benar-benar tertulis di diagnosa dokter.\n"
            "D. JANGAN SEMBARANGAN MENGGUNAKAN KODE IM (Indonesian Modification): Selalu utamakan kode STANDAR WHO ICD-10 2010 "
            "(mis. A91, B86, J47, K01.1, N40, J44.9). Kode IM hanya boleh dipakai jika pemicu spesifik IM benar-benar tertulis eksplisit "
            "pada teks diagnosa dokter (mis. 'BE eksaserbasi'=J47.1, 'DHF syok'=A91.0, 'ACOS'=J44.90, 'Impaksi 38'=K01.17, 'Fraktur kompresi lumbal'=S32.00).\n"
            "1. SPLIT DULU (Tahap A): Jika pada 'teks' ada beberapa diagnosa tergabung (termasuk tanpa spasi, ';', '+', '/', koma antar-penyakit, "
            "mis. 'GDDDS' -> 'GDD' & 'DS', 'GBRESPD' -> 'GBRE' & 'SPD', 'ASDID' -> 'ASD' & 'ID', 'GDDUnderweight' -> 'GDD' & 'Underweight', 'ASDISPA' -> 'ASD' & 'ISPA', "
            "'DMT2HT' -> 'DMT2' & 'HT', 'SNHEPILEPSI' -> 'SNH' & 'EPILEPSI', 'Cervical radikulopatign fungsi tangan kanan' -> 'Cervical radikulopati' & 'ggn fungsi tangan kanan', "
            "'asma persisten beratdispepsia' -> 'asma persisten berat' & 'dispepsia', 'LBP Osteoporosis' -> 'LBP' & 'Osteoporosis', 'LBP dispepsia' -> 'LBP' & 'dispepsia'), "
            "WAJIB pisahkan dulu menjadi elemen terpisah dalam array 'items'. "
            "JANGAN PERNAH menggabungkan 2 kode berbeda dengan koma dalam 1 item (contoh salah: 'M54.5, K30') — setiap diagnosa berbeda WAJIB menjadi objek terpisah di 'items'. "
            "PERTAHANKAN penulisan asli tiap segmen dokter pada field 'nama' tanpa menambah/mengurangi kata. "
            "Pengecualian: kombinasi etiologi+manifestasi dagger-asterisk (mis. 'DM neuropati', 'DM retinopati', 'DM nefropati', 'Meningitis TB', "
            "'Anemia pada CKD') tetap 1 item agar dicocokkan sebagai pasangan dagger-asterisk di kamus. "
            "Sebaliknya, untuk defisit/gejala sisa neurologis dengan 'e.c.' penyebab (mis. 'Hemiparese sinistra e.c ICH', 'Hemiparese dextra ec SNH/stroke fase kronik', 'Disartria ec stroke fase kronik', 'GDD e.c CP Spastik'), WAJIB split menjadi 2 item terpisah dan kode keduanya (mis. G81.9 & I61.9/I69.1/I69.3, R47.1 & I69.3, F88 & G80.1).\n"
            "2. CARI LEAD TERM & ISTILAH BAKU VOLUME 3 (Tahap B): Untuk MASING-MASING segmen hasil split, terjemahkan singkatan, typo, dan istilah Indonesia "
            "(mengacu pada teks diagnosa tertulis & kolom 'poli' saja) menjadi istilah medis bahasa Inggris baku untuk Indeks Alfabetis WHO ICD-10 Vol. 3:\n"
            "   - 'lead_term': kata kunci kondisi/penyakit utama bahasa Inggris baku sesuai Volume 3 (mis. 'Polyp', 'Delay', 'Autism', 'Hypertension', 'Diabetes', 'Displacement', 'Caries', 'Observation', 'Sequelae', 'Infarction', 'Failure', 'Insomnia').\n"
            "   - 'modifiers': array modifier/sub-term bahasa Inggris baku HANYA yang tertulis di diagnosa dokter.\n"
            "   - 'istilah_klinis': frasa medis bahasa Inggris baku lengkap sesuai teks tertulis dokter.\n"
            "   - 'kode': kandidat kode STANDAR WHO ICD-10 Tahun 2010 yang paling tepat sesuai Volume 3 -> Volume 1 (BUKAN ICD-10-CM AS seperti G89/O09/K64/R26.9/R13.1; jangan pakai kode IM bila tidak tertulis eksplisit).\n"
            "Panduan terjemahan singkatan RS Indonesia (perhatikan juga kolom 'poli'):\n"
            "- Rehab Medik/Anak: ASD = Childhood autism (F84.0); ID = Intellectual disability (F71.1); GDD = Global developmental delay (F88); "
            "Sensory processing disorder = F88; Fine motor disorder = F82; DS = Down syndrome (Q90.9); GBE = Expressive language disorder (F80.1); "
            "GBRE = Receptive language disorder (F80.2); ADHD = Attention-deficit hyperactivity disorder (F90.0); ITB syndrome = Iliotibial band syndrome (M76.3); "
            "Joint stiffness (non-TMJ) = Stiffness of joint (M25.6); CPSP = I69.8/R52.2 (BUKAN K07.60/G89).\n"
            "- Mata: MGD / Meibomian gland dysfunction = Other specified disorders of eyelid (H02.8); Trikiasis = H02.0.\n"
            "- Jantung: AR (Aortic regurgitation) = I35.1; MR = I34.0; TR = I36.1; MS (Mitral Stenosis) = I05.0 (BUKAN I45.9); HHD = I11.9; CCS (Chronic Coronary Syndrome) = I25.1 (BUKAN D47.1); AFRVR / AF = I48 (BUKAN I49.0); PVC / VPC = I49.3 (BUKAN I49.2); RBBB = I45.1; LBBB = I44.7; DCM = I42.0; OMI = I25.2; PAD (Peripheral Arterial Disease) = I73.9 (BUKAN M72.1); ALO (Acute Lung Oedema / Edem Paru) = J81; Efusi pleura = J90 (BUKAN I31.3); Renal cyst = N28.1 (BUKAN E27.8); Congestive hepatopathy = K76.1 (BUKAN I87.8); Hepatitis B = B18.1 (BUKAN A06.4); Demam tifoid = A01.0 (BUKAN R50.9).\n"
            "- Umum/Dalam/Paru/Saraf/THT/Gigi: HT = I10; DM/DMT2 = E11.9; PPOK = J44.9 (J44.1 eksaserbasi, J44.90 HANYA jika ACOS tertulis); SOPT = B90.9; susp/obs TB di awal = Z03.0; "
            "susp/obs lain di awal = Z03.8; BE = J47 (J47.0/J47.1 HANYA jika stabil/eksaserbasi tertulis); ISK = N39.0; SNH = I63.9; Post stroke / Sequele stroke / Post SNH = I69.3 (BUKAN I69.4, kecuali tertulis perdarahan/ICH/IVH/SAH); ICH = I61.9; Hemiparesis = G81.9; Myalgia = M79.1; "
            "Insomnia = G47.0 (F51.0 HANYA jika nonorganik/psikogenik atau akibat obat-obatan tertulis); "
            "HNP Lumbal = M51.2 (M51.1† G55.1* HANYA jika radikulopati tertulis di diagnosa); Spondylolistesis lumbal = M43.16; "
            "OA tanpa lokasi = M19.9 (JANGAN menebak lokasi); OA Genu = M17.0; LBP = M54.5; STT tanpa lokasi = D21.9; "
            "Gigi FDI (KG=K02.9, NP/GP=K04.1, GR=K08.3, Impaksi tanpa lokasi=K01.1).\n"
            "- Konteks Kehamilan/Neonatus: jika ada 'konteks' hamil/obstetri sertakan 'complicating pregnancy'; jika bayi <28 hari sertakan 'neonatal/newborn'.\n"
            "Kembalikan HANYA JSON valid: "
            '{"results": [{"idx": number, "items": [{"nama": string, "lead_term": string, "modifiers": [string], "istilah_klinis": string, "kode": string}]}]}.'
        )
    else:
        system_prompt = (
            "Anda adalah asisten klinis rumah sakit Indonesia yang membantu tahap SPLIT diagnosa/tindakan dan pencarian LEAD TERM "
            "untuk Kamus Resmi WHO ICD-10 Tahun 2010 (Volume 3 -> Volume 1) dan Kamus ICD-9-CM.\n"
            "ATURAN WAJIB: (1) Fokus 100% pada teks diagnosa/tindakan tertulis dokter tanpa menambah/mengurangi; "
            "(2) DILARANG memperkirakan atau mencari lokasi anatomi yang tidak tertulis di diagnosa; "
            "(3) Ikuti alur WHO ICD-10 Volume 3; (4) Utamakan kode standar WHO ICD-10 2010 — jangan sembarangan memakai kode IM bila pemicu IM tidak tertulis eksplisit.\n"
            "1. SPLIT: Pisahkan setiap diagnosa/tindakan tergabung (termasuk tanpa spasi seperti 'GDDDS' -> 'GDD' & 'DS', 'DMT2HT' -> 'DMT2' & 'HT') "
            "menjadi elemen terpisah dalam array 'items', pertahankan teks asli tiap segmen pada field 'nama'.\n"
            "2. LEAD TERM & KANDIDAT KODE: Untuk ICD10 cari Lead Term penyakit/kondisi (WHO Vol. 3) + kandidat 'kode' standar WHO ICD-10 2010 (perhatikan kolom 'poli'); "
            "untuk ICD9 cari Lead Term kata kerja tindakan/prosedur (ICD-9-CM Index). "
            "Sertakan 'modifiers' HANYA dari kata penjelas yang tertulis di teks dokter dan 'istilah_klinis' bahasa Inggris baku.\n"
            "Kembalikan HANYA JSON valid: "
            '{"results": [{"idx": number, "items": [{"nama": string, "lead_term": string, "modifiers": [string], "istilah_klinis": string, "kode": string}]}]}.'
        )
    user_prompt = json.dumps({"items": prompt_items}, ensure_ascii=False)

    url = f"{settings.AI_BASE_URL.rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings.AI_API_KEY}",
        "Content-Type": "application/json",
    }
    base_body: Dict[str, Any] = {
        "model": settings.AI_MODEL,
        "temperature": 0.0 if _retry > 0 else 0.1,
        "max_tokens": 8192,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }

    def _split_and_retry(extra_tokens: int) -> Tuple[Dict[int, Dict[str, Any]], int]:
        mid = len(items) // 2
        merged_res: Dict[int, Dict[str, Any]] = {}
        total_tok = extra_tokens
        last_err: Optional[Exception] = None
        for sub_items in (items[:mid], items[mid:]):
            try:
                sub_res, sub_tok = _call_ai_batch(sub_items, _retry=_retry)
                merged_res.update(sub_res)
                total_tok += sub_tok
            except Exception as exc:
                last_err = exc
        if merged_res or last_err is None:
            return merged_res, total_tok
        raise last_err

    # Retry transient HTTP 429/5xx and network/timeout glitches before failing or splitting the chunk.
    # Fail fast on auth/quota errors (401/402/403) with provider body preserved for clear notifications.
    transient_statuses = {429, 500, 502, 503, 504}
    non_retryable_statuses = {401, 402, 403}
    data: Optional[Dict[str, Any]] = None
    last_http_exc: Optional[Exception] = None
    with httpx.Client(timeout=settings.AI_TIMEOUT_SECONDS) as client:
        for attempt in range(3):
            try:
                resp = client.post(
                    url,
                    headers=headers,
                    json={**base_body, "reasoning_effort": "low", "response_format": {"type": "json_object"}},
                )
                if resp.status_code == 400:
                    resp = client.post(
                        url,
                        headers=headers,
                        json={**base_body, "reasoning_effort": "low"},
                    )
                if resp.status_code == 400:
                    resp = client.post(url, headers=headers, json=base_body)
                if resp.status_code in non_retryable_statuses:
                    body_preview = ""
                    try:
                        body_preview = (resp.text or "").strip()[:240]
                    except Exception:
                        pass
                    raise ValueError(f"HTTP {resp.status_code}: {body_preview or 'Akses/kuota API AI ditolak'}")
                if resp.status_code in transient_statuses:
                    body_preview = ""
                    try:
                        body_preview = (resp.text or "").strip()[:240]
                    except Exception:
                        pass
                    # If provider returns 429 specifically for exhausted quota/balance, fail fast
                    if any(
                        kw in body_preview.lower()
                        for kw in ("insufficient_quota", "insufficient balance", "quota exceeded", "credit balance", "out of credits")
                    ):
                        raise ValueError(f"HTTP {resp.status_code}: {body_preview}")
                    if attempt < 2:
                        time.sleep(min(4.0, 1.2 * (attempt + 1)))
                        continue
                resp.raise_for_status()
                try:
                    data = resp.json()
                except (json.JSONDecodeError, ValueError) as json_exc:
                    body_snip = (getattr(resp, "text", "") or "").strip()[:160]
                    last_http_exc = ValueError(f"Respons server AI bukan JSON valid: {body_snip or json_exc}")
                    if attempt < 2:
                        time.sleep(min(4.0, 1.2 * (attempt + 1)))
                        continue
                    break
                break
            except (httpx.TimeoutException, httpx.NetworkError) as net_exc:
                last_http_exc = net_exc
                if attempt < 2:
                    time.sleep(min(4.0, 1.2 * (attempt + 1)))
                    continue
            except httpx.HTTPStatusError as status_exc:
                last_http_exc = status_exc
                sc = status_exc.response.status_code if status_exc.response is not None else 0
                if sc in transient_statuses and attempt < 2:
                    time.sleep(min(4.0, 1.5 * (attempt + 1)))
                    continue
                break

    if data is None:
        non_splittable_4xx = (
            isinstance(last_http_exc, httpx.HTTPStatusError)
            and last_http_exc.response is not None
            and last_http_exc.response.status_code in {400, 401, 402, 403, 404}
        )
        if len(items) > 1 and not non_splittable_4xx and not (
            last_http_exc is not None
            and classify_ai_error(last_http_exc).get("code") in {"quota_exceeded", "auth_invalid", "unconfigured"}
        ):
            return _split_and_retry(0)
        if last_http_exc is not None:
            raise last_http_exc
        raise ValueError("Layanan AI tidak merespons setelah beberapa kali percobaan.")

    tokens_used = int((data.get("usage") or {}).get("total_tokens") or 0)
    choice0 = (data.get("choices") or [{}])[0]
    content = ((choice0.get("message") or {}).get("content") or "").strip()

    if not content:
        if len(items) > 1:
            return _split_and_retry(tokens_used)
        if _retry < 1:
            sub_res, sub_tok = _call_ai_batch(items, _retry=_retry + 1)
            return sub_res, tokens_used + sub_tok
        finish_r = choice0.get("finish_reason") or "empty"
        raise ValueError(
            f"Layanan AI mengembalikan jawaban kosong (finish_reason={finish_r}). Coba ulangi lagi."
        )
    try:
        parsed = _parse_ai_json_response(content)
    except json.JSONDecodeError:
        if len(items) > 1:
            return _split_and_retry(tokens_used)
        if _retry < 1:
            sub_res, sub_tok = _call_ai_batch(items, _retry=_retry + 1)
            return sub_res, tokens_used + sub_tok
        raise
    results_list = parsed.get("results") if isinstance(parsed, dict) else parsed
    out: Dict[int, Dict[str, Any]] = {}
    if isinstance(results_list, list):
        for r in results_list:
            if not isinstance(r, dict) or "idx" not in r:
                continue
            try:
                idx = int(r["idx"])
            except (TypeError, ValueError):
                continue
            raw_sub = r.get("items")
            if isinstance(raw_sub, list) and raw_sub:
                cleaned_sub = []
                for s in raw_sub:
                    if not isinstance(s, dict):
                        continue
                    k = _normalize_icd_code(s.get("kode"))
                    lt = str(s.get("lead_term") or "").strip()
                    ik = str(s.get("istilah_klinis") or "").strip()
                    raw_mods = s.get("modifiers")
                    mods_list = (
                        [str(m).strip() for m in raw_mods if str(m).strip()]
                        if isinstance(raw_mods, list)
                        else []
                    )
                    if not k and not lt and not ik:
                        continue
                    sub_obj: Dict[str, Any] = {
                        "nama": str(s.get("nama") or s.get("diagnosa") or s.get("tindakan") or "").strip(),
                        "kode": k,
                        "deskripsi": str(s.get("deskripsi") or "").strip(),
                    }
                    if lt:
                        sub_obj["lead_term"] = lt
                    if mods_list:
                        sub_obj["modifiers"] = mods_list
                    if ik:
                        sub_obj["istilah_klinis"] = ik
                    cleaned_sub.append(sub_obj)
                if cleaned_sub:
                    out[idx] = {
                        "kode": ", ".join(dict.fromkeys(x["kode"] for x in cleaned_sub if x.get("kode"))),
                        "deskripsi": cleaned_sub[0]["deskripsi"],
                        "items": cleaned_sub,
                    }
                    continue
            kode = _normalize_icd_code(r.get("kode"))
            desc = str(r.get("deskripsi") or "").strip()
            nama = str(r.get("nama") or "").strip()
            lt_top = str(r.get("lead_term") or "").strip()
            ik_top = str(r.get("istilah_klinis") or "").strip()
            mods_top = (
                [str(m).strip() for m in r.get("modifiers") if str(m).strip()]
                if isinstance(r.get("modifiers"), list)
                else []
            )
            if kode or lt_top or ik_top:
                out[idx] = {
                    "kode": kode,
                    "deskripsi": desc,
                    **({"nama": nama} if nama else {}),
                    **({"lead_term": lt_top} if lt_top else {}),
                    **({"modifiers": mods_top} if mods_top else {}),
                    **({"istilah_klinis": ik_top} if ik_top else {}),
                }
    return out, tokens_used


def test_ai_connection(facility_id: int) -> Dict[str, Any]:
    """Run a tiny 1-term Split + Lead Term -> Dictionary health probe to verify AI is live."""
    if not settings.AI_API_KEY:
        al = classify_ai_error("AI_API_KEY belum dikonfigurasi")
        record_ai_runtime_event(facility_id, status="error", alert=al, source="health_check")
        return {"ok": False, "alert": al, "model": settings.AI_MODEL}
    probe = [{"idx": 0, "sistem": "ICD10", "teks": "Polip nasal", "poli": "Poli THT"}]
    try:
        res_map, tok = _call_ai_batch(probe)
        hit = res_map.get(0) or {}
        norm = _normalize_ai_hit(hit, "Polip nasal", sistem="ICD10")
        if not norm:
            raise ValueError("AI merespons tetapi tidak menghasilkan Lead Term / kode kamus yang valid.")
        clear_ai_runtime_event(facility_id)
        record_ai_runtime_event(facility_id, status="ok", alert=None, tokens_used=tok, source="health_check")
        return {
            "ok": True,
            "model": settings.AI_MODEL,
            "tokens_used": tok,
            "sample": norm[0],
        }
    except Exception as exc:
        al = classify_ai_error(exc, failed_terms=1)
        record_ai_runtime_event(facility_id, status="error", alert=al, source="health_check")
        return {"ok": False, "alert": al, "model": settings.AI_MODEL}


def _normalize_periode_filter(periode: str) -> str:
    p = periode.strip()
    if re.fullmatch(r"\d{2}-\d{2}-\d{4}", p):
        _, mm, yyyy = p.split("-")
        return f"{yyyy}-{mm}"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", p):
        return p[:7]
    return p


def _pick_highest_score_who_code(
    diag_text: str,
    ref_index: Optional[Dict[str, Any]] = None,
    min_score: float = 0.70,
) -> Optional[Dict[str, Any]]:
    """Query Vol.3 -> Vol.1 and return the highest-scoring valid ICD-10 candidate."""
    if not diag_text or diag_text.strip() in {"", "-"}:
        return None
    try:
        from app.services.icd10 import get_icd10_service

        svc = get_icd10_service()
        sug = svc.suggest_code(diag_text)
    except Exception:
        return None

    alts = sorted(
        sug.get("alternatif") or [],
        key=lambda a: float(a.get("skor") or 0.0),
        reverse=True,
    )
    exact_map = (ref_index or {}).get("exact") or {}
    for alt in alts:
        kode = (alt.get("kode") or "").strip().upper()
        skor = float(alt.get("skor") or 0.0)
        if not kode or skor < min_score or alt.get("status_vol1") != "VALID":
            continue
        if exact_map and kode not in exact_map:
            continue
        return {
            "kode": kode,
            "judul": alt.get("judul") or "",
            "skor": skor,
        }
    return None


def validate_entry_with_who_case_rules(
    entry: Dict[str, Any],
    icd10_refs: Optional[List[Dict[str, Any]]] = None,
    ref_index: Optional[Dict[str, Any]] = None,
    enable_ba_rules: bool = True,
    age_ctx: Optional[Dict[str, Any]] = None,
    is_pregnancy: bool = False,
    sitb_number: str = "",
    enforce_sitb: bool = False,
    clinical_context: str = "",
    meta: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Run Uji Kaidah Kasus ICD-10 (highest-score lookup + age rules + SITB check + Vol.1 validation)."""
    diag_rows = entry.get("diagnosa_rows") or []
    if not diag_rows:
        return None
    try:
        from app.services.icd10 import get_icd10_service

        svc = get_icd10_service()
    except Exception:
        return None

    idx_map = ref_index if ref_index is not None else (build_icd10_ref_index(icd10_refs) if icd10_refs else None)
    exact_map = (idx_map or {}).get("exact") or {}
    is_ped_non_preg = bool(
        age_ctx and (age_ctx.get("is_child_under15") or age_ctx.get("is_neonate")) and not is_pregnancy
    )
    has_spiro_case = has_spirometri_evidence(
        meta=meta,
        clinical_context=clinical_context,
        tindakan_rows=entry.get("tindakan_rows") or [],
        sep_date_iso=str(entry.get("tgl_sep") or ""),
    )
    # Expand neurological 'X e.c. Y' (e.g. 'Hemiparese sinistra e.c ICH') into two coded rows so both are coded.
    expanded_diag_rows: List[Dict[str, Any]] = []
    expanded_any = False
    for dr in diag_rows:
        if not isinstance(dr, dict) or dr.get("sumber") == "manual":
            expanded_diag_rows.append(dr)
            continue
        pair = split_neuro_ec_pair(str(dr.get("diagnosa") or ""))
        if not pair:
            expanded_diag_rows.append(dr)
            continue
        left_txt, right_txt = pair
        expanded_any = True
        for seg_txt in (left_txt, right_txt):
            new_row = dict(dr)
            new_row["diagnosa"] = seg_txt
            new_row["icd10"] = ""
            new_row["deskripsi_icd10"] = ""
            sugg_seg = suggest_icd10_for_text(seg_txt, extra_refs=icd10_refs, use_ref_fallback=True)
            if seg_txt == right_txt and re.search(r"\b(?:cerebral\s+infarction|snh|stroke|sequel\w*)\b", seg_txt, re.I) and not re.search(r"\b(?:akut|acute|ich|ivh|sah|hemorag|perdarahan)\b", seg_txt, re.I):
                c_k, c_d = "I69.3", "Sequelae of cerebral infarction"
            elif seg_txt == right_txt and re.search(r"\bich\b", seg_txt, re.I) and re.search(r"\b(?:kronik|chronic|sequel\w*|post)\b", seg_txt, re.I):
                c_k, c_d = "I69.1", "Sequelae of intracerebral haemorrhage"
            elif seg_txt == right_txt and re.search(r"\bich\b", seg_txt, re.I):
                c_k, c_d = "I61.9", "Intracerebral haemorrhage, unspecified"
            elif sugg_seg:
                c_k = str(sugg_seg[0].get("kode") or "").strip().upper()
                c_d = str(sugg_seg[0].get("deskripsi") or "").strip()
            else:
                c_k, c_d = "", ""
            if c_k:
                ref_seg = exact_map.get(c_k) if exact_map else None
                final_d = (ref_seg or {}).get("deskripsi") or c_d
                new_row["icd10"] = c_k
                new_row["deskripsi_icd10"] = final_d
                new_row["icd10_valid_db"] = (not exact_map) or (c_k in exact_map)
                new_row["icd10_db_status"] = "exact" if new_row["icd10_valid_db"] else ""
                new_row["icd10_db_kode"] = c_k
                new_row["icd10_db_deskripsi"] = final_d
            expanded_diag_rows.append(new_row)
    if expanded_any:
        diag_rows[:] = expanded_diag_rows
    case_items: List[Dict[str, str]] = []
    case_row_indices: List[int] = []
    for row_idx, dr in enumerate(diag_rows):
        diag_txt = (dr.get("diagnosa") or "").strip()
        raw_code = (dr.get("icd10") or "").strip().upper()
        first_tok = ""
        if raw_code:
            toks = re.findall(r"[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?", raw_code)
            first_tok = toks[0] if toks else ""

        # Reject erroneous obstetric O00-O99 codes on pediatric / neonatal non-pregnant patients
        ped_obs_invalid = bool(is_ped_non_preg and first_tok and re.match(r"^O[0-9]{2}", first_tok))
        if ped_obs_invalid and diag_txt and diag_txt != "-":
            prev_tok = first_tok
            sugg_ped = suggest_icd10_for_text(diag_txt, extra_refs=icd10_refs, use_ref_fallback=True)
            chosen_ped = next(
                (s for s in sugg_ped if not re.match(r"^O[0-9]{2}", str(s.get("kode") or "").upper())),
                None,
            )
            if chosen_ped:
                p_code = str(chosen_ped["kode"]).strip().upper()
                dr["icd10"] = p_code
                dr["deskripsi_icd10"] = (exact_map.get(p_code) or {}).get("deskripsi") or chosen_ped.get("deskripsi") or ""
                dr["icd10_valid_db"] = (not exact_map) or (p_code in exact_map)
                dr["icd10_db_status"] = "exact" if dr["icd10_valid_db"] else ""
                dr["icd10_db_kode"] = p_code
                dr["icd10_db_deskripsi"] = dr["deskripsi_icd10"]
                dr["icd10_replaced_by_db"] = True
                if not dr.get("icd10_ai_awal"):
                    dr["icd10_ai_awal"] = prev_tok
                first_tok = p_code
                raw_code = p_code
            else:
                first_tok = ""
                raw_code = ""
                dr["icd10"] = ""

        # Enforce explicit facility rules for susp/observasi (Z03.0 / Z03.8), SOPT (B90.9), Echo EF > 50 (Z03.5), and PPOK without spiro (Z03.8)
        rule_override = _resolve_susp_or_sopt_override(diag_txt, first_tok or raw_code)
        if not rule_override and dr.get("sumber") != "manual" and clinical_context and is_hf_chf_adhf_diagnosa(diag_txt):
            ef_val_who = extract_echo_ef_value(clinical_context=clinical_context)
            if ef_val_who is not None and ef_val_who > 50.0:
                rule_override = ("Z03.5", "Observation for other suspected cardiovascular diseases")
        if not rule_override and dr.get("sumber") != "manual" and not has_spiro_case and is_ppok_diagnosa(diag_txt):
            rule_override = ("Z03.8", "Observation for other suspected diseases and conditions")
        if (
            not rule_override
            and dr.get("sumber") != "manual"
            and (first_tok == "I69.4" or raw_code == "I69.4")
            and not re.search(r"\b(?:ich|ivh|sah|hemorag|haemorrhag|perdarahan)\b", diag_txt, re.IGNORECASE)
        ):
            rule_override = ("I69.3", "Sequelae of cerebral infarction")
        if (
            not rule_override
            and dr.get("sumber") != "manual"
            and (first_tok == "R51" or raw_code == "R51")
            and not re.search(r"\bfacial\s+pain\b", diag_txt, re.IGNORECASE)
        ):
            rule_override = ("R51.0", "Headache, unspecified")
        if rule_override and (not exact_map or rule_override[0] in exact_map):
            target_obs_code, default_obs_desc = rule_override
            prev_tok = first_tok or raw_code
            ref_row = exact_map.get(target_obs_code) if exact_map else None
            obs_desc = (ref_row or {}).get("deskripsi") or default_obs_desc
            dr["icd10"] = target_obs_code
            dr["deskripsi_icd10"] = obs_desc
            dr["icd10_valid_db"] = True
            dr["icd10_db_status"] = "exact"
            dr["icd10_db_kode"] = target_obs_code
            dr["icd10_db_deskripsi"] = obs_desc
            if prev_tok and prev_tok != target_obs_code:
                dr["icd10_replaced_by_db"] = True
                if not dr.get("icd10_ai_awal"):
                    dr["icd10_ai_awal"] = prev_tok
            first_tok = target_obs_code

        # Strip non-obstetric 'riwayat <kondisi>' or 'Post op <kondisi>' when Z85-Z87 / Z98/Z48/Z09 was returned
        diag_l_riw = re.sub(r"\s+", " ", diag_txt.lower())
        m_riw = re.match(r"^\s*(?:riwayat|rwy\.?|rw\.?)\s+(.+)$", diag_l_riw)
        m_post = re.match(r"^\s*(?:kontrol\s+)?post[\s-]*(?:op(?:erasi)?|tindakan)\s+(.+)$", diag_l_riw)
        stripped_cond = ""
        if m_riw and (not first_tok or first_tok.startswith(("Z85", "Z86", "Z87"))) and not re.search(
            r"\b(?:abortus|iufd|sc|sectio|caesar|kehamilan|partus|melahirkan|hamil|mola|ket|ca|kanker|tumor|carcinoma|karsinoma|malignan)\b",
            diag_l_riw,
        ):
            stripped_cond = m_riw.group(1).strip()
        elif m_post and (not first_tok or first_tok.startswith(("Z98", "Z48", "Z09"))):
            stripped_cond = m_post.group(1).strip()

        if stripped_cond:
            sugg_riw = suggest_icd10_for_text(stripped_cond, extra_refs=icd10_refs, use_ref_fallback=True)
            if sugg_riw:
                target_riw_code = str(sugg_riw[0]["kode"]).strip().upper()
                prev_tok = first_tok or raw_code
                ref_row = exact_map.get(target_riw_code) if exact_map else None
                riw_desc = (ref_row or {}).get("deskripsi") or sugg_riw[0].get("deskripsi") or ""
                dr["icd10"] = target_riw_code
                dr["deskripsi_icd10"] = riw_desc
                dr["icd10_valid_db"] = (not exact_map) or (target_riw_code in exact_map)
                dr["icd10_db_status"] = "exact" if dr["icd10_valid_db"] else ""
                dr["icd10_db_kode"] = target_riw_code
                dr["icd10_db_deskripsi"] = riw_desc
                if prev_tok and prev_tok != target_riw_code:
                    dr["icd10_replaced_by_db"] = True
                    if not dr.get("icd10_ai_awal"):
                        dr["icd10_ai_awal"] = prev_tok
                first_tok = target_riw_code
                raw_code = target_riw_code

        # Enforce WHO ICD-10 age rules (bronchitis < 15y -> J20.9; neonate < 28d -> Bab XVI P00-P96)
        age_override = resolve_age_specific_icd10_override(first_tok or raw_code, diag_txt, age_ctx)
        if age_override and (not exact_map or age_override[0] in exact_map):
            target_age_code, default_age_desc = age_override
            prev_tok = first_tok or raw_code
            ref_row = exact_map.get(target_age_code) if exact_map else None
            age_desc = (ref_row or {}).get("deskripsi") or default_age_desc
            dr["icd10"] = target_age_code
            dr["deskripsi_icd10"] = age_desc
            dr["icd10_valid_db"] = True
            dr["icd10_db_status"] = "exact"
            dr["icd10_db_kode"] = target_age_code
            dr["icd10_db_deskripsi"] = age_desc
            if prev_tok and prev_tok != target_age_code:
                dr["icd10_replaced_by_db"] = True
                if not dr.get("icd10_ai_awal"):
                    dr["icd10_ai_awal"] = prev_tok
            first_tok = target_age_code
            raw_code = target_age_code

        # Enforce WHO "See site code before M40" 5th-character spine site digit (e.g. M43.1 + lumbal -> M43.16)
        site_hit = apply_dorsopathy_site_code(first_tok or raw_code, diag_txt)
        if site_hit:
            target_site_code, site_label = site_hit
            prev_tok = first_tok or raw_code
            dr["icd10"] = target_site_code
            cur_desc = str(dr.get("deskripsi_icd10") or "").strip()
            if cur_desc and site_label.lower() not in cur_desc.lower():
                dr["deskripsi_icd10"] = f"{cur_desc} ({site_label})"
            if prev_tok and prev_tok != target_site_code:
                dr["icd10_replaced_by_db"] = True
                if not dr.get("icd10_ai_awal"):
                    dr["icd10_ai_awal"] = prev_tok
            first_tok = target_site_code
            raw_code = target_site_code

        # Upgrade empty or invalid/unspecific codes with the highest-score Vol.1 candidate
        if diag_txt and diag_txt != "-" and not rule_override and not age_override:
            need_best = not first_tok
            if first_tok and dr.get("icd10_valid_db") is False:
                need_best = True
            elif first_tok:
                v_chk = svc.validate_code(first_tok)
                if v_chk.get("status") in {"KODE_TIDAK_DITEMUKAN", "KURANG_SPESIFIK"}:
                    need_best = True
            if need_best:
                best_who = _pick_highest_score_who_code(diag_txt, ref_index=idx_map)
                if best_who and best_who["kode"] != first_tok:
                    if not (is_ped_non_preg and re.match(r"^O[0-9]{2}", best_who["kode"])):
                        first_tok = best_who["kode"]
                        if not raw_code or dr.get("icd10_valid_db") is False or len(raw_code) == 3:
                            dr["icd10"] = best_who["kode"]
                            if best_who["judul"]:
                                dr["deskripsi_icd10"] = best_who["judul"]
                            dr["icd10_who_skor"] = best_who["skor"]
                            # Re-check age rules on newly picked WHO candidate
                            age_after = resolve_age_specific_icd10_override(first_tok, diag_txt, age_ctx)
                            if age_after and (not exact_map or age_after[0] in exact_map):
                                dr["icd10"] = age_after[0]
                                dr["deskripsi_icd10"] = (exact_map.get(age_after[0]) or {}).get("deskripsi") or age_after[1]
                                first_tok = age_after[0]

        if first_tok or (diag_txt and diag_txt != "-"):
            row_toks = re.findall(r"[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?", (dr.get("icd10") or "").upper())
            item_payload: Dict[str, Any] = {
                "diagnosis_text": "" if diag_txt == "-" else diag_txt,
                "code": first_tok,
            }
            if len(row_toks) > 1 and not rule_override and not age_override:
                item_payload["extra_codes"] = row_toks[1:]
            case_items.append(item_payload)
            case_row_indices.append(row_idx)

    if not case_items:
        return None

    try:
        batch_res = svc.suggest_batch(case_items, enable_ba_rules=enable_ba_rules)
    except Exception:
        return None

    applied_combos: List[Dict[str, Any]] = []
    combos = batch_res.get("saran_kode_gabungan") or []
    if combos:
        exact_map = (idx_map or {}).get("exact") or {}
        for cb in combos:
            target_code = (cb.get("kode_gabungan") or "").strip().upper()
            src_codes = {c.strip().upper() for c in (cb.get("dari_kode") or []) if c and c.strip()}
            if not target_code or len(src_codes) < 2:
                continue
            if exact_map and target_code not in exact_map and svc.validate_code(target_code).get("status") != "VALID":
                continue

            matched_indices: List[int] = []
            for r_idx, dr in enumerate(diag_rows):
                toks = re.findall(r"[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?", (dr.get("icd10") or "").upper())
                if any(t in src_codes for t in toks):
                    matched_indices.append(r_idx)
            if len(matched_indices) < 2:
                continue

            # Keep the primary target row (prefer row already carrying target_code, else first matched row)
            keep_idx = next(
                (
                    i for i in matched_indices
                    if target_code in re.findall(r"[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?", (diag_rows[i].get("icd10") or "").upper())
                ),
                matched_indices[0],
            )
            merged_diags: List[str] = []
            for i in matched_indices:
                d_txt = (diag_rows[i].get("diagnosa") or "").strip()
                if d_txt and d_txt != "-" and d_txt not in merged_diags:
                    merged_diags.append(d_txt)
            orig_codes_order = [
                re.findall(r"[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?", (diag_rows[i].get("icd10") or "").upper())[0]
                for i in matched_indices
                if re.findall(r"[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?", (diag_rows[i].get("icd10") or "").upper())
            ]
            keep_row = dict(diag_rows[keep_idx])
            keep_row["diagnosa"] = " ; ".join(merged_diags) if merged_diags else keep_row.get("diagnosa", "")
            keep_row["icd10"] = target_code
            if cb.get("judul"):
                keep_row["deskripsi_icd10"] = cb["judul"]
            keep_row["icd10_valid_db"] = True
            keep_row["icd10_db_status"] = "exact"
            keep_row["icd10_db_kode"] = target_code
            keep_row["icd10_db_deskripsi"] = cb.get("judul") or keep_row.get("deskripsi_icd10", "")
            keep_row["icd10_replaced_by_db"] = True
            keep_row["icd10_ai_awal"] = ", ".join(dict.fromkeys(orig_codes_order))

            drop_set = set(matched_indices) - {keep_idx}
            diag_rows[keep_idx] = keep_row
            diag_rows[:] = [dr for idx_r, dr in enumerate(diag_rows) if idx_r not in drop_set]
            applied_combos.append(cb)

    sitb_changed = False
    clean_sitb = (sitb_number or "").strip()
    if enforce_sitb:
        sitb_changed = apply_tb_sitb_rule(diag_rows, clean_sitb, icd10_index=idx_map)
        for dr in diag_rows:
            if not isinstance(dr, dict) or dr.get("sumber") == "manual":
                continue
            if dr.get("tb_sitb_status") == "TERDAFTAR_SITB":
                toks_tb = re.findall(r"[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?", (dr.get("icd10") or "").upper())
                if toks_tb:
                    first_tb = toks_tb[0]
                    ref_tb = exact_map.get(first_tb) if exact_map else None
                    val_tb = svc.validate_code(first_tb)
                    desc_tb = (ref_tb or {}).get("deskripsi") or val_tb.get("judul") or dr.get("deskripsi_icd10") or ""
                    if desc_tb:
                        dr["deskripsi_icd10"] = desc_tb
                    dr["icd10_valid_db"] = True
                    dr["icd10_db_status"] = "exact"
                    dr["icd10_db_kode"] = first_tb
                    dr["icd10_db_deskripsi"] = dr.get("deskripsi_icd10") or ""

    if applied_combos or sitb_changed:
        rebuilt_items = []
        case_row_indices = []
        for r_idx_rb, dr in enumerate(diag_rows):
            d_txt = (dr.get("diagnosa") or "").strip()
            toks = re.findall(r"[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?", (dr.get("icd10") or "").upper())
            if toks or (d_txt and d_txt != "-"):
                rebuilt_payload: Dict[str, Any] = {
                    "diagnosis_text": "" if d_txt == "-" else d_txt,
                    "code": toks[0] if toks else "",
                }
                if len(toks) > 1:
                    rebuilt_payload["extra_codes"] = toks[1:]
                rebuilt_items.append(rebuilt_payload)
                case_row_indices.append(r_idx_rb)
        if rebuilt_items:
            try:
                batch_res = svc.suggest_batch(rebuilt_items, enable_ba_rules=enable_ba_rules)
            except Exception:
                pass

    hasil = batch_res.get("hasil") or []
    aligned_rows = (
        [diag_rows[i] for i in case_row_indices if 0 <= i < len(diag_rows)]
        if len(case_row_indices) == len(hasil)
        else diag_rows
    )
    for dr, res_row in zip(aligned_rows, hasil):
        dr["icd10_kaidah_status"] = res_row.get("status") or ""
        alasan_str = res_row.get("alasan") or ""
        if dr.get("tb_sitb_status") == "TANPA_SITB":
            sitb_note = "Tidak ada No. SITB pada file Excel; kasus TB disesuaikan ke Z03.0."
            alasan_str = f"{sitb_note} {alasan_str}".strip() if alasan_str else sitb_note
        elif dr.get("tb_sitb_status") == "TERDAFTAR_SITB" and dr.get("no_sitb"):
            sitb_note = f"No. SITB: {dr['no_sitb']}."
            alasan_str = f"{sitb_note} {alasan_str}".strip() if alasan_str else sitb_note
        dr["icd10_kaidah_alasan"] = alasan_str

    # Never mark a diagnosis row with empty ICD-10 code as VALID.
    has_uncoded_diag = False
    for dr in diag_rows:
        if not isinstance(dr, dict):
            continue
        d_txt = str(dr.get("diagnosa") or "").strip()
        d_code = str(dr.get("icd10") or "").strip()
        if d_txt and d_txt not in {"-", "--"} and not d_code:
            has_uncoded_diag = True
            dr["icd10_kaidah_status"] = "PERLU_REVIEW"
            dr["icd10_kaidah_alasan"] = (
                "Kode ICD-10 belum terisi; jalankan ulang Auto-Koding AI atau lengkapi manual."
            )

    status_kasus_final = batch_res.get("status_kasus") or ""
    if has_uncoded_diag and (not status_kasus_final or status_kasus_final.upper() == "VALID"):
        status_kasus_final = "PERLU_REVIEW"

    return {
        "status_kasus": status_kasus_final,
        "kode_terkumpul": batch_res.get("kode_terkumpul") or [],
        "konflik_excludes": batch_res.get("konflik_excludes") or [],
        "isu_dagger_asterisk": batch_res.get("isu_dagger_asterisk") or [],
        "saran_kode_gabungan": batch_res.get("saran_kode_gabungan") or [],
        "kode_gabungan_diterapkan": applied_combos,
        "no_sitb": clean_sitb,
    }


def _is_kk005_active(db: Session, facility_id: int) -> bool:
    rule = (
        db.query(ValidationRule)
        .filter(
            ValidationRule.facility_id == facility_id,
            ValidationRule.kode_aturan == "KK-005",
        )
        .first()
    )
    return bool(rule.is_active) if rule is not None else True


def _load_eklaim_map_for_records(db: Session, facility_id: int, records: List[MedicalRecordCheck]) -> Dict[str, EklaimClaim]:
    seps = [r.no_sep for r in records if (r.no_sep or "").strip()]
    if not seps:
        return {}
    out: Dict[str, EklaimClaim] = {}
    for i in range(0, len(seps), 500):
        rows = (
            db.query(EklaimClaim)
            .filter(
                EklaimClaim.facility_id == facility_id,
                EklaimClaim.no_sep.in_(seps[i : i + 500]),
            )
            .all()
        )
        for c in rows:
            out[c.no_sep] = c
    return out


def validate_upload_batch_with_who(
    db: Session,
    facility_id: int,
    upload_batch_id: Optional[int],
    records_override: Optional[List[MedicalRecordCheck]] = None,
) -> int:
    """Validate uploaded MedicalRecordCheck rows via Uji Kaidah Kasus ICD-10 (WHO + age + SITB)."""
    if records_override is not None:
        records = records_override
    else:
        records = (
            db.query(MedicalRecordCheck)
            .filter(
                MedicalRecordCheck.facility_id == facility_id,
                MedicalRecordCheck.upload_batch_id == upload_batch_id,
            )
            .all()
        )
    if not records:
        return 0
    icd10_refs = get_cached_icd_refs(db, facility_id, "ICD10")
    icd9_refs = get_cached_icd_refs(db, facility_id, "ICD9")
    icd10_index = build_icd10_ref_index(icd10_refs) if icd10_refs else None
    ba_enabled = _is_kk005_active(db, facility_id)
    sitb_lookup = _build_facility_sitb_lookup(db, facility_id)
    eklaim_by_sep = _load_eklaim_map_for_records(db, facility_id, records)

    updated = 0
    for mr in records:
        entry = build_koding_entry(mr, icd10_refs=icd10_refs, icd9_refs=icd9_refs)
        meta_existing = mr.extracted_metadata or {}
        if not meta_existing.get("koding_manual"):
            clin_ctx = extract_supporting_clinical_text(meta_existing)
            is_preg_pre = is_pregnancy_context(mr, entry.get("diagnosa_rows"))
            age_ctx_pre = resolve_patient_age_context(
                mr,
                diagnosa_rows=entry.get("diagnosa_rows"),
                eklaim_claim=eklaim_by_sep.get(mr.no_sep),
            )
            is_ped_rehab = bool(
                is_rehab_context_text(
                    meta_existing.get("poli_pdf"),
                    *[d.get("poli") for d in (entry.get("diagnosa_rows") or []) if isinstance(d, dict)],
                )
                or age_ctx_pre.get("is_child_under15")
                or age_ctx_pre.get("is_neonate")
            )
            # Pre-split merged or semicolon-separated non-manual diagnosis rows so each diagnosis
            # is looked up by its own lead term and validated individually.
            rebuilt_pre_diags: List[Dict[str, Any]] = []
            seen_pre_diag_keys = set()
            for dr in entry.get("diagnosa_rows") or []:
                if not isinstance(dr, dict):
                    continue
                if dr.get("sumber") == "manual":
                    rebuilt_pre_diags.append(dr)
                    continue
                raw_diag_txt = str(dr.get("diagnosa") or "").strip()
                cur_code = str(dr.get("icd10") or "").strip()
                cu_pre = re.sub(r"[†*+]", "", cur_code.upper())
                has_dual_pre = any(m in cur_code for m in ("†", "*", "+"))
                row_poli_pre = str(dr.get("poli") or "").strip()
                row_is_ped_rehab = (
                    bool(
                        is_rehab_context_text(row_poli_pre)
                        or age_ctx_pre.get("is_child_under15")
                        or age_ctx_pre.get("is_neonate")
                    )
                    if row_poli_pre and row_poli_pre != "-"
                    else is_ped_rehab
                )
                _, pre_segs = _split_diagnosis_segments(raw_diag_txt)
                # Drop pure header noise segments (e.g. "Diagnosa Primer (ICD10):") when real clinical segments exist
                clean_pre_segs = [
                    s for s in pre_segs
                    if not re.match(r"^(?:diagnosa\s+(?:primer|sekunder|utama|tambahan)\s*(?:\(icd\s*10\))?\s*:?)$", s, re.IGNORECASE)
                ]
                if clean_pre_segs:
                    pre_segs = clean_pre_segs
                is_false_ph_combo = cu_pre in {"I11", "I11.0"} and bool(
                    re.search(r"\b(?:hipertensi\s+pulmonal|pulmonary\s+hypertension|ph\s+severe)\b", raw_diag_txt, re.IGNORECASE)
                )
                is_valid_who_combo = (
                    cu_pre in (_WHO_COMBINATION_CODES | {"I11", "J45.0"})
                    and "," not in cur_code
                    and not is_false_ph_combo
                )
                if (
                    len(pre_segs) >= 2
                    and not has_dual_pre
                    and not is_valid_who_combo
                ):
                    for seg_p in pre_segs:
                        seg_row = {
                            "poli": dr.get("poli") or "-",
                            "diagnosa": seg_p,
                            "icd10": "",
                            "deskripsi_icd10": "",
                            "sumber": dr.get("sumber") or "aturan_split_leadterm",
                        }
                        resolved_seg = _resolve_single_segment_icd10(
                            seg_p,
                            icd10_refs=icd10_refs,
                            is_rehab_or_pediatric=row_is_ped_rehab,
                            clinical_context=clin_ctx,
                        )
                        if resolved_seg and resolved_seg[0]:
                            rec_s = reconcile_icd10_with_db(
                                resolved_seg[0],
                                seg_p,
                                resolved_seg[1],
                                icd10_refs,
                                ref_index=icd10_index,
                                is_pregnancy=is_preg_pre,
                                clinical_context=clin_ctx,
                                is_pediatric_or_rehab=row_is_ped_rehab,
                            )
                            seg_row["icd10"] = rec_s["kode"] or resolved_seg[0]
                            seg_row["deskripsi_icd10"] = rec_s["deskripsi"] or resolved_seg[1]
                            seg_row["icd10_valid_db"] = rec_s["valid"]
                            seg_row["icd10_db_status"] = rec_s["status"]
                            seg_row["icd10_db_kode"] = rec_s["db_kode"]
                            seg_row["icd10_db_deskripsi"] = rec_s["db_deskripsi"]
                            seg_row["icd10_db_is_im"] = rec_s["is_im"]
                        dk = (
                            str(seg_row.get("poli") or "").strip().lower(),
                            seg_p.lower(),
                            str(seg_row.get("icd10") or "").strip().upper(),
                        )
                        if dk not in seen_pre_diag_keys:
                            seen_pre_diag_keys.add(dk)
                            rebuilt_pre_diags.append(seg_row)
                    continue
                # Collapse legacy comma-separated multi-codes on a single-diagnosis row (e.g. "Z03.3, Z03.8" or "J46, J45.9")
                if not has_dual_pre and "," in cur_code and len(re.findall(r"[A-TV-Z][0-9]{2}", cur_code.upper())) >= 2:
                    m_lead_c = re.match(r"^\s*([A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?)\b", raw_diag_txt.upper())
                    cand_single = m_lead_c.group(1) if m_lead_c else ""
                    cand_desc = str(dr.get("deskripsi_icd10") or "")
                    if not cand_single:
                        res_single = _resolve_single_segment_icd10(
                            raw_diag_txt,
                            icd10_refs=icd10_refs,
                            is_rehab_or_pediatric=row_is_ped_rehab,
                            clinical_context=clin_ctx,
                        )
                        if res_single and res_single[0]:
                            cand_single, cand_desc = res_single[0], res_single[1]
                        else:
                            cand_single = re.findall(r"[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?", cur_code.upper())[0]
                    if cand_single:
                        rec_c = reconcile_icd10_with_db(
                            cand_single,
                            raw_diag_txt,
                            cand_desc,
                            icd10_refs,
                            ref_index=icd10_index,
                            is_pregnancy=is_preg_pre,
                            clinical_context=clin_ctx,
                            is_pediatric_or_rehab=row_is_ped_rehab,
                        )
                        dr = dict(dr)
                        dr["icd10"] = rec_c["kode"] or cand_single
                        if rec_c["deskripsi"]:
                            dr["deskripsi_icd10"] = rec_c["deskripsi"]
                        dr["icd10_valid_db"] = rec_c["valid"]
                        dr["icd10_db_status"] = rec_c["status"]
                        dr["icd10_db_kode"] = rec_c["db_kode"]
                        dr["icd10_db_deskripsi"] = rec_c["db_deskripsi"]
                        dr["icd10_db_is_im"] = rec_c["is_im"]
                        cur_code = dr["icd10"]
                if (not cur_code or _needs_dagger_asterisk_upgrade(raw_diag_txt, cur_code, "ICD10")) and raw_diag_txt and raw_diag_txt != "-":
                    resolved_empty = _resolve_single_segment_icd10(
                        raw_diag_txt,
                        icd10_refs=icd10_refs,
                        is_rehab_or_pediatric=row_is_ped_rehab,
                        clinical_context=clin_ctx,
                    )
                    if resolved_empty and resolved_empty[0]:
                        rec_e = reconcile_icd10_with_db(
                            resolved_empty[0],
                            raw_diag_txt,
                            resolved_empty[1],
                            icd10_refs,
                            ref_index=icd10_index,
                            is_pregnancy=is_preg_pre,
                            clinical_context=clin_ctx,
                            is_pediatric_or_rehab=row_is_ped_rehab,
                        )
                        dr = dict(dr)
                        dr["icd10"] = rec_e["kode"] or resolved_empty[0]
                        dr["deskripsi_icd10"] = rec_e["deskripsi"] or resolved_empty[1]
                        dr["icd10_valid_db"] = rec_e["valid"]
                        dr["icd10_db_status"] = rec_e["status"]
                        dr["icd10_db_kode"] = rec_e["db_kode"]
                        dr["icd10_db_deskripsi"] = rec_e["db_deskripsi"]
                        dr["icd10_db_is_im"] = rec_e["is_im"]
                        cur_code = dr["icd10"]
                dk = (
                    str(dr.get("poli") or "").strip().lower(),
                    raw_diag_txt.lower(),
                    cur_code.upper(),
                )
                if dk not in seen_pre_diag_keys:
                    seen_pre_diag_keys.add(dk)
                    rebuilt_pre_diags.append(dr)
            entry["diagnosa_rows"] = rebuilt_pre_diags

            for dr in entry.get("diagnosa_rows") or []:
                if not isinstance(dr, dict) or dr.get("sumber") == "manual":
                    continue
                cur_code = str(dr.get("icd10") or "").strip()
                if cur_code and _is_us_icd10_cm_code(cur_code, "ICD10"):
                    rec = reconcile_icd10_with_db(
                        cur_code,
                        str(dr.get("diagnosa") or ""),
                        str(dr.get("deskripsi_icd10") or ""),
                        icd10_refs,
                        ref_index=icd10_index,
                        is_pregnancy=is_preg_pre,
                        clinical_context=clin_ctx,
                        is_pediatric_or_rehab=is_ped_rehab,
                    )
                    if rec["kode"]:
                        dr["icd10"] = rec["kode"]
                        if rec["deskripsi"]:
                            dr["deskripsi_icd10"] = rec["deskripsi"]
                        dr["icd10_valid_db"] = rec["valid"]
                        dr["icd10_db_status"] = rec["status"]
                        dr["icd10_db_kode"] = rec["db_kode"]
                        dr["icd10_db_deskripsi"] = rec["db_deskripsi"]
                        dr["icd10_db_is_im"] = rec["is_im"]
                        if rec["replaced"]:
                            dr["icd10_replaced_by_db"] = True
                            dr["icd10_ai_awal"] = rec["ai_awal"]
        age_ctx = resolve_patient_age_context(
            mr,
            diagnosa_rows=entry.get("diagnosa_rows"),
            eklaim_claim=eklaim_by_sep.get(mr.no_sep),
        )
        is_preg = is_pregnancy_context(mr, entry.get("diagnosa_rows"))
        sitb_num = _resolve_patient_sitb(mr, sitb_lookup=sitb_lookup)
        kaidah_summary = validate_entry_with_who_case_rules(
            entry,
            icd10_refs=icd10_refs,
            ref_index=icd10_index,
            enable_ba_rules=ba_enabled,
            age_ctx=age_ctx,
            is_pregnancy=is_preg,
            sitb_number=sitb_num,
            enforce_sitb=True,
            clinical_context=extract_supporting_clinical_text(meta_existing),
            meta=meta_existing,
        )
        tind_validated, _, _ = validate_doctor_icd9_rows(
            entry.get("tindakan_rows") or [],
            icd9_refs=icd9_refs,
            is_pregnancy=is_preg,
            fill_missing=False,
        )
        entry["tindakan_rows"] = tind_validated
        kaidah_icd9_summary = None
        try:
            from app.services.icd9 import get_icd9_service

            tind_codes: List[str] = []
            for r in tind_validated:
                if not isinstance(r, dict):
                    continue
                raw_c9 = str(r.get("icd9") or "").strip()
                if not raw_c9:
                    continue
                toks9 = re.findall(r"[0-9]{2}(?:\.[0-9]{1,2})?", raw_c9)
                tind_codes.extend(toks9 if toks9 else [raw_c9])
            if tind_codes:
                kaidah_icd9_summary = get_icd9_service().validate_case(
                    tind_codes,
                    is_pregnancy=is_preg,
                )
        except Exception:
            kaidah_icd9_summary = None
        if not kaidah_summary and not tind_validated:
            continue
        meta = dict(mr.extracted_metadata or {})
        meta["matched_no_sitb"] = sitb_num
        meta["koding_override"] = {
            "diagnosa_rows": entry.get("diagnosa_rows") or [],
            "tindakan_rows": tind_validated,
            "kaidah_kasus_icd10": kaidah_summary,
            "kaidah_kasus_icd9": kaidah_icd9_summary,
        }
        mr.extracted_metadata = meta
        flag_modified(mr, "extracted_metadata")
        updated += 1
    if updated:
        db.commit()
    return updated


def sync_sitb_to_medical_records(db: Session, facility_id: int) -> int:
    """Match uploaded SitbRecord rows to MedicalRecordCheck SEPs and re-run TB/SITB validation."""
    records = (
        db.query(MedicalRecordCheck)
        .filter(MedicalRecordCheck.facility_id == facility_id)
        .all()
    )
    if not records:
        return 0
    sitb_lookup = _build_facility_sitb_lookup(db, facility_id)
    matched_count = 0
    for mr in records:
        sitb_num = _resolve_patient_sitb(mr, sitb_lookup=sitb_lookup)
        meta = dict(mr.extracted_metadata or {})
        if sitb_num:
            matched_count += 1
        if str(meta.get("matched_no_sitb") or "") != sitb_num:
            meta["matched_no_sitb"] = sitb_num
            mr.extracted_metadata = meta
            flag_modified(mr, "extracted_metadata")
    db.flush()
    validate_upload_batch_with_who(db, facility_id=facility_id, upload_batch_id=None, records_override=records)
    return matched_count


def run_ai_batch_coding(
    db: Session,
    facility_id: int,
    periode: Optional[str] = None,
    tanggal_awal: Optional[str] = None,
    tanggal_akhir: Optional[str] = None,
    check_id: Optional[int] = None,
    check_ids: Optional[List[int]] = None,
    upload_batch_id: Optional[int] = None,
    overwrite_existing: bool = False,
    target_system: str = "ALL",
    progress_callback: Optional[Callable[[int, int, int, str], None]] = None,
) -> Dict[str, Any]:
    if not settings.AI_API_KEY:
        raise ValueError("AI_API_KEY belum dikonfigurasi pada server.")

    sys_filter = (target_system or "ALL").strip().upper()
    if sys_filter not in {"ALL", "ICD10", "ICD9"}:
        sys_filter = "ALL"

    q = db.query(MedicalRecordCheck).filter(
        MedicalRecordCheck.facility_id == facility_id
    )
    if check_id is not None:
        q = q.filter(MedicalRecordCheck.id == check_id)
    elif upload_batch_id is not None:
        q = q.filter(MedicalRecordCheck.upload_batch_id == upload_batch_id)
    elif check_ids is not None:
        if not check_ids:
            return {
                "patients_scanned": 0,
                "patients_updated": 0,
                "icd10_filled": 0,
                "icd9_filled": 0,
                "diagnosa_split": 0,
                "tindakan_split": 0,
                "db_validated": 0,
                "db_replaced": 0,
                "db_unmatched": 0,
                "db_icd10_total": 0,
                "unique_terms_sent": 0,
                "cache_hits": 0,
                "tokens_used": 0,
            }
        q = q.filter(MedicalRecordCheck.id.in_(check_ids))
    elif periode and not (tanggal_awal or tanggal_akhir):
        q = q.filter(MedicalRecordCheck.periode == _normalize_periode_filter(periode))

    records = q.order_by(MedicalRecordCheck.id.desc()).limit(5000).all()
    if (tanggal_awal or tanggal_akhir) and check_id is None and check_ids is None and upload_batch_id is None:
        date_map = resolve_mr_dates(db, facility_id, records)
        records = filter_mr_by_date_range(records, date_map, tanggal_awal, tanggal_akhir)

    icd10_refs = get_cached_icd_refs(db, facility_id, "ICD10")
    icd9_refs = get_cached_icd_refs(db, facility_id, "ICD9")
    icd10_index = build_icd10_ref_index(icd10_refs) if icd10_refs else None

    existing_cache_rows = (
        db.query(AiCodingCache)
        .filter(AiCodingCache.facility_id == facility_id)
        .all()
    )
    raw_cache_map: Dict[str, Tuple[str, str]] = {
        row.teks_kunci: (row.kode, row.deskripsi or "")
        for row in existing_cache_rows
    }
    cache_obj_map: Dict[str, AiCodingCache] = {
        row.teks_kunci: row for row in existing_cache_rows
    }

    pending_slots: List[Tuple[MedicalRecordCheck, Dict[str, Any], str, int, str, str, str, str]] = []
    # Tuple: (mr, entry, row_kind, row_idx, sistem, teks, poli, key)
    unique_uncached: Dict[str, Dict[str, Any]] = {}
    uncached_ped_rehab: Dict[str, bool] = {}
    uncached_preg: Dict[str, bool] = {}
    uncached_clinical: Dict[str, str] = {}
    cache_hits = 0
    mr_preg_map: Dict[int, bool] = {}
    mr_age_map: Dict[int, Dict[str, Any]] = {}
    mr_sitb_map: Dict[int, str] = {}
    mr_clinical_map: Dict[int, str] = {}
    mr_ped_rehab_map: Dict[int, bool] = {}
    sitb_lookup = _build_facility_sitb_lookup(db, facility_id)
    eklaim_by_sep = _load_eklaim_map_for_records(db, facility_id, records)

    def _enqueue_uncached(
        key_str: str,
        sistem_str: str,
        teks_str: str,
        poli_str: str,
        is_preg: bool,
        age_ctx: Optional[Dict[str, Any]] = None,
        is_rehab: bool = False,
        clinical_str: str = "",
    ) -> None:
        if key_str in unique_uncached:
            return
        refs_pool = icd10_refs if sistem_str == "ICD10" else icd9_refs
        is_ped_or_rehab = bool(
            is_rehab or (age_ctx and (age_ctx.get("is_child_under15") or age_ctx.get("is_neonate")))
        )
        uncached_ped_rehab[key_str] = is_ped_or_rehab
        uncached_preg[key_str] = bool(is_preg)
        uncached_clinical[key_str] = clinical_str or ""
        ref_hints: List[Dict[str, Any]] = []
        analisis_segmen: List[Dict[str, Any]] = []
        effective_teks = teks_str

        if sistem_str == "ICD10":
            # Stage 1: Pre-split merged diagnoses (e.g. 'GDDDS' -> 'GDD ; DS', ['GDD', 'DS'])
            pre_split_text, segs = _split_diagnosis_segments(teks_str)
            effective_teks = pre_split_text or teks_str
            target_segs = segs or [effective_teks]
            seen_h: set = set()
            who_svc = None
            try:
                from app.services.icd10 import get_icd10_service

                who_svc = get_icd10_service()
            except Exception:
                who_svc = None

            # Stage 2: Normalize & extract Lead Term + Vol.1/IM candidates PER split segment
            for seg in target_segs:
                seg_norm = normalize_clinical_diagnosis_text(
                    seg,
                    include_dental_expand=True,
                    is_rehab_or_pediatric=is_ped_or_rehab,
                ) or seg
                seg_info: Dict[str, Any] = {"segmen": seg}
                if seg_norm.lower() != seg.lower():
                    seg_info["ekspansi"] = seg_norm

                loc_hits = suggest_icd10_for_text(
                    seg,
                    extra_refs=None,
                    use_ref_fallback=False,
                    clinical_context=clinical_str,
                )
                if not loc_hits and seg_norm.lower() != seg.lower():
                    loc_hits = suggest_icd10_for_text(
                        seg_norm,
                        extra_refs=None,
                        use_ref_fallback=False,
                        clinical_context=clinical_str,
                    )
                for lh in loc_hits[:2]:
                    k_loc = (lh.get("kode") or "").strip()
                    if lh.get("is_im") and k_loc.upper().startswith(("A15", "A16", "A17", "A18", "A19")):
                        continue
                    if k_loc and k_loc not in seen_h:
                        seen_h.add(k_loc)
                        ref_hints.append({
                            "kode": k_loc,
                            "deskripsi": f"[{seg}] {lh.get('deskripsi') or ''}".strip(),
                            "is_im": bool(lh.get("is_im")),
                        })

                who_kode = ""
                who_judul = ""
                if who_svc is not None:
                    try:
                        who_sug = who_svc.suggest_code(seg_norm)
                        ekst = who_sug.get("ekstraksi") or {}
                        lead_t = (ekst.get("lead_term") or "").strip()
                        if lead_t:
                            seg_info["lead_term"] = lead_t
                        mods = [str(m).strip() for m in (ekst.get("modifiers") or []) if str(m).strip()][:4]
                        if mods:
                            seg_info["modifiers"] = mods
                        who_kode = (who_sug.get("kode_otomatis") or "").strip()
                        who_judul = (who_sug.get("judul_kode") or "").strip()
                        top_alts = sorted(
                            who_sug.get("alternatif") or [],
                            key=lambda a: (float(a.get("skor") or 0.0), 0 if a.get("is_im") else 1),
                            reverse=True,
                        )[:2]
                        for alt in top_alts:
                            k_alt = (alt.get("kode") or "").strip()
                            if alt.get("is_im") and k_alt.upper().startswith(("A15", "A16", "A17", "A18", "A19")):
                                continue
                            if k_alt and k_alt not in seen_h and float(alt.get("skor") or 0.0) >= 0.7:
                                seen_h.add(k_alt)
                                ref_hints.append({
                                    "kode": k_alt,
                                    "deskripsi": f"[{seg}] {alt.get('judul') or ''} (leadterm: {lead_t or '-'}, skor {float(alt.get('skor') or 0.0):.2f})".strip(),
                                    "is_im": bool(alt.get("is_im")),
                                })
                    except Exception:
                        pass

                if refs_pool and not loc_hits:
                    seg_refs = suggest_from_icd_refs(seg_norm, refs_pool, limit=2)
                    for rh in seg_refs:
                        k_rh = (rh.get("kode") or "").strip()
                        if rh.get("is_im") and k_rh.upper().startswith(("A15", "A16", "A17", "A18", "A19")):
                            continue
                        if k_rh and k_rh not in seen_h:
                            seen_h.add(k_rh)
                            ref_hints.append({
                                "kode": k_rh,
                                "deskripsi": f"[{seg}] {rh.get('deskripsi') or ''}".strip(),
                                "is_im": bool(rh.get("is_im")),
                            })

                best_k = (loc_hits[0]["kode"] if loc_hits else "") or who_kode
                best_d = (loc_hits[0].get("deskripsi") if loc_hits else "") or who_judul
                if best_k:
                    seg_info["kandidat_vol1"] = f"{best_k} - {best_d}".strip(" -")
                analisis_segmen.append(seg_info)
            ref_hints = ref_hints[:5]
        elif sistem_str == "ICD9":
            ref_hints = suggest_from_icd_refs(teks_str, refs_pool, limit=2) if refs_pool else []
            try:
                from app.services.icd9 import get_icd9_service

                icd9_sug = get_icd9_service().suggest_code(teks_str)
                lead_t = ((icd9_sug.get("ekstraksi") or {}).get("lead_term") or "").strip()
                top_cands = sorted(
                    icd9_sug.get("alternatif") or [],
                    key=lambda a: float(a.get("skor") or 0.0),
                    reverse=True,
                )[:2]
                seen_h = {h["kode"] for h in ref_hints}
                for cand in top_cands:
                    k_cand = (cand.get("kode") or "").strip()
                    if k_cand and k_cand not in seen_h and float(cand.get("skor") or 0.0) >= 0.65:
                        seen_h.add(k_cand)
                        ref_hints.append({
                            "kode": k_cand,
                            "deskripsi": f"{cand.get('judul') or ''} (leadterm: {lead_t or '-'}, skor {float(cand.get('skor') or 0.0):.2f})".strip(),
                            "is_im": False,
                        })
            except Exception:
                pass
        item_dict: Dict[str, Any] = {
            "idx": len(unique_uncached),
            "key": key_str,
            "sistem": sistem_str,
            "teks": effective_teks,
            "poli": poli_str,
        }
        konteks_parts: List[str] = []
        if is_preg:
            konteks_parts.append(
                "Pasien hamil/obstetri: penyakit penyerta WAJIB pakai kode Bab XV "
                "(O99.0 + D64.9 anemia, O99.2 + E66.9 obesitas, O23.5 + N76.0 vaginitis, "
                "O24.x DM, O36.6 BMK, O36.5 KMK, USG=88.78)"
            )
        if age_ctx and age_ctx.get("is_neonate"):
            konteks_parts.append(
                "Bayi/Neonatus usia <28 hari: WAJIB pakai kode Bab XVI Perinatal (P00-P96), "
                "mis. sepsis=P36.9, pneumonia=P23.9, ikterus=P59.9, kejang=P90, demam=P81.9, "
                "muntah=P92.0, diare non-infeksi=P78.3, sesak/RDS=P22.9, bronkitis=J20.9."
            )
        elif age_ctx and age_ctx.get("is_child_under15"):
            konteks_parts.append(
                "Pasien anak (<15 tahun / Poli Anak): bronkitis non-kronis = J20.9 (BUKAN J40); "
                "JANGAN pakai kode obstetri O00-O99."
            )
        if is_rehab:
            konteks_parts.append(
                "Rehab Medik/KFR: ASD = Autism Spectrum Disorder (F84.0), BUKAN atrial septal defect/Q21.1; "
                "ID = Intellectual Disability / Mental Retardation (F71.1); "
                "GDD = Global Developmental Delay (F88); DS = Down Syndrome (Q90.9); "
                "GBE = Gangguan Bahasa Ekspresif (F80.1), BUKAN gastroenteritis/A09.0. "
                "Tindakan ICD-9 hanya dari teks kolom Tindakan Pengkajian Harian Pasien Rawat Jalan; "
                "jika dokter menuliskan kode ICD-9-CM eksplisit (mis. '(93.83)'), kode itulah yang "
                "dipakai apa adanya; jangan menambah tindakan dari Rincian Biaya atau Penunjang."
            )
        if konteks_parts:
            item_dict["konteks"] = " ".join(konteks_parts)
        # Strict doctor-diagnosis fidelity: do NOT pass S/O/P bukti_klinis to AI so AI never
        # guesses unstated anatomical sites or modifies the doctor's written diagnosis.
        if sistem_str == "ICD10" and analisis_segmen:
            item_dict["analisis_segmen"] = analisis_segmen
        if ref_hints:
            item_dict["referensi_cm_im"] = [
                {
                    "kode": rh["kode"],
                    "deskripsi": rh["deskripsi"],
                    **({"im": True} if rh.get("is_im") else {}),
                }
                for rh in ref_hints
            ]
        unique_uncached[key_str] = item_dict

    mr_entries: List[Tuple[MedicalRecordCheck, Dict[str, Any]]] = []
    rehab_icd9_validate_mr_ids: set = set()
    for mr in records:
        entry = build_koding_entry(mr, icd10_refs=icd10_refs, icd9_refs=icd9_refs)
        is_konsul_mr = bool(entry.get("is_konsul"))
        sep_is_preg = is_pregnancy_context(mr, entry.get("diagnosa_rows"))
        age_ctx = resolve_patient_age_context(
            mr,
            diagnosa_rows=entry.get("diagnosa_rows"),
            eklaim_claim=eklaim_by_sep.get(mr.no_sep),
        )
        mr_meta = mr.extracted_metadata or {}
        sep_is_rehab = is_rehab_context_text(
            mr_meta.get("poli_pdf"),
            *[d.get("poli") for d in (entry.get("diagnosa_rows") or []) if isinstance(d, dict)],
            *[t.get("poli") for t in (entry.get("tindakan_rows") or []) if isinstance(t, dict)],
        )
        def _konsul_row_needs_split_or_fix(d_row: Dict[str, Any]) -> bool:
            dg_k = str(d_row.get("diagnosa") or "").strip()
            cd_k = str(d_row.get("icd10") or "").strip()
            if not dg_k or dg_k == "-":
                return False
            if not cd_k:
                return True
            if _is_cross_chapter_collision_code(dg_k, cd_k):
                return True
            has_dual_k = any(m in cd_k for m in ("†", "*", "+"))
            cu_k = re.sub(r"[†*+]", "", cd_k.upper())
            if not has_dual_k and "," in cd_k and len(re.findall(r"[A-TV-Z][0-9]{2}", cd_k.upper())) >= 2:
                return True
            if not has_dual_k and cu_k not in (_WHO_COMBINATION_CODES | {"I11", "J45.0"}):
                _, segs_k = _split_diagnosis_segments(dg_k)
                if len(segs_k) >= 2:
                    return True
            if d_row.get("sumber") != "ai" and _is_merged_or_unsplit_text(dg_k, sistem="ICD10"):
                return True
            return False

        # For Konsul SEPs, only run AI Split+LeadTerm on uncoded, merged/multi-code, dagger-missing,
        # or known cross-chapter collision rows (never overwrite already-coded clean Konsul rows).
        if is_konsul_mr:
            has_konsul_gap = any(
                isinstance(d, dict) and _konsul_row_needs_split_or_fix(d)
                for d in (entry.get("diagnosa_rows") or [])
            )
            if not has_konsul_gap:
                continue
        mr_entries.append((mr, entry))
        mr_preg_map[mr.id] = sep_is_preg
        mr_age_map[mr.id] = age_ctx
        mr_sitb_map[mr.id] = _resolve_patient_sitb(mr, sitb_lookup=sitb_lookup)
        clinical_ctx_txt = extract_supporting_clinical_text(mr_meta)
        mr_clinical_map[mr.id] = clinical_ctx_txt
        mr_ped_rehab_map[mr.id] = bool(sep_is_rehab or age_ctx.get("is_child_under15") or age_ctx.get("is_neonate"))

        def _row_base_ctx_tag(row_rehab: bool) -> str:
            parts: List[str] = []
            if sep_is_preg:
                parts.append("obstetri")
            if age_ctx.get("is_neonate"):
                parts.append("neonatus")
            elif age_ctx.get("is_child_under15"):
                parts.append("anak")
            if row_rehab:
                parts.append("rehab")
            return "|".join(parts)

        def _clinical_trigger_tag(diag_txt: str, clin_txt: str, row_poli: str = "") -> str:
            # Strict diagnosis-only fidelity: never infer site/severity/IM triggers from S/O/P.
            # Keep only Echo EF > 50% (HF/CHF/ADHF) and Spirometri (PPOK/COPD) verification markers.
            if is_ppok_diagnosa(diag_txt):
                return "spiro" if has_spirometri_evidence(clinical_context=clin_txt, diag_text=diag_txt) else "nospiro"
            if not clin_txt:
                return ""
            if is_hf_chf_adhf_diagnosa(diag_txt):
                ef_tag_val = extract_echo_ef_value(clinical_context=clin_txt)
                if ef_tag_val is not None:
                    return "ef_gt50" if ef_tag_val > 50.0 else "ef_le50"
            return ""

        active_targets = (
            (("diagnosa_rows", "ICD10", "diagnosa", "icd10"),)
            if sys_filter == "ICD10"
            else (
                (("tindakan_rows", "ICD9", "tindakan", "icd9"),)
                if sys_filter == "ICD9"
                else (
                    ("diagnosa_rows", "ICD10", "diagnosa", "icd10"),
                    ("tindakan_rows", "ICD9", "tindakan", "icd9"),
                )
            )
        )
        for list_name, sistem, text_field, code_field in active_targets:
            if is_konsul_mr and sistem == "ICD9":
                continue
            for idx, row in enumerate(entry.get(list_name) or []):
                teks = (row.get(text_field) or "").strip()
                existing_code = (row.get(code_field) or "").strip()
                poli_val = (row.get("poli") or "").strip()
                row_is_rehab = is_rehab_context_text(poli_val) if poli_val else sep_is_rehab
                is_merged = _is_merged_or_unsplit_text(teks, sistem=sistem) and row.get("sumber") != "ai"
                needs_upgrade = _needs_row_upgrade(teks, existing_code, sistem, sep_is_preg, age_ctx=age_ctx, is_rehab=row_is_rehab)
                invalid_db = (sistem == "ICD10" and row.get("icd10_valid_db") is False) or (
                    sistem == "ICD9" and row.get("icd9_valid_db") is False
                )
                is_collision = sistem == "ICD10" and _is_cross_chapter_collision_code(teks, existing_code)
                is_konsul_fix = sistem == "ICD10" and is_konsul_mr and _konsul_row_needs_split_or_fix(row)
                if is_konsul_mr and existing_code and not is_merged and not is_collision and not is_konsul_fix:
                    continue
                if not teks or teks == "-":
                    continue
                if sistem == "ICD10" and is_numbering_noise_text(teks):
                    continue
                if sistem == "ICD9" and is_vital_signs_tindakan_text(teks):
                    continue
                # Rehab Medik & explicit doctor ICD-9 codes never use AI: validate directly against icd9.db.
                # On mixed Rehab + non-Rehab SEPs (e.g. Rehab + Mata/THT), still allow AI ICD-9 for
                # non-Rehab specialty procedures so Ophthalmology/ENT procedures get coded accurately!
                is_non_rehab_proc = _is_non_rehab_specialty_procedure(teks)
                if sistem == "ICD9" and (
                    (row.get("sumber") == "teks_dokter" and existing_code)
                    or (
                        not is_non_rehab_proc
                        and (
                            row_is_rehab
                            or "(rehab medik)" in teks.lower()
                            or (sep_is_rehab and not poli_val)
                        )
                    )
                ):
                    rehab_icd9_validate_mr_ids.add(mr.id)
                    continue
                if existing_code and not overwrite_existing and not is_merged and not needs_upgrade and not invalid_db:
                    continue
                teks_for_ai = (split_merged_diagnosa(teks) or teks).strip() if sistem == "ICD10" else teks
                trig_tag = _clinical_trigger_tag(teks_for_ai, clinical_ctx_txt, row_poli=poli_val) if sistem == "ICD10" else ""
                ctx_tag = "|".join(p for p in (_row_base_ctx_tag(row_is_rehab), trig_tag) if p)
                key = _normalize_term_key(sistem, teks_for_ai, context_tag=ctx_tag)
                pending_slots.append((mr, entry, list_name, idx, sistem, teks_for_ai, poli_val, key))
                cached_pair = raw_cache_map.get(key)
                stale_cache = False
                if cached_pair:
                    c_kode_raw, c_desc_raw = cached_pair[0] or "", cached_pair[1] or ""
                    if c_desc_raw.startswith(_SPLIT_CACHE_PREFIX):
                        dec_cached = _decode_cache_payload(c_kode_raw, c_desc_raw, teks_for_ai)
                        for dc in dec_cached:
                            dc_nama = str(dc.get("nama") or "")
                            dc_kode = str(dc.get("kode") or "")
                            if _needs_row_upgrade(
                                dc_nama, dc_kode, sistem, sep_is_preg, age_ctx=age_ctx, is_rehab=row_is_rehab
                            ):
                                stale_cache = True
                                break
                            if sistem == "ICD10":
                                if "," in dc_kode and "†" not in dc_kode and "*" not in dc_kode:
                                    stale_cache = True
                                    break
                                _, dc_segs = _split_diagnosis_segments(dc_nama)
                                dc_raw_cnt = len([s for s in re.split(r"\s*;\s*|\n+", dc_nama.strip()) if s.strip()])
                                if len(dc_segs) > dc_raw_cnt:
                                    stale_cache = True
                                    break
                    else:
                        stale_cache = _needs_row_upgrade(
                            teks_for_ai, c_kode_raw, sistem, sep_is_preg, age_ctx=age_ctx, is_rehab=row_is_rehab
                        )
                        if not stale_cache and sistem == "ICD10":
                            # Invalidate legacy unsplit comma-separated multi-code cache entries (e.g. "E11.9, I10" without __SPLIT__:)
                            if "," in c_kode_raw and "†" not in c_kode_raw and "*" not in c_kode_raw:
                                stale_cache = True
                if cached_pair and not overwrite_existing and not stale_cache:
                    cache_hits += 1
                elif cached_pair and overwrite_existing:
                    # Only reuse cache on overwrite if not forced to re-split or upgrade dagger/Chapter XV
                    _, desc_c = cached_pair
                    if (not is_merged or desc_c.startswith(_SPLIT_CACHE_PREFIX)) and not stale_cache:
                        cache_hits += 1
                    else:
                        _enqueue_uncached(
                            key, sistem, teks_for_ai, poli_val, sep_is_preg,
                            age_ctx=age_ctx, is_rehab=row_is_rehab, clinical_str=clinical_ctx_txt,
                        )
                else:
                    _enqueue_uncached(
                        key, sistem, teks_for_ai, poli_val, sep_is_preg,
                        age_ctx=age_ctx, is_rehab=row_is_rehab, clinical_str=clinical_ctx_txt,
                    )

    uncached_list = list(unique_uncached.values())
    tokens_used = 0
    # Batch complex merged diagnoses in groups of up to 8 and standard items in groups of up to 18
    # (respecting smaller explicit AI_BATCH_SIZE overrides in tests), running chunks concurrently.
    chunks: List[List[Dict[str, Any]]] = []
    cur_complex: List[Dict[str, Any]] = []
    cur_normal: List[Dict[str, Any]] = []
    cfg_batch = max(4, int(settings.AI_BATCH_SIZE or 12))
    complex_batch = 4 if cfg_batch <= 4 else min(8, cfg_batch)
    max_batch = cfg_batch if cfg_batch <= 4 else min(18, cfg_batch + 6)
    for it in uncached_list:
        is_complex = _is_merged_or_unsplit_text(it["teks"], sistem=it["sistem"]) or len(it["teks"]) > 150
        if is_complex:
            cur_complex.append(it)
            if len(cur_complex) >= complex_batch:
                chunks.append(cur_complex)
                cur_complex = []
        else:
            cur_normal.append(it)
            if len(cur_normal) >= max_batch:
                chunks.append(cur_normal)
                cur_normal = []
    if cur_complex:
        chunks.append(cur_complex)
    if cur_normal:
        chunks.append(cur_normal)

    chunk_results: List[Tuple[List[Dict[str, Any]], Dict[int, Dict[str, Any]], int]] = []
    chunk_errors: List[str] = []
    failed_items: List[Dict[str, Any]] = []
    total_chunks = len(chunks)
    total_terms = len(uncached_list)

    def _emit_progress(done_c: int, tot_c: int, label: str) -> None:
        if progress_callback is None:
            return
        try:
            progress_callback(done_c, tot_c, total_terms, label)
        except Exception:
            pass

    if total_chunks > 0:
        _emit_progress(0, total_chunks, f"Auto-Koding AI (0/{total_chunks} batch • {total_terms} istilah)...")
    elif cache_hits > 0:
        _emit_progress(1, 1, f"Menerapkan hasil Cache AI ({cache_hits} istilah)...")

    if len(chunks) <= 1:
        for ch in chunks:
            try:
                res_map, ch_tok = _call_ai_batch(ch)
                chunk_results.append((ch, res_map, ch_tok))
            except Exception as ch_exc:
                chunk_errors.append(str(ch_exc))
                failed_items.extend(ch)
            _emit_progress(1, total_chunks, f"Auto-Koding AI (1/{total_chunks} batch • {total_terms} istilah)...")
    else:
        # Run up to 6 concurrent API requests for fast throughput without overwhelming upstream rate limits.
        done_chunks = 0
        with ThreadPoolExecutor(max_workers=min(6, len(chunks))) as pool:
            fut_to_ch = {pool.submit(_call_ai_batch, ch): ch for ch in chunks}
            for fut in as_completed(fut_to_ch):
                ch = fut_to_ch[fut]
                try:
                    res_map, ch_tok = fut.result()
                    chunk_results.append((ch, res_map, ch_tok))
                except Exception as ch_exc:
                    chunk_errors.append(str(ch_exc))
                    failed_items.extend(ch)
                done_chunks += 1
                _emit_progress(
                    done_chunks,
                    total_chunks,
                    f"Auto-Koding AI ({done_chunks}/{total_chunks} batch • {total_terms} istilah)...",
                )

    # Collect items from succeeded chunks and validate via _normalize_ai_hit BEFORE marking
    # resolved, so omitted idx OR rejected/cross-system/empty AI responses are automatically retried.
    resolved_indices: set = set()
    normalized_by_idx: Dict[int, List[Dict[str, str]]] = {}

    def _accept_or_reject_hit(it_obj: Dict[str, Any], raw_hit: Optional[Dict[str, Any]]) -> bool:
        if not raw_hit:
            return False
        norm_list = _normalize_ai_hit(
            raw_hit,
            it_obj["teks"],
            sistem=it_obj["sistem"],
            is_rehab_or_pediatric=uncached_ped_rehab.get(it_obj["key"], False),
            icd10_refs=icd10_refs if it_obj["sistem"] == "ICD10" else None,
            icd9_refs=icd9_refs if it_obj["sistem"] == "ICD9" else None,
            is_pregnancy=uncached_preg.get(it_obj["key"], False),
            clinical_context=uncached_clinical.get(it_obj["key"], ""),
        )
        if not norm_list:
            return False
        normalized_by_idx[it_obj["idx"]] = norm_list
        resolved_indices.add(it_obj["idx"])
        return True

    for ch, res_map, _ in chunk_results:
        for it in ch:
            if not _accept_or_reject_hit(it, res_map.get(it["idx"])):
                failed_items.append(it)

    # Automatic sequential recovery passes (mini-batch size 3, then single-item fallback)
    # so transient chunk failures, LLM omissions, or rejected cross-system outputs never
    # silently leave patients uncoded.
    # Skip recovery immediately on hard auth/quota failures so we fail fast instead of wasting calls.
    fatal_auth_or_quota = any(
        classify_ai_error(err_txt).get("code") in {"quota_exceeded", "auth_invalid", "unconfigured"}
        for err_txt in chunk_errors
    )
    for recovery_batch_size in (3, 1):
        if fatal_auth_or_quota:
            break
        retry_pool = [it for it in failed_items if it["idx"] not in resolved_indices]
        if not retry_pool:
            break
        # Deduplicate retry_pool by idx preserving order
        seen_retry_idx: set = set()
        dedup_retry: List[Dict[str, Any]] = []
        for it in retry_pool:
            if it["idx"] not in seen_retry_idx:
                seen_retry_idx.add(it["idx"])
                dedup_retry.append(it)
        _emit_progress(
            total_chunks,
            total_chunks,
            f"Memulihkan {len(dedup_retry)} istilah AI yang terlewat...",
        )
        next_failed: List[Dict[str, Any]] = []
        mini_batches = [
            dedup_retry[i_r : i_r + recovery_batch_size]
            for i_r in range(0, len(dedup_retry), recovery_batch_size)
        ]
        if len(mini_batches) <= 1:
            for mini_ch in mini_batches:
                try:
                    res_map_r, tok_r = _call_ai_batch(mini_ch)
                    chunk_results.append((mini_ch, res_map_r, tok_r))
                    for it in mini_ch:
                        if not _accept_or_reject_hit(it, res_map_r.get(it["idx"])):
                            next_failed.append(it)
                except Exception as rec_exc:
                    chunk_errors.append(str(rec_exc))
                    next_failed.extend(mini_ch)
                    if classify_ai_error(rec_exc).get("code") in {"quota_exceeded", "auth_invalid", "unconfigured"}:
                        fatal_auth_or_quota = True
                        break
        else:
            with ThreadPoolExecutor(max_workers=min(4, len(mini_batches))) as rec_pool:
                fut_to_mini = {rec_pool.submit(_call_ai_batch, mc): mc for mc in mini_batches}
                for fut in as_completed(fut_to_mini):
                    mini_ch = fut_to_mini[fut]
                    try:
                        res_map_r, tok_r = fut.result()
                        chunk_results.append((mini_ch, res_map_r, tok_r))
                        for it in mini_ch:
                            if not _accept_or_reject_hit(it, res_map_r.get(it["idx"])):
                                next_failed.append(it)
                    except Exception as rec_exc:
                        chunk_errors.append(str(rec_exc))
                        next_failed.extend(mini_ch)
                        if classify_ai_error(rec_exc).get("code") in {"quota_exceeded", "auth_invalid", "unconfigured"}:
                            fatal_auth_or_quota = True
        failed_items = next_failed

    if total_chunks > 0 or cache_hits > 0:
        _emit_progress(total_chunks, total_chunks, "Menyimpan hasil koding & Uji Kaidah WHO...")

    if uncached_list and not resolved_indices and chunk_errors:
        err_alert = classify_ai_error(chunk_errors[0], failed_terms=len(uncached_list))
        record_ai_runtime_event(facility_id, status="error", alert=err_alert, tokens_used=tokens_used)
        raise ValueError(f"{err_alert['title']}: {err_alert['message']} ({err_alert['detail']})")

    remaining_failed_indices = {it["idx"] for it in failed_items if it["idx"] not in resolved_indices}
    remaining_failed_count = len(remaining_failed_indices)
    failed_keys = {it["key"] for it in failed_items if it["idx"] in remaining_failed_indices}
    mr_sep_by_id = {mr.id: (mr.no_sep or "") for mr in records}
    failed_seps: List[str] = []
    if failed_keys:
        seen_fsep = set()
        for req in pending_requests:
            if req.get("term_key") in failed_keys:
                sep_val = str(mr_sep_by_id.get(req.get("mr_id")) or "").strip()
                if sep_val and sep_val not in seen_fsep:
                    seen_fsep.add(sep_val)
                    failed_seps.append(sep_val)
    ai_alert_obj: Optional[Dict[str, Any]] = None
    if remaining_failed_count > 0:
        first_err = chunk_errors[0] if chunk_errors else f"{remaining_failed_count} item tidak dikembalikan kode valid oleh AI"
        ai_alert_obj = classify_ai_error(first_err, failed_terms=remaining_failed_count)
        if failed_seps:
            ai_alert_obj["failed_seps"] = failed_seps[:20]
            sep_preview = ", ".join(failed_seps[:8]) + (f" (+{len(failed_seps) - 8} lainnya)" if len(failed_seps) > 8 else "")
            ai_alert_obj["message"] = f"{ai_alert_obj['message']} No. SEP: {sep_preview}"
        record_ai_runtime_event(
            facility_id,
            status=ai_alert_obj.get("severity", "warning"),
            alert=ai_alert_obj,
            tokens_used=tokens_used,
        )
    elif uncached_list:
        record_ai_runtime_event(facility_id, status="ok", alert=None, tokens_used=tokens_used)

    for _chunk, _res_map, chunk_tokens in chunk_results:
        tokens_used += int(chunk_tokens or 0)

    for item in uncached_list:
        items_list = normalized_by_idx.get(item["idx"])
        if not items_list:
            continue
        enc_kode, enc_desc = _encode_cache_payload(items_list, item["teks"])
        raw_cache_map[item["key"]] = (enc_kode, enc_desc)
        existing_c = cache_obj_map.get(item["key"])
        if existing_c:
            existing_c.kode = enc_kode
            existing_c.deskripsi = enc_desc
            existing_c.model = settings.AI_MODEL
        else:
            new_cache = AiCodingCache(
                facility_id=facility_id,
                sistem=item["sistem"],
                teks_kunci=item["key"],
                kode=enc_kode,
                deskripsi=enc_desc,
                model=settings.AI_MODEL,
            )
            db.add(new_cache)
            cache_obj_map[item["key"]] = new_cache

    replacements: Dict[int, Dict[str, Dict[int, List[Dict[str, str]]]]] = {}
    for mr, _entry, list_name, idx, _sistem, teks, _poli, key in pending_slots:
        if key not in raw_cache_map:
            continue
        kode_c, desc_c = raw_cache_map[key]
        items_list = _decode_cache_payload(kode_c, desc_c, teks)
        if not items_list:
            continue
        replacements.setdefault(mr.id, {}).setdefault(list_name, {})[idx] = items_list

    updated_mr_ids = set()
    icd10_filled = 0
    icd9_filled = 0
    diagnosa_split = 0
    tindakan_split = 0
    db_validated = 0
    db_replaced = 0
    db_unmatched = 0

    for mr, entry in mr_entries:
        mr_rep = replacements.get(mr.id)
        needs_rehab_val = mr.id in rehab_icd9_validate_mr_ids
        if not mr_rep and not needs_rehab_val:
            continue

        if mr_rep:
            for list_name, text_field, code_field, desc_field in (
                ("diagnosa_rows", "diagnosa", "icd10", "deskripsi_icd10"),
                ("tindakan_rows", "tindakan", "icd9", "deskripsi_icd9"),
            ):
                idx_map = mr_rep.get(list_name)
                if not idx_map:
                    continue
                orig_rows = entry.get(list_name) or []
                rebuilt: List[Dict[str, Any]] = []
                seen_keys = set()
                for idx, orig_row in enumerate(orig_rows):
                    if idx not in idx_map:
                        row_copy = dict(orig_row)
                        k = (
                            (row_copy.get("poli") or "").strip().lower(),
                            (row_copy.get(text_field) or "").strip().lower(),
                            (row_copy.get(code_field) or "").strip().upper(),
                        )
                        if k not in seen_keys:
                            seen_keys.add(k)
                            rebuilt.append(row_copy)
                        continue

                    split_items = idx_map[idx]
                    if len(split_items) > 1:
                        if list_name == "diagnosa_rows":
                            diagnosa_split += len(split_items) - 1
                        else:
                            tindakan_split += len(split_items) - 1

                    for sub in split_items:
                        new_row: Dict[str, Any] = {
                            "poli": orig_row.get("poli") or "-",
                            text_field: sub["nama"] or orig_row.get(text_field) or "-",
                            code_field: sub["kode"],
                            desc_field: sub["deskripsi"] or orig_row.get(desc_field) or "",
                            "sumber": "ai",
                        }
                        if sub.get("lead_term"):
                            new_row[f"{code_field}_lead_term"] = sub["lead_term"]
                        if sub.get("istilah_klinis"):
                            new_row[f"{code_field}_istilah_klinis"] = sub["istilah_klinis"]
                        if list_name == "tindakan_rows" and mr_preg_map.get(mr.id, False):
                            if "usg" in new_row[text_field].lower() and new_row[code_field] == "88.79":
                                new_row[code_field] = "88.78"
                                new_row[desc_field] = "Diagnostic ultrasound of gravid uterus"
                        if list_name == "diagnosa_rows":
                            rec = reconcile_icd10_with_db(
                                new_row[code_field],
                                new_row[text_field],
                                new_row[desc_field],
                                icd10_refs,
                                ref_index=icd10_index,
                                is_pregnancy=mr_preg_map.get(mr.id, False),
                                clinical_context=mr_clinical_map.get(mr.id, ""),
                                is_pediatric_or_rehab=mr_ped_rehab_map.get(mr.id, False),
                            )
                            new_row[code_field] = rec["kode"] or new_row[code_field]
                            if rec["deskripsi"]:
                                new_row[desc_field] = rec["deskripsi"]
                            new_row["icd10_valid_db"] = rec["valid"]
                            new_row["icd10_db_status"] = rec["status"]
                            new_row["icd10_db_kode"] = rec["db_kode"]
                            new_row["icd10_db_deskripsi"] = rec["db_deskripsi"]
                            new_row["icd10_db_is_im"] = rec["is_im"]
                            new_row["icd10_db_saran"] = rec["saran_kode"]
                            new_row["icd10_db_saran_deskripsi"] = rec["saran_deskripsi"]
                            if rec["replaced"]:
                                new_row["icd10_replaced_by_db"] = True
                                new_row["icd10_ai_awal"] = rec["ai_awal"]
                                db_replaced += 1
                            if rec["valid"] is True:
                                db_validated += 1
                            elif rec["valid"] is False:
                                db_unmatched += 1
                        elif list_name == "tindakan_rows":
                            rec9 = reconcile_icd9_with_db(
                                new_row[code_field],
                                new_row[text_field],
                                new_row[desc_field],
                                icd9_refs=icd9_refs,
                                is_pregnancy=mr_preg_map.get(mr.id, False),
                            )
                            new_row[code_field] = rec9["kode"] or new_row[code_field]
                            if rec9["deskripsi"]:
                                new_row[desc_field] = rec9["deskripsi"]
                            new_row["icd9_valid_db"] = rec9["valid"]
                            new_row["icd9_db_status"] = rec9["status"]
                            new_row["icd9_db_kode"] = rec9["db_kode"]
                            new_row["icd9_db_deskripsi"] = rec9["db_deskripsi"]
                            new_row["icd9_db_is_im"] = rec9["is_im"]
                            new_row["icd9_db_saran"] = rec9["saran_kode"]
                            new_row["icd9_db_saran_deskripsi"] = rec9["saran_deskripsi"]
                            if rec9["replaced"]:
                                new_row["icd9_replaced_by_db"] = True
                                new_row["icd9_ai_awal"] = rec9["ai_awal"]
                                db_replaced += 1
                            if rec9["valid"] is True:
                                db_validated += 1
                            elif rec9["valid"] is False:
                                db_unmatched += 1
                        k = (
                            new_row["poli"].strip().lower(),
                            new_row[text_field].strip().lower(),
                            new_row[code_field].strip().upper(),
                        )
                        if k not in seen_keys:
                            seen_keys.add(k)
                            rebuilt.append(new_row)
                            if list_name == "diagnosa_rows":
                                icd10_filled += 1
                            else:
                                icd9_filled += 1

                entry[list_name] = rebuilt
                updated_mr_ids.add(mr.id)

        if needs_rehab_val:
            tind_validated, r_val, r_unval = validate_doctor_icd9_rows(
                entry.get("tindakan_rows") or [],
                icd9_refs=icd9_refs,
                is_pregnancy=mr_preg_map.get(mr.id, False),
            )
            entry["tindakan_rows"] = tind_validated
            db_validated += r_val
            db_unmatched += r_unval
            updated_mr_ids.add(mr.id)

        meta = dict(mr.extracted_metadata or {})
        existing_override = meta.get("koding_override") or {}
        sitb_num = mr_sitb_map.get(mr.id, "")
        meta["matched_no_sitb"] = sitb_num
        if sys_filter in {"ALL", "ICD10"}:
            kaidah_summary = validate_entry_with_who_case_rules(
                entry,
                icd10_refs=icd10_refs,
                ref_index=icd10_index,
                enable_ba_rules=_is_kk005_active(db, facility_id),
                age_ctx=mr_age_map.get(mr.id),
                is_pregnancy=mr_preg_map.get(mr.id, False),
                sitb_number=sitb_num,
                enforce_sitb=True,
                clinical_context=mr_clinical_map.get(mr.id, ""),
                meta=meta,
            )
        else:
            kaidah_summary = existing_override.get("kaidah_kasus_icd10")
        if sys_filter in {"ALL", "ICD9"}:
            trows_cur = entry.get("tindakan_rows") or []
            tono_applied_ai = False
            if not meta.get("koding_manual"):
                _, tono_max_ai = extract_tonometri_info(
                    meta=meta,
                    clinical_context=mr_clinical_map.get(mr.id, ""),
                )
                if tono_max_ai is not None and tono_max_ai > 20.0:
                    eye_poli_ai = next(
                        (
                            str(d.get("poli") or "").strip()
                            for d in (entry.get("diagnosa_rows") or [])
                            if isinstance(d, dict) and any(kw in str(d.get("poli") or "").lower() for kw in ("mata", "eye", "oftal"))
                        ),
                        meta.get("poli_pdf") or "-",
                    )
                    trows_cur = apply_tonometri_gt20_icd9_rule(trows_cur, default_poli=eye_poli_ai)
                    seen_c9_ai = set()
                    dedup_trows_ai: List[Dict[str, Any]] = []
                    for tr_ai in trows_cur:
                        c9_key = str(tr_ai.get("icd9") or "").strip().upper()
                        if c9_key and c9_key in seen_c9_ai:
                            continue
                        if c9_key:
                            seen_c9_ai.add(c9_key)
                        dedup_trows_ai.append(tr_ai)
                    trows_cur = dedup_trows_ai
                    entry["tindakan_rows"] = trows_cur
                    tono_applied_ai = True
            if tono_applied_ai or any(
                isinstance(r, dict)
                and str(r.get("icd9") or "").strip()
                and r.get("icd9_valid_db") is None
                for r in trows_cur
            ):
                trows_cur, _, _ = validate_doctor_icd9_rows(
                    trows_cur,
                    icd9_refs=icd9_refs,
                    is_pregnancy=mr_preg_map.get(mr.id, False),
                    fill_missing=False,
                )
                entry["tindakan_rows"] = trows_cur
            try:
                from app.services.icd9 import get_icd9_service

                tind_codes: List[str] = []
                for r in trows_cur:
                    if not isinstance(r, dict):
                        continue
                    raw_c9 = str(r.get("icd9") or "").strip()
                    if not raw_c9:
                        continue
                    toks9 = re.findall(r"[0-9]{2}(?:\.[0-9]{1,2})?", raw_c9)
                    tind_codes.extend(toks9 if toks9 else [raw_c9])
                kaidah_icd9_summary = (
                    get_icd9_service().validate_case(
                        tind_codes,
                        is_pregnancy=mr_preg_map.get(mr.id, False),
                    )
                    if tind_codes
                    else None
                )
            except Exception:
                kaidah_icd9_summary = existing_override.get("kaidah_kasus_icd9")
        else:
            kaidah_icd9_summary = existing_override.get("kaidah_kasus_icd9")
        meta["koding_override"] = {
            "diagnosa_rows": entry.get("diagnosa_rows") or [],
            "tindakan_rows": entry.get("tindakan_rows") or [],
            "kaidah_kasus_icd10": kaidah_summary,
            "kaidah_kasus_icd9": kaidah_icd9_summary,
        }
        if mr.id in updated_mr_ids:
            meta.pop("excel_exported_at", None)
            meta.pop("reviewed_at", None)
            meta.pop("reviewed_by", None)
        mr.extracted_metadata = meta
        flag_modified(mr, "extracted_metadata")

    db.commit()
    return {
        "patients_scanned": len(records),
        "patients_updated": len(updated_mr_ids),
        "icd10_filled": icd10_filled,
        "icd9_filled": icd9_filled,
        "diagnosa_split": diagnosa_split,
        "tindakan_split": tindakan_split,
        "db_validated": db_validated,
        "db_replaced": db_replaced,
        "db_unmatched": db_unmatched,
        "db_icd10_total": len(icd10_refs),
        "unique_terms_sent": len(uncached_list),
        "cache_hits": cache_hits,
        "tokens_used": tokens_used,
        "ai_failed_terms": remaining_failed_count,
        "failed_seps": failed_seps[:20],
        "ai_warnings": chunk_errors[:5],
        "ai_alert": ai_alert_obj,
    }


def _is_laporan_tindakan_pregnancy(unit_ruang: str, tindakan_name: str) -> bool:
    txt = f"{unit_ruang or ''} {tindakan_name or ''}".lower()
    return any(
        kw in txt
        for kw in (
            "obgyn",
            "obgin",
            "kebidanan",
            "kandungan",
            "obstetri",
            "vk",
            "bersalin",
            "hamil",
            "kehamilan",
            "gravid",
            "sectio",
            "partus",
            "persalinan",
        )
    )


def run_ai_laporan_tindakan_icd9(
    db: Session,
    facility_id: int,
    upload_batch_id: Optional[int] = None,
    periode: Optional[str] = None,
    tanggal_awal: Optional[str] = None,
    tanggal_akhir: Optional[str] = None,
    overwrite_existing: bool = False,
    progress_callback: Optional[Callable[[int, int, int, str], None]] = None,
) -> Dict[str, Any]:
    """Resolve unmatched Laporan Tindakan procedures using AI Split + Lead Term -> Official ICD-9-CM dictionary."""
    q = db.query(LaporanTindakan).filter(LaporanTindakan.facility_id == facility_id)
    if upload_batch_id is not None:
        q = q.filter(LaporanTindakan.upload_batch_id == upload_batch_id)
    elif periode:
        p = periode.strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", p):
            q = q.filter(LaporanTindakan.tgl_masuk == p)
        else:
            q = q.filter(LaporanTindakan.periode == p[:7])

    records = q.order_by(LaporanTindakan.id.asc()).all()
    t_start = _to_iso_date(tanggal_awal)
    t_end = _to_iso_date(tanggal_akhir)
    if t_start or t_end:
        if t_start and t_end and t_start > t_end:
            t_start, t_end = t_end, t_start
        filtered_recs = []
        for lt in records:
            dt = _to_iso_date(lt.tgl_masuk)
            if dt:
                if t_start and dt < t_start:
                    continue
                if t_end and dt > t_end:
                    continue
                filtered_recs.append(lt)
        records = filtered_recs

    if not records:
        return {
            "records_scanned": 0,
            "records_updated": 0,
            "items_resolved": 0,
            "unique_terms_sent": 0,
            "cache_hits": 0,
            "tokens_used": 0,
            "ai_failed_terms": 0,
            "ai_alert": None,
        }

    icd9_refs = get_cached_icd_refs(db, facility_id, "ICD9")

    # Gather unique (term_key -> sample metadata) for active procedures needing ICD-9 resolution
    unique_terms: Dict[str, Dict[str, Any]] = {}
    target_slots: List[Tuple[LaporanTindakan, int, str, bool]] = []
    for lt in records:
        items_list = lt.tindakan_items or []
        for idx, it in enumerate(items_list):
            if not isinstance(it, dict):
                continue
            t_name = str(it.get("tindakan") or "").strip()
            if not t_name or t_name in {"-", "--"}:
                continue
            if classify_excluded_tindakan(t_name) or "vital sign" in t_name.lower():
                continue
            existing_codes = [
                str(c).strip().upper()
                for c in (it.get("expected_icd9") or [])
                if str(c).strip() and str(c).strip().upper() != "89.07"
            ]
            if existing_codes and not overwrite_existing:
                continue
            unit_ctx = str(it.get("unit_ruang") or lt.unit_ruang or "").strip()
            is_preg = _is_laporan_tindakan_pregnancy(unit_ctx, t_name)
            ctx_tag = "HAMIL" if is_preg else ""
            tkey = _normalize_term_key("ICD9", t_name, context_tag=ctx_tag)
            target_slots.append((lt, idx, tkey, is_preg))
            if tkey not in unique_terms:
                unique_terms[tkey] = {
                    "tkey": tkey,
                    "teks": t_name,
                    "poli": unit_ctx,
                    "is_pregnancy": is_preg,
                    "konteks": "Pasien hamil / obstetri" if is_preg else "",
                }

    if not target_slots:
        return {
            "records_scanned": len(records),
            "records_updated": 0,
            "items_resolved": 0,
            "unique_terms_sent": 0,
            "cache_hits": 0,
            "tokens_used": 0,
            "ai_failed_terms": 0,
            "ai_alert": None,
        }

    # 1. Check shared AiCodingCache first
    existing_cache: Dict[str, AiCodingCache] = {}
    all_tkeys = list(unique_terms.keys())
    for i in range(0, len(all_tkeys), 400):
        chunk_k = all_tkeys[i : i + 400]
        for row in (
            db.query(AiCodingCache)
            .filter(
                AiCodingCache.facility_id == facility_id,
                AiCodingCache.sistem == "ICD9",
                AiCodingCache.teks_kunci.in_(chunk_k),
            )
            .all()
        ):
            existing_cache[row.teks_kunci] = row

    resolved_map: Dict[str, List[Dict[str, str]]] = {}
    uncached_terms: List[Dict[str, Any]] = []
    cache_hits = 0

    for tkey, info in unique_terms.items():
        crow = existing_cache.get(tkey)
        if crow and not overwrite_existing:
            decoded = _decode_cache_payload(crow.kode, crow.deskripsi, info["teks"])
            valid_dec = [
                d for d in decoded
                if _is_valid_code_for_system(d.get("kode", ""), "ICD9")
                and (d.get("kode") or "").strip().upper() != "89.07"
            ]
            if valid_dec:
                resolved_map[tkey] = valid_dec
                cache_hits += 1
                continue
        uncached_terms.append(info)

    tokens_used = 0
    ai_failed_terms = 0
    ai_alert_obj: Optional[Dict[str, Any]] = None

    # 2. Call AI (Split + Lead Term ONLY) -> resolve codes strictly from official ICD-9 dictionary
    if uncached_terms:
        if not settings.AI_API_KEY:
            ai_failed_terms = len(uncached_terms)
            ai_alert_obj = classify_ai_error("AI_API_KEY belum dikonfigurasi", failed_terms=ai_failed_terms)
            record_ai_runtime_event(facility_id, status="error", alert=ai_alert_obj, source="laporan_tindakan")
        else:
            chunk_size = 15
            chunks = [uncached_terms[i : i + chunk_size] for i in range(0, len(uncached_terms), chunk_size)]
            total_chunks = len(chunks)
            done_chunks = 0

            for chunk in chunks:
                if progress_callback:
                    try:
                        progress_callback(
                            done_chunks,
                            total_chunks,
                            len(uncached_terms),
                            f"AI Lead Term → Kamus ICD-9 Laporan Tindakan (grup {done_chunks + 1}/{total_chunks})...",
                        )
                    except Exception:
                        pass

                payload_items = [
                    {
                        "idx": idx_c,
                        "sistem": "ICD9",
                        "teks": info["teks"],
                        "poli": info["poli"],
                        "konteks": info["konteks"],
                    }
                    for idx_c, info in enumerate(chunk)
                ]
                try:
                    hits_by_idx, used_tok = _call_ai_batch(payload_items)
                    tokens_used += used_tok
                except Exception as exc:
                    err_info = classify_ai_error(exc, failed_terms=len(chunk))
                    ai_failed_terms += len(chunk)
                    if not ai_alert_obj:
                        ai_alert_obj = err_info
                    if err_info.get("code") in {"quota_exceeded", "auth_invalid", "unconfigured"}:
                        remaining = sum(len(c) for c in chunks[done_chunks + 1 :])
                        ai_failed_terms += remaining
                        ai_alert_obj["failed_terms"] = ai_failed_terms
                        break
                    done_chunks += 1
                    continue

                for idx_c, info in enumerate(chunk):
                    raw_hit = hits_by_idx.get(idx_c)
                    if not raw_hit:
                        ai_failed_terms += 1
                        continue
                    norm_items = _normalize_ai_hit(
                        raw_hit,
                        fallback_text=info["teks"],
                        sistem="ICD9",
                        icd9_refs=icd9_refs,
                        is_pregnancy=info["is_pregnancy"],
                    )
                    # Strictly reconcile every code against official icd9.db / icd9_refs
                    verified_items: List[Dict[str, str]] = []
                    for sub in norm_items:
                        raw_code = (sub.get("kode") or "").strip().upper()
                        if not raw_code or raw_code == "89.07":
                            continue
                        rec = reconcile_icd9_with_db(
                            raw_code,
                            sub.get("nama") or info["teks"],
                            sub.get("istilah_klinis") or sub.get("deskripsi") or "",
                            icd9_refs=icd9_refs,
                            is_pregnancy=info["is_pregnancy"],
                        )
                        final_code = (rec.get("kode") or raw_code).strip().upper()
                        if not final_code or final_code == "89.07" or not _is_valid_code_for_system(final_code, "ICD9"):
                            continue
                        if rec.get("valid") is False:
                            continue
                        v_entry: Dict[str, str] = {
                            "nama": sub.get("nama") or info["teks"],
                            "kode": final_code,
                            "deskripsi": (rec.get("db_deskripsi") or rec.get("deskripsi") or sub.get("deskripsi") or "").strip(),
                        }
                        if sub.get("lead_term"):
                            v_entry["lead_term"] = sub["lead_term"]
                        if sub.get("istilah_klinis"):
                            v_entry["istilah_klinis"] = sub["istilah_klinis"]
                        verified_items.append(v_entry)

                    if verified_items:
                        resolved_map[info["tkey"]] = verified_items
                        kode_col, desc_col = _encode_cache_payload(verified_items, info["teks"])
                        crow = existing_cache.get(info["tkey"])
                        if crow:
                            crow.kode = kode_col
                            crow.deskripsi = desc_col
                            crow.model = settings.AI_MODEL
                        else:
                            new_c = AiCodingCache(
                                facility_id=facility_id,
                                sistem="ICD9",
                                teks_kunci=info["tkey"],
                                kode=kode_col,
                                deskripsi=desc_col,
                                model=settings.AI_MODEL,
                            )
                            db.add(new_c)
                            existing_cache[info["tkey"]] = new_c
                    else:
                        ai_failed_terms += 1

                done_chunks += 1

            if ai_alert_obj:
                record_ai_runtime_event(
                    facility_id,
                    status=ai_alert_obj.get("severity", "warning"),
                    alert=ai_alert_obj,
                    tokens_used=tokens_used,
                    source="laporan_tindakan",
                )
            elif tokens_used > 0:
                clear_ai_runtime_event(facility_id)

    # 3. Apply resolved official ICD-9 codes + Lead Term back to LaporanTindakan rows
    updated_lt_ids: set = set()
    items_resolved = 0
    for lt, idx, tkey, _is_preg in target_slots:
        hits = resolved_map.get(tkey)
        if not hits:
            continue
        items_copy = list(lt.tindakan_items or [])
        if idx >= len(items_copy) or not isinstance(items_copy[idx], dict):
            continue
        cur_item = dict(items_copy[idx])
        codes = list(
            dict.fromkeys(
                h["kode"].strip().upper()
                for h in hits
                if h.get("kode") and h["kode"].strip().upper() != "89.07"
            )
        )
        if not codes:
            continue
        cur_item["expected_icd9"] = codes
        cur_item["deskripsi_icd9"] = hits[0].get("deskripsi") or cur_item.get("deskripsi_icd9") or ""
        lead_terms = list(dict.fromkeys(h["lead_term"] for h in hits if h.get("lead_term")))
        istilahs = list(dict.fromkeys(h["istilah_klinis"] for h in hits if h.get("istilah_klinis")))
        if lead_terms:
            cur_item["lead_term"] = "; ".join(lead_terms)
        if istilahs:
            cur_item["istilah_klinis"] = "; ".join(istilahs)
        cur_item["sumber_icd9"] = "ai_kamus"
        items_copy[idx] = cur_item
        lt.tindakan_items = items_copy
        flag_modified(lt, "tindakan_items")
        updated_lt_ids.add(lt.id)
        items_resolved += 1

    db.commit()
    return {
        "records_scanned": len(records),
        "records_updated": len(updated_lt_ids),
        "items_resolved": items_resolved,
        "unique_terms_sent": len(uncached_terms),
        "cache_hits": cache_hits,
        "tokens_used": tokens_used,
        "ai_failed_terms": ai_failed_terms,
        "ai_alert": ai_alert_obj,
    }

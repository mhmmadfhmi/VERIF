from concurrent.futures import ThreadPoolExecutor
import json
import re
from typing import Any, Dict, List, Optional, Tuple

import httpx
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.config import settings
from app.models import AiCodingCache, EklaimClaim, MedicalRecordCheck, SitbRecord, ValidationRule
from app.services.coding_helper import (
    _is_cerumen_irrigation_proc,
    apply_clinical_im_decision_rules,
    apply_dorsopathy_site_code,
    apply_icd10_im_unspecified_rule,
    apply_obgyn_chapter15_rule,
    apply_tb_sitb_rule,
    apply_tonometri_gt20_icd9_rule,
    build_icd10_ref_index,
    build_koding_entry,
    extract_echo_ef_value,
    extract_sitb_from_meta,
    extract_supporting_clinical_text,
    extract_tonometri_info,
    filter_mr_by_date_range,
    is_hf_chf_adhf_diagnosa,
    is_pregnancy_context,
    is_rehab_context_text,
    normalize_clinical_diagnosis_text,
    reconcile_icd9_with_db,
    reconcile_icd10_with_db,
    resolve_age_specific_icd10_override,
    resolve_mr_dates,
    resolve_patient_age_context,
    split_dental_fdi_notation,
    suggest_icd10_for_text,
    validate_doctor_icd9_rows,
)
from app.services.icd_dictionary import get_cached_icd_refs, suggest_from_icd_refs


_SPLIT_CACHE_PREFIX = "__AI_SPLIT__:"

_DAGGER_KEYWORDS = (
    "neuropati",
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

    if re.search(r"\b(?:sopt|sindrom obstruksi pasca tb|sequel(?:a|ae|e)?\s+(?:of\s+)?tb|bekas tb|pasca tb|post tb)\b", low):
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
        if apply_icd10_im_unspecified_rule(cu, teks):
            return True
        if any(kw in tl for kw in ("oa genu", "osteoarthritis genu", "osteoartritis genu", "gonarthrosis", "oa lutut")) and not re.search(r"\bM17\.0\b", cu):
            return True
        if is_rehab and re.fullmatch(r"id", tl) and (not re.match(r"^F7[0-9]", cu) or cu in {"F79", "F79.9"}):
            return True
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
    """Strip trailing doctor/lab/radiology parentheticals so identical procedures share one AI cache key."""
    cleaned = re.sub(
        r"\s*\(\s*(?:dr\.?|dokter|sp\.|subsp\.|laboratorium|radiologi)[^()]*\)\s*$",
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
    if re.search(r"(?<=[a-z]{2})(?=[A-Z][a-z])", stripped):
        return True
    # Already carries an explicit ICD-10 code like "I50.0 (Gagal Jantung), I10" -> do not treat as uncoded messy merge
    if re.search(r"\b[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?\b", stripped.upper()):
        return False
    if "," in stripped and len([p for p in stripped.split(",") if p.strip()]) >= 2:
        return True
    # Multiple standalone clinical abbreviations like "DMT2 HT" or "CHF PPOK"
    abbr_tokens = re.findall(r"\b[A-Z]{2,6}[0-9]?\b", stripped)
    return len(abbr_tokens) >= 2


def _encode_cache_payload(items_list: List[Dict[str, str]], raw_text: str) -> Tuple[str, str]:
    joined_codes = ", ".join(dict.fromkeys(it["kode"] for it in items_list if it.get("kode")))[:64]
    needs_structured = len(items_list) > 1 or (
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
                        out.append({
                            "nama": str(it.get("nama") or fallback_text).strip(),
                            "kode": str(it.get("kode") or "").strip().upper(),
                            "deskripsi": str(it.get("deskripsi") or "").strip(),
                        })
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


def _normalize_ai_hit(hit: Dict[str, Any], fallback_text: str) -> List[Dict[str, str]]:
    raw_items = hit.get("items")
    if isinstance(raw_items, list) and raw_items:
        norm_items: List[Dict[str, str]] = []
        for sub in raw_items:
            if not isinstance(sub, dict):
                continue
            kode = _normalize_icd_code(sub.get("kode"))
            if not kode:
                continue
            nama = str(sub.get("nama") or sub.get("diagnosa") or sub.get("tindakan") or fallback_text).strip()
            desc = str(sub.get("deskripsi") or "").strip()
            norm_items.append({"nama": nama or fallback_text, "kode": kode, "deskripsi": desc})
        if norm_items:
            return norm_items

    kode = _normalize_icd_code(hit.get("kode"))
    if not kode:
        return []
    nama = str(hit.get("nama") or fallback_text).strip() or fallback_text
    desc = str(hit.get("deskripsi") or "").strip()
    return [{"nama": nama, "kode": kode, "deskripsi": desc}]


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
        if it.get("referensi_cm_im"):
            p_it["referensi_cm_im"] = it["referensi_cm_im"]
        prompt_items.append(p_it)

    systems_in_batch = {str(it.get("sistem") or "").upper() for it in items}
    if systems_in_batch == {"ICD9"}:
        system_prompt = (
            "Anda adalah coder klinis rumah sakit Indonesia memakai standar resmi ICD-9-CM + Indonesian Modification (IM) "
            "sesuai Kemenkes RI / BPJS Kesehatan (INA-CBG / iDRG). "
            "Tugas Anda untuk setiap item tindakan (ikuti alur resmi ICD-9-CM):\n"
            "1. Identifikasi Lead Term kata kunci tindakan/prosedur (mis. Excision, Incision, Removal, Repair, Biopsy, Ultrasonography), bukan organ tubuhnya (kecuali eponim seperti Appendectomy/Tonsillectomy).\n"
            "2. Telusuri Indeks Alfabetis via sub-term/strip (-, --, ---) sesuai organ, pendekatan (laparoscopic/open/percutaneous), atau alat, serta perhatikan instruksi omit code/see also.\n"
            "3. Verifikasi ke Daftar Tabulasi (Includes, Excludes, Code also) serta validasi konteks klinis & aturan klaim INA-CBG. Konsultasi dokter spesialis = '89.07'; "
            "USG obstetri/kebidanan (Obgyn/hamil) = '88.78' (BUKAN 88.79).\n"
            "4. PERTAHANKAN nama tindakan asli pada field 'nama', pisahkan tindakan berbeda menjadi elemen terpisah dalam array 'items', dan prioritaskan 'referensi_cm_im' jika cocok.\n"
            "Kembalikan HANYA JSON valid: "
            '{"results": [{"idx": number, "items": [{"nama": string, "kode": string, "deskripsi": string}]}]}.'
        )
    elif systems_in_batch == {"ICD10"}:
        system_prompt = (
            "Anda adalah coder klinis rumah sakit Indonesia memakai standar resmi WHO ICD-10 Tahun 2010 + Indonesian Modification (IM) "
            "sesuai Kemenkes RI / BPJS Kesehatan (INA-CBG / iDRG). "
            "PENTING: JANGAN memakai kode ICD-10-CM Amerika Serikat (O09.x, K64.x, I96, G89.x). "
            "Di WHO ICD-10 2010 Indonesia: kehamilan risiko tinggi pakai Z35.x/O26.x, hemoroid pakai I84.x, gangren pakai R02. "
            "Aturan Z35.x: G..P..A.. UK.. + grandemultipara / usia >35th -> Z35.5; "
            "G..P..A.. UK.. (tanpa >35/<20) -> Z35.2; G..P..A.. UK.. + umur <20th -> Z35.6. "
            "Aturan TB / Suspek (susp = observasi): SOPT / sequelae of TB -> B90.9; "
            "susp TB / observasi TB -> Z03.0; susp / observasi lain (mis. 'susp ASD') -> Z03.8. "
            "Aturan Echo EF > 50%: Jika di bukti_klinis/Echo terdapat nilai EF/LVEF > 50 (mis. EF 57, EF 59, EF 66, LVEF 60%), maka untuk diagnosa HF, CHF, atau ADHF WAJIB gunakan kode Z03.5 (Observation for other suspected cardiovascular diseases), BUKAN I50.x dan JANGAN digabung ke I11.0; jika EF <= 50 atau tidak ada Echo EF, koding HF/CHF/ADHF normal (I50.x). "
            "OA Genu selalu M17.0; jika hanya 'OA' cek Keluhan & Anamnesis (S). "
            "Jika tertulis 'riwayat <penyakit>' (mis. 'riwayat asfiksia', selain riwayat obstetri), cari kode penyakit utamanya saja (mis. 'asfiksia' -> R09.0), BUKAN kode riwayat Z85-Z87. "
        "Jika tertulis 'Post op <kondisi>' (mis. 'Post op TE'), cari kode kondisi/indikasinya saja (mis. 'TE' -> J35.0), BUKAN Z98.x/Z48.x. "
            "Jika tertulis 'Post op <kondisi>' (mis. 'Post op TE'), cari kode kondisi/indikasinya saja (mis. 'TE' -> J35.0), BUKAN Z98.x/Z48.x. "
            "Aturan umur (WHO ICD-10): bronkitis anak <15th (non-kronis) = J20.9 (BUKAN J40); "
            "bayi/neonatus <28 hari WAJIB pakai Bab XVI P00-P96 (sepsis P36.9, pneumonia P23.9, ikterus P59.9, "
            "kejang P90, demam P81.9, muntah P92.0, diare non-infeksi P78.3, RDS/sesak P22.9, BBLR P07.x); "
            "JANGAN beri kode obstetri O00-O99 pada pasien anak. "
            "Tugas Anda:\n"
            "1. Sumber Klinis & Pemecahan: Jadikan field 'teks' (kolom Diagnosa) sebagai acuan utama didukung 'bukti_klinis' (Keluhan S, Obyektif O, Hasil Penunjang, Rencana P/I). JANGAN mengandalkan ICD-10 Dokter/SEP. Pisahkan diagnosa berbeda menjadi elemen terpisah dalam 'items'.\n"
            "2. Normalisasi Singkatan Lintas Poli & Gigi FDI: PERTAHANKAN penulisan asli pada 'nama' (mis. 'KG26' tetap 'KG26', 'NP16' tetap 'NP16'), tetapi terjemahkan sebelum mencari kode: HT=Hipertensi(I10), DM=Diabetes Mellitus, PPOK=J44.x(J44.1 eksaserbasi, J44.90 ACOS), SOPT=B90.9, BE=Bronkiektasis(J47 standar, J47.0 stabil IM, J47.1 eksaserbasi IM), ISK=N39.0, GEA=A09.9, DHF=A91.9/A91.0/A91.1, TB=A15-A19 WHO Standar (JANGAN pakai sub-kode IM untuk TB); SNH=I63.9, ICH=I61.9, HNP=M51.2 (pakai M51.1† G55.1* HANYA jika dokter menulis eksplisit radikulopati/sciatica/ischialgia di Diagnosa, JANGAN naikkan dari keluhan nyeri menjalar di S), OA=M17.0(genu)/cek S, LBP=M54.5, STT=D21.x, BPPV=H81.1; ASD(anak/rehab non-jantung)=F84.0, ID(rehab)=Intellectual Disability(F71.1), GDD=F88, GBE=F80.1, GBRE=F80.2, ISPA=J06.9. Poli Gigi: pisahkan nomor elemen FDI 2 digit (mis. KG26, gr36, GP46, NP16 — BUKAN kode ICD!): KG=Karies Gigi(K02.9), NP/GP=Nekrosis Pulpa(K04.1), GR=Gangren Radiks(K08.3), KME=K02.0, KMD=K02.1, KMP/IP=K04.0, Impaksi=Gigi Impaksi(K01.10-K01.18 sesuai FDI/anatomi atau K01.19 unspecified IM).\n"
            "3. ATURAN KEPUTUSAN STANDAR vs ICD-10 IM (Semua Bab): Pertahankan WHO ICD-10 Standar sebagai default, tetapi WAJIB pilih kode ICD-10 IM jika memenuhi salah satu pemicu:\n"
            "   - Pemicu A/B: Diagnosa + 'bukti_klinis' punya rincian eksplisit (grade, fase akut/kronis/eksaserbasi/stabil, sisi/elemen gigi) yang cocok dengan kode 5 karakter / sub-kode pecahan di 'referensi_cm_im' atau master IM (kecuali TB A15-A19 tetap WHO Standar karena sudah tersedia di INA-CBGs).\n"
            "   - Pemicu C (Unspecified IM): Kondisi tidak spesifik dan tersedia kode unspecified baru di IM (mis. A91.9, B86.9, B37.09, C64.9, K01.19), WAJIB pakai kode IM tersebut.\n"
            "   - Pemicu D (Inklusi IM): Istilah cocok dengan catatan Includes resmi kode IM.\n"
            "   - Tetap Standar: Untuk TB (A15-A19) tetap gunakan kode WHO Standar (A15.0, A16.2, A16.9, dll.). Untuk bab lain, jika IM tidak punya modifikasi ATAU punya sub-kode 5 karakter rinci tapi Diagnosa+'bukti_klinis' tidak mencantumkan rinciannya dan tidak ada unspecified baru di IM (mis. BE tanpa stabil/eksaserbasi -> J47 standar, B35.9, I63.9), DILARANG menebak sub-kode IM; pakai WHO Standar. DM tipe 2 non-hamil tanpa komplikasi = E11.9.\n"
            "4. Kombinasi etiologi-manifestasi dagger (†) dan asterisk (*) WAJIB digabung dalam satu item (mis. 'E11.4† G63.2*', 'E11.3† H36.0*', 'E11.2† N08.3*').\n"
            "5. Jika ada 'konteks' obstetri/hamil, penyakit penyerta WAJIB pakai kode Bab XV + kondisi spesifik (mis. 'O99.0 + D64.9', 'O24.4', 'O36.6').\n"
            "Kembalikan HANYA JSON valid: "
            '{"results": [{"idx": number, "items": [{"nama": string, "kode": string, "deskripsi": string}]}]}.'
        )
    else:
        system_prompt = (
        "Anda adalah coder klinis rumah sakit Indonesia memakai standar resmi WHO ICD-10 Tahun 2010 + Indonesian Modification (IM) "
        "dan ICD-9-CM + IM sesuai ketentuan Kemenkes RI / BPJS Kesehatan (INA-CBG / iDRG). "
        "PENTING: JANGAN memakai kode ICD-10-CM Amerika Serikat (seperti O09.x, K64.x, I96, G89.x). "
        "Di WHO ICD-10 2010 Indonesia: kehamilan risiko tinggi pakai Z35.x/O26.x, hemoroid pakai I84.x, gangren pakai R02. "
        "Aturan khusus pengawasan kehamilan risiko tinggi (Z35.x): "
        "G..P..A.. UK.. + grandemultipara / usia >35 tahun -> Z35.5; "
        "G..P..A.. UK.. (tanpa keterangan usia >35 atau <20) -> Z35.2; "
        "G..P..A.. UK.. + umur/usia <20 tahun -> Z35.6. "
        "Aturan khusus TB / Observasi / Suspek (catatan: susp = observasi): "
        "SOPT / sequelae of TB / pasca TB -> B90.9; "
        "susp TB / observasi TB -> Z03.0; "
        "susp / observasi (umum, selain TB, mis. 'susp ASD') -> Z03.8. "
        "Aturan Echo EF > 50%: Jika di bukti_klinis/Echo terdapat nilai EF/LVEF > 50 (mis. EF 57, EF 59, EF 66, LVEF 60%), maka untuk diagnosa HF, CHF, atau ADHF WAJIB gunakan kode Z03.5 (Observation for other suspected cardiovascular diseases), BUKAN I50.x dan JANGAN digabung ke I11.0; jika EF <= 50 atau tidak ada Echo EF, koding HF/CHF/ADHF normal (I50.x). "
        "OA Genu selalu M17.0; jika hanya 'OA' cek Keluhan & Anamnesis (S). "
        "Jika tertulis 'riwayat <penyakit>' (mis. 'riwayat asfiksia', selain riwayat obstetri), cari kode penyakit utamanya saja (mis. 'asfiksia' -> R09.0), BUKAN kode riwayat Z85-Z87. "
        "Jika tertulis 'Post op <kondisi>' (mis. 'Post op TE'), cari kode kondisi/indikasinya saja (mis. 'TE' -> J35.0), BUKAN Z98.x/Z48.x. "
        "Aturan umur (WHO ICD-10): bronkitis pada anak <15th (non-kronis) = J20.9 (BUKAN J40); "
        "bayi/neonatus <28 hari WAJIB pakai Bab XVI P00-P96 (sepsis P36.9, pneumonia P23.9, ikterus P59.9, "
        "kejang P90, demam P81.9, muntah P92.0, diare non-infeksi P78.3, sesak/RDS P22.9, BBLR P07.x); "
        "JANGAN beri kode obstetri O00-O99 pada pasien anak. "
        "Dokter sering mengetik beberapa diagnosa atau tindakan tergabung dalam satu baris, memakai singkatan, "
        "typo ringan, atau tanpa spasi (mis. 'LBPOA Genu', 'DMT2 HT CHF', 'DM ; lower abdominal pain', 'NP'). "
        "Tugas Anda:\n"
        "1. Pisahkan setiap diagnosa atau tindakan yang berbeda menjadi elemen terpisah dalam array 'items'.\n"
        "2. PERTAHANKAN penulisan asli diagnosa/tindakan pada field 'nama' (contoh: jika tertulis 'NP', tetap tulis 'NP' pada 'nama', JANGAN diubah menjadi lead term bahasa Inggris seperti 'Necrosis of pulp').\n"
        "3. Secara internal, cari lead term dari diagnosa tersebut lalu cocokkan dengan kamus WHO ICD-10 2010 + IM / ICD-9-CM + IM untuk menetapkan kode dengan skor kecocokan tertinggi pada field 'kode' dan deskripsi resminya pada 'deskripsi'. "
        "Jika tersedia 'referensi_cm_im' yang cocok secara klinis (khususnya kode Indonesian Modification/IM), prioritaskan kode tersebut. "
        "Untuk DM tipe 2 non-hamil tanpa keterangan komplikasi gunakan E11.9; untuk konsultasi dokter spesialis gunakan 89.07.\n"
        "4. Untuk diagnosa kombinasi etiologi dan manifestasi yang menurut kaidah WHO ICD-10 memakai sistem dagger (†) dan asterisk (*), "
        "WAJIB masukkan sebagai kode gabungan dalam satu entri (JANGAN dipisah menjadi dua baris diagnosa terpisah), misalnya: "
        "'DM neuropati' -> 'E11.4† G63.2*'; 'DM retinopati' -> 'E11.3† H36.0*'; 'DM nefropati' -> 'E11.2† N08.3*'; "
        "'DM katarak' -> 'E11.3† H28.0*'; 'DM angiopati' -> 'E11.5† I79.2*'; 'Meningitis TB' -> 'A17.0† G01*'; "
        "'Spondilitis TB' -> 'A18.0† M49.0*'; 'Anemia pada CKD' -> 'N18.9† D63.8*'.\n"
        "5. KAIDAH BAB XV KEHAMILAN / OBGYN (jika poli Kandungan/Obgyn dan pasien hamil/G..P..A../uk..mgg/partus/nifas atau ada 'konteks' obstetri): "
        "penyakit penyerta ibu WAJIB memakai kode Bab XV (O99.x/O98.x/O23.x) disertai '+' kode kondisi spesifik dalam SATU item, contoh: "
        "Anemia dalam kehamilan -> 'O99.0 + D64.9'; "
        "Obesitas dalam kehamilan -> 'O99.2 + E66.9'; "
        "Vaginitis/infeksi genital dalam kehamilan -> 'O23.5 + N76.0'; "
        "DM dalam kehamilan -> 'O24.1 + E11.9' atau 'O24.4' (gestasional); "
        "ISK dalam kehamilan -> 'O23.4 + N39.0'; "
        "BMK (besar masa kehamilan) -> 'O36.6'; KMK -> 'O36.5'; Edema gestasional -> 'O12.0'; "
        "dan USG obstetri/kebidanan (Obgyn) gunakan ICD-9 '88.78' (BUKAN 88.79).\n"
        "Kembalikan HANYA JSON valid berbentuk object dengan key 'results' berisi array item "
        '{"idx": number, "items": [{"nama": string, "kode": string, "deskripsi": string}]}. '
        "Jika hanya ada satu diagnosa/tindakan, tetap kembalikan 1 elemen dalam array 'items'."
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

    with httpx.Client(timeout=settings.AI_TIMEOUT_SECONDS) as client:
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
        resp.raise_for_status()
        data = resp.json()

    tokens_used = int((data.get("usage") or {}).get("total_tokens") or 0)
    choice0 = (data.get("choices") or [{}])[0]
    content = ((choice0.get("message") or {}).get("content") or "").strip()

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
            idx = int(r["idx"])
            raw_sub = r.get("items")
            if isinstance(raw_sub, list) and raw_sub:
                cleaned_sub = []
                for s in raw_sub:
                    if not isinstance(s, dict):
                        continue
                    k = _normalize_icd_code(s.get("kode"))
                    if not k:
                        continue
                    cleaned_sub.append({
                        "nama": str(s.get("nama") or s.get("diagnosa") or s.get("tindakan") or "").strip(),
                        "kode": k,
                        "deskripsi": str(s.get("deskripsi") or "").strip(),
                    })
                if cleaned_sub:
                    out[idx] = {
                        "kode": ", ".join(dict.fromkeys(x["kode"] for x in cleaned_sub)),
                        "deskripsi": cleaned_sub[0]["deskripsi"],
                        "items": cleaned_sub,
                    }
                    continue
            kode = _normalize_icd_code(r.get("kode"))
            desc = str(r.get("deskripsi") or "").strip()
            nama = str(r.get("nama") or "").strip()
            if kode:
                out[idx] = {
                    "kode": kode,
                    "deskripsi": desc,
                    **({"nama": nama} if nama else {}),
                }
    return out, tokens_used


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
    case_items: List[Dict[str, str]] = []
    for dr in diag_rows:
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

        # Enforce explicit facility rules for susp/observasi (Z03.0 / Z03.8), SOPT (B90.9), and Echo EF > 50 (Z03.5 for HF/CHF/ADHF)
        rule_override = _resolve_susp_or_sopt_override(diag_txt, first_tok or raw_code)
        if not rule_override and dr.get("sumber") != "manual" and clinical_context and is_hf_chf_adhf_diagnosa(diag_txt):
            ef_val_who = extract_echo_ef_value(clinical_context=clinical_context)
            if ef_val_who is not None and ef_val_who > 50.0:
                rule_override = ("Z03.5", "Observation for other suspected cardiovascular diseases")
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
        for dr in diag_rows:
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
        if rebuilt_items:
            try:
                batch_res = svc.suggest_batch(rebuilt_items, enable_ba_rules=enable_ba_rules)
            except Exception:
                pass

    hasil = batch_res.get("hasil") or []
    for dr, res_row in zip(diag_rows, hasil):
        dr["icd10_kaidah_status"] = res_row.get("status") or ""
        alasan_str = res_row.get("alasan") or ""
        if dr.get("tb_sitb_status") == "TANPA_SITB":
            sitb_note = "Tidak ada No. SITB pada file Excel; kasus TB disesuaikan ke Z03.0."
            alasan_str = f"{sitb_note} {alasan_str}".strip() if alasan_str else sitb_note
        elif dr.get("tb_sitb_status") == "TERDAFTAR_SITB" and dr.get("no_sitb"):
            sitb_note = f"No. SITB: {dr['no_sitb']}."
            alasan_str = f"{sitb_note} {alasan_str}".strip() if alasan_str else sitb_note
        dr["icd10_kaidah_alasan"] = alasan_str

    return {
        "status_kasus": batch_res.get("status_kasus") or "",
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
        lookup_text = normalize_clinical_diagnosis_text(teks_str) if sistem_str == "ICD10" else teks_str
        ref_hints = suggest_from_icd_refs(lookup_text or teks_str, refs_pool, limit=4 if sistem_str == "ICD10" else 2) if refs_pool else []
        if sistem_str == "ICD10":
            ref_hints = [
                rh for rh in ref_hints
                if not (rh.get("is_im") and str(rh.get("kode") or "").upper().startswith(("A15", "A16", "A17", "A18", "A19")))
            ]
            try:
                from app.services.icd10 import get_icd10_service

                who_sug = get_icd10_service().suggest_code(lookup_text or teks_str)
                top_alts = sorted(
                    who_sug.get("alternatif") or [],
                    key=lambda a: (1 if a.get("is_im") else 0, float(a.get("skor") or 0.0)),
                    reverse=True,
                )[:3]
                seen_h = {h["kode"] for h in ref_hints}
                for alt in top_alts:
                    k_alt = (alt.get("kode") or "").strip()
                    if alt.get("is_im") and k_alt.upper().startswith(("A15", "A16", "A17", "A18", "A19")):
                        continue
                    if k_alt and k_alt not in seen_h and float(alt.get("skor") or 0.0) >= 0.7:
                        seen_h.add(k_alt)
                        ref_hints.append({
                            "kode": k_alt,
                            "deskripsi": f"{alt.get('judul') or ''} (skor {float(alt.get('skor') or 0.0):.2f})".strip(),
                            "is_im": bool(alt.get("is_im")),
                        })
            except Exception:
                pass
        elif sistem_str == "ICD9":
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
            "teks": teks_str,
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
                "GBE = Gangguan Bahasa Ekspresif (F80.1), BUKAN gastroenteritis/A09.0. "
                "Tindakan ICD-9 hanya dari teks kolom Tindakan Pengkajian Harian Pasien Rawat Jalan; "
                "jika dokter menuliskan kode ICD-9-CM eksplisit (mis. '(93.83)'), kode itulah yang "
                "dipakai apa adanya; jangan menambah tindakan dari Rincian Biaya atau Penunjang."
            )
        if konteks_parts:
            item_dict["konteks"] = " ".join(konteks_parts)
        if sistem_str == "ICD10" and clinical_str:
            item_dict["bukti_klinis"] = clinical_str[:350]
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
        # Konsul dokter tidak di-Auto-Koding AI: hemat token & hindari kode halusinasi.
        if entry.get("is_konsul"):
            continue
        mr_entries.append((mr, entry))
        sep_is_preg = is_pregnancy_context(mr, entry.get("diagnosa_rows"))
        age_ctx = resolve_patient_age_context(
            mr,
            diagnosa_rows=entry.get("diagnosa_rows"),
            eklaim_claim=eklaim_by_sep.get(mr.no_sep),
        )
        mr_preg_map[mr.id] = sep_is_preg
        mr_age_map[mr.id] = age_ctx
        mr_sitb_map[mr.id] = _resolve_patient_sitb(mr, sitb_lookup=sitb_lookup)
        mr_meta = mr.extracted_metadata or {}
        clinical_ctx_txt = extract_supporting_clinical_text(mr_meta)
        mr_clinical_map[mr.id] = clinical_ctx_txt
        sep_is_rehab = is_rehab_context_text(
            mr_meta.get("poli_pdf"),
            *[d.get("poli") for d in (entry.get("diagnosa_rows") or []) if isinstance(d, dict)],
            *[t.get("poli") for t in (entry.get("tindakan_rows") or []) if isinstance(t, dict)],
        )
        mr_ped_rehab_map[mr.id] = bool(sep_is_rehab or age_ctx.get("is_child_under15") or age_ctx.get("is_neonate"))
        ctx_parts: List[str] = []
        if sep_is_preg:
            ctx_parts.append("obstetri")
        if age_ctx.get("is_neonate"):
            ctx_parts.append("neonatus")
        elif age_ctx.get("is_child_under15"):
            ctx_parts.append("anak")
        if sep_is_rehab:
            ctx_parts.append("rehab")
        base_ctx_tag = "|".join(ctx_parts)

        def _clinical_trigger_tag(diag_txt: str, clin_txt: str) -> str:
            if not clin_txt:
                return ""
            cl_low = clin_txt.lower()
            dl_low = (diag_txt or "").lower()
            tags: List[str] = []
            for label, pat in (
                ("syok", r"(?<!tanpa )(?<!tidak )(?<!without )(?<!non )\b(?:syok|shock|dss|renjatan)\b"),
                ("nosyok", r"\b(?:tanpa|without|tidak|non)\s*[-]?\s*(?:syok|shock)\b"),
                ("eks", r"(?<!tanpa )(?<!tidak )(?<!without )(?<!bukan )\b(?:eksaserbasi|exacerbation)\b"),
                ("stab", r"\b(?:stabil|stable)\b"),
                ("acos", r"\bacos\b"),
                ("relaps", r"\b(?:relaps|relapse|kambuh|previously\s*treated|retreatment)\b"),
                ("tcm", r"\b(?:tcm|genexpert|xpert|biomolekul)\b"),
                ("btap", r"\b(?:bta\s*(?:\+|positif|pos))\b"),
                ("btan", r"\b(?:bta\s*(?:-|negatif|neg))\b"),
                ("miel", r"\b(?:mielopati|myelopathy)\b"),
                ("enam", r"\b(?:email|enamel)\b"),
                ("dent", r"\b(?:dentin|dentine)\b"),
            ):
                if re.search(pat, cl_low) and not re.search(pat, dl_low):
                    tags.append(label)
            _, clin_fdi = split_dental_fdi_notation(clin_txt)
            if clin_fdi:
                tags.append(f"fdi{clin_fdi[0]}")
            if is_hf_chf_adhf_diagnosa(diag_txt):
                ef_tag_val = extract_echo_ef_value(clinical_context=clin_txt)
                if ef_tag_val is not None:
                    tags.append("ef_gt50" if ef_tag_val > 50.0 else "ef_le50")
            return "|".join(tags)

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
            for idx, row in enumerate(entry.get(list_name) or []):
                teks = (row.get(text_field) or "").strip()
                existing_code = (row.get(code_field) or "").strip()
                is_merged = _is_merged_or_unsplit_text(teks, sistem=sistem) and row.get("sumber") != "ai"
                needs_upgrade = _needs_row_upgrade(teks, existing_code, sistem, sep_is_preg, age_ctx=age_ctx, is_rehab=sep_is_rehab)
                invalid_db = (sistem == "ICD10" and row.get("icd10_valid_db") is False) or (
                    sistem == "ICD9" and row.get("icd9_valid_db") is False
                )
                if not teks or teks == "-":
                    continue
                # Rehab Medik & explicit doctor ICD-9 codes never use AI: validate directly against icd9.db
                if sistem == "ICD9" and (
                    sep_is_rehab
                    or is_rehab_context_text(row.get("poli"))
                    or "(rehab medik)" in teks.lower()
                    or (row.get("sumber") == "teks_dokter" and existing_code)
                ):
                    rehab_icd9_validate_mr_ids.add(mr.id)
                    continue
                if existing_code and not overwrite_existing and not is_merged and not needs_upgrade and not invalid_db:
                    continue
                trig_tag = _clinical_trigger_tag(teks, clinical_ctx_txt) if sistem == "ICD10" else ""
                ctx_tag = "|".join(p for p in (base_ctx_tag, trig_tag) if p)
                key = _normalize_term_key(sistem, teks, context_tag=ctx_tag)
                poli_val = row.get("poli") or ""
                pending_slots.append((mr, entry, list_name, idx, sistem, teks, poli_val, key))
                cached_pair = raw_cache_map.get(key)
                stale_cache = bool(
                    cached_pair and _needs_row_upgrade(teks, cached_pair[0], sistem, sep_is_preg, age_ctx=age_ctx, is_rehab=sep_is_rehab)
                )
                if cached_pair and not overwrite_existing and not stale_cache:
                    cache_hits += 1
                elif cached_pair and overwrite_existing:
                    # Only reuse cache on overwrite if not forced to re-split or upgrade dagger/Chapter XV
                    _, desc_c = cached_pair
                    if (not is_merged or desc_c.startswith(_SPLIT_CACHE_PREFIX)) and not stale_cache:
                        cache_hits += 1
                    else:
                        _enqueue_uncached(
                            key, sistem, teks, poli_val, sep_is_preg,
                            age_ctx=age_ctx, is_rehab=sep_is_rehab, clinical_str=clinical_ctx_txt,
                        )
                else:
                    _enqueue_uncached(
                        key, sistem, teks, poli_val, sep_is_preg,
                        age_ctx=age_ctx, is_rehab=sep_is_rehab, clinical_str=clinical_ctx_txt,
                    )

    uncached_list = list(unique_uncached.values())
    tokens_used = 0
    # Batch complex merged diagnoses in groups of 4 and standard items in groups of AI_BATCH_SIZE,
    # running chunks concurrently so collective coding completes in a few parallel round-trips.
    chunks: List[List[Dict[str, Any]]] = []
    cur_complex: List[Dict[str, Any]] = []
    cur_normal: List[Dict[str, Any]] = []
    max_batch = max(4, int(settings.AI_BATCH_SIZE or 12))
    for it in uncached_list:
        is_complex = _is_merged_or_unsplit_text(it["teks"], sistem=it["sistem"]) or len(it["teks"]) > 150
        if is_complex:
            cur_complex.append(it)
            if len(cur_complex) >= 4:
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
    if len(chunks) <= 1:
        for ch in chunks:
            res_map, ch_tok = _call_ai_batch(ch)
            chunk_results.append((ch, res_map, ch_tok))
    else:
        with ThreadPoolExecutor(max_workers=min(8, len(chunks))) as pool:
            futs = [(ch, pool.submit(_call_ai_batch, ch)) for ch in chunks]
            for ch, fut in futs:
                try:
                    res_map, ch_tok = fut.result()
                    chunk_results.append((ch, res_map, ch_tok))
                except Exception as ch_exc:
                    chunk_errors.append(str(ch_exc))
        if not chunk_results and chunk_errors:
            raise ValueError(chunk_errors[0])

    for chunk, res_map, chunk_tokens in chunk_results:
        tokens_used += int(chunk_tokens or 0)
        for item in chunk:
            hit = res_map.get(item["idx"])
            if not hit:
                continue
            items_list = _normalize_ai_hit(hit, item["teks"])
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
    }

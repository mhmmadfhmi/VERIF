import re
from typing import Any, Dict, List, Optional, Tuple


# Kamus pemetaan istilah klinis Indonesia / singkatan RS ke ICD-10
ICD10_RULES: List[Tuple[List[str], str, str]] = [
    (["bph", "benign prostatic", "hiperplasia prostat"], "N40", "Benign prostatic hyperplasia"),
    (["delayed speech", "speech delayed", "terlambat bicara"], "F80.9", "Developmental disorder of speech and language"),
    (["omsk", "chronic suppurative otitis media", "otitis media supuratif"], "H66.3", "Other chronic suppurative otitis media"),
    (["lbp", "low back pain", "nyeri punggung bawah"], "M54.5", "Low back pain"),
    (["dispepsia", "dyspepsia", "maagh", "nyeri ulu hati"], "K30", "Functional dyspepsia"),
    (["hypertensive heart disease", "penyakit jantung hipertensi"], "I11.9", "Hypertensive heart disease"),
    (["chf", "gagal jantung", "heart failure", "dekompensasi kordis"], "I50.0", "Congestive heart failure"),
    (["cad", "coronary artery", "penyakit jantung koroner", "angina"], "I25.1", "Atherosclerotic heart disease"),
    (["ppok", "copd", "penyakit paru obstruktif"], "J44.9", "Chronic obstructive pulmonary disease"),
    (["pneumonia", "bronkopneumonia"], "J18.9", "Pneumonia, unspecified"),
    (["sepsis", "septicemia"], "A41.9", "Sepsis, unspecified"),
    (["hipertensi", "hypertension", "ht"], "I10", "Essential (primary) hypertension"),
    (["nefropati diabetik", "dm dengan komplikasi ginjal"], "E11.2", "Type 2 diabetes mellitus with kidney complications"),
    (["diabetes", "dm tipe 2", "hiperglikemia"], "E11.9", "Type 2 diabetes mellitus without complications"),
    (["dislipidemia", "hiperkolesterolemia", "kolesterol tinggi"], "E78.5", "Hyperlipidaemia, unspecified"),
    (["hipertiroid", "tirotoksikosis"], "E05.9", "Thyrotoxicosis, unspecified"),
    (["dhf", "dengue", "dbd", "demam berdarah"], "A91", "Dengue haemorrhagic fever"),
    (["apendisitis", "appendicitis", "usus buntu"], "K35.8", "Other and unspecified acute appendicitis"),
    (["ckd", "gagal ginjal kronis", "chronic kidney"], "N18.9", "Chronic kidney disease"),
    (["aki", "gagal ginjal akut"], "N17.9", "Acute kidney failure"),
    (["hipokalemia"], "E87.6", "Hypokalaemia"),
    (["edema paru", "pulmonary edema"], "J81", "Pulmonary oedema"),
    (["ispa", "infeksi saluran pernapasan"], "J06.9", "Acute upper respiratory infection"),
    (["gastroenteritis", "diare", "gea"], "A09", "Infectious gastroenteritis and colitis"),
    (["stroke iskemik", "infark serebri", "cva infark"], "I63.9", "Cerebral infarction"),
    (["asma", "asthma"], "J45.9", "Asthma, unspecified"),
    (["tb paru", "tuberkulosis"], "A15.0", "Tuberculosis of lung"),
    (["isk", "infeksi saluran kemih"], "N39.0", "Urinary tract infection"),
    (["anemia"], "D64.9", "Anaemia, unspecified"),
    (["gastritis"], "K29.7", "Gastritis, unspecified"),
    (["vertigo"], "R42", "Dizziness and giddiness"),
    (["katarak"], "H26.9", "Cataract, unspecified"),
    (["gangguan mental organik", "organic mental disorder", "gmo"], "F09", "Unspecified organic or symptomatic mental disorder"),
    (["artralgia", "nyeri sendi"], "M25.5", "Pain in joint"),
    (["gout", "asam urat", "pirai"], "M10.9", "Gout, unspecified"),
]

# Kamus pemetaan tindakan medis / penunjang ke ICD-9-CM
ICD9_RULES: List[Tuple[List[str], str, str]] = [
    (["usg abd", "usg abdomen", "ultrasonografi"], "88.76", "Diagnostic ultrasound of abdomen and retroperitoneum"),
    (["ekokardiografi", "echocardiography", "echo"], "88.72", "Diagnostic ultrasound of heart"),
    (["hemodialisis", "hd"], "39.95", "Hemodialysis"),
    (["ventilator >= 96", "96.72"], "96.72", "Continuous invasive mechanical ventilation >= 96 hours"),
    (["ventilator", "intubasi"], "96.71", "Continuous invasive mechanical ventilation < 96 hours"),
    (["irigasi"], "96.52", "Irrigation of ear"),
    (["oae", "otoacoustic", "tes pendengaran"], "95.47", "Hearing examination, not otherwise specified"),
    (["terapi wicara", "speech therapy", "meningkatkan komunikasi"], "93.75", "Other speech training and therapy"),
    (["rehab medik", "kedokteran fisik", "fisioterapi"], "93.39", "Other physical therapy"),
    (["foto thorax", "rontgen thorax", "rontgen dada"], "87.44", "Routine chest x-ray"),
    (["ct scan kepala"], "87.03", "Computerized axial tomography of head"),
    (["ekg", "elektrokardiografi"], "89.52", "Electrocardiogram"),
    (["laboratorium", "kimia klinik", "hematologi", "immuno-serologi", "sampling", "- lab", "cek darah"], "90.59", "Microscopic examination of blood / clinical laboratory"),
    (["nebulizer", "inhalasi"], "93.94", "Respiratory medication administered by nebulizer"),
    (["konsul dokter", "konsultasi"], "89.07", "Consultation, described as comprehensive"),
]


def _clean_poli(val: Any) -> str:
    """Keep only the first line of a Poli value so patient names never leak in."""
    if not val:
        return ""
    return str(val).split("\n")[0].strip()


def _clean_diagnosa(val: Any) -> str:
    """Strip redundant 'Diagnosa (Sekunder/Utama):' prefixes left by PDF layout."""
    if not val:
        return ""
    v = str(val).strip()
    cleaned = re.sub(
        r"^\s*(?:Diagnosa(?:\s+(?:Primer|Sekunder|Utama|Banding))?\s*[:\-]\s*)+",
        "",
        v,
        flags=re.IGNORECASE,
    ).strip()
    return cleaned or v


def _tindakan_key(val: str) -> str:
    """Normalize a procedure name by removing trailing parenthetical doctor/poli notes."""
    if not val:
        return ""
    base = val
    # Remove one or more trailing "( ... )" groups (doctor names, unit notes)
    base = re.sub(r"\s*\([^()]*\)\s*$", "", base).strip()
    base = re.sub(r"\s*\([^()]*\)\s*$", "", base).strip()
    return re.sub(r"\s+", " ", base).lower()


def suggest_icd10_for_text(text: str) -> List[Dict[str, str]]:
    """Extract explicit ICD-10 codes or suggest matching ICD-10 codes from clinical text."""
    if not text or not text.strip():
        return []
    src = text.strip()
    found: List[Dict[str, str]] = []
    seen_codes = set()

    # 1. Explicit ICD-10 code already written in text
    for m in re.finditer(r"\b([A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?)\b", src.upper()):
        code = m.group(1)
        if code not in seen_codes:
            seen_codes.add(code)
            found.append({"kode": code, "deskripsi": "Terdeteksi langsung di rekam medis", "sumber": "ekstrak"})

    # 2. Dictionary clinical term matching
    low = src.lower()
    for keywords, code, desc in ICD10_RULES:
        if any(re.search(rf"\b{re.escape(kw)}\b", low) if len(kw) <= 4 else kw in low for kw in keywords):
            if code not in seen_codes:
                seen_codes.add(code)
                found.append({"kode": code, "deskripsi": desc, "sumber": "kamus_ai"})

    return found


def suggest_icd9_for_text(text: str) -> List[Dict[str, str]]:
    """Extract explicit ICD-9-CM codes or suggest matching ICD-9-CM codes from procedure text."""
    if not text or not text.strip():
        return []
    src = text.strip()
    found: List[Dict[str, str]] = []
    seen_codes = set()

    # 1. Explicit ICD-9 code already written in text (exclude money/dates via context)
    for m in re.finditer(r"\b([0-9]{2}\.[0-9]{1,2})\b", src):
        code = m.group(1)
        if code not in seen_codes:
            seen_codes.add(code)
            found.append({"kode": code, "deskripsi": "Terdeteksi langsung di rekam medis", "sumber": "ekstrak"})

    # 2. Dictionary clinical procedure matching
    low = src.lower()
    for keywords, code, desc in ICD9_RULES:
        if any(kw in low for kw in keywords):
            if code not in seen_codes:
                seen_codes.add(code)
                found.append({"kode": code, "deskripsi": desc, "sumber": "kamus_ai"})

    return found


def build_koding_entry(mr_check: Any) -> Dict[str, Any]:
    """
    Build a structured Koding item strictly from a MedicalRecordCheck record:
    no_sep, poliklinik, diagnosa (+ ICD-10 beside each diagnosa), tindakan (+ ICD-9 beside each tindakan).
    When consultation / 2+ Pengkajian Harian sheets exist, output up to 2 diagnoses paired with each Poliklinik.
    """
    meta = mr_check.extracted_metadata or {}
    override = meta.get("koding_override") or {}
    pm_list = meta.get("pengkajian_medis_list") or []
    pm_single = meta.get("pengkajian_medis") or {}
    konsul = meta.get("konsultasi_info") or {}
    rincian_items = meta.get("rincian_items") or []
    penunjang = meta.get("penunjang_info") or {}

    diagnosa_rows: List[Dict[str, str]] = []
    tindakan_rows: List[Dict[str, str]] = []
    seen_diag_pairs = set()
    tind_index: Dict[str, int] = {}

    def _add_tindakan(poli: str, tindakan: str) -> None:
        nama = (tindakan or "").strip()
        if not nama:
            return
        key = _tindakan_key(nama)
        if key in tind_index:
            # Prefer the more detailed variant (e.g. one carrying the doctor name)
            idx = tind_index[key]
            if len(nama) > len(tindakan_rows[idx]["tindakan"]):
                s9 = suggest_icd9_for_text(f"{poli} {nama}")
                tindakan_rows[idx] = {
                    "poli": poli,
                    "tindakan": nama,
                    "icd9": ", ".join(dict.fromkeys(s["kode"] for s in s9)) if s9 else "",
                    "deskripsi_icd9": s9[0]["deskripsi"] if s9 else "",
                }
            return
        s9 = suggest_icd9_for_text(f"{poli} {nama}")
        tind_index[key] = len(tindakan_rows)
        tindakan_rows.append({
            "poli": poli,
            "tindakan": nama,
            "icd9": ", ".join(dict.fromkeys(s["kode"] for s in s9)) if s9 else "",
            "deskripsi_icd9": s9[0]["deskripsi"] if s9 else "",
        })

    # Build diagnosis rows (up to 2 when consultation / 2 pengkajian sheets exist)
    if len(pm_list) >= 2:
        for idx, sheet in enumerate(pm_list[:2]):
            poli = _clean_poli(sheet.get("poli") or meta.get("poli_pdf") or f"Poliklinik {idx + 1}")
            diag_txt = _clean_diagnosa(sheet.get("diagnosis_a") or "")
            if not diag_txt and idx == 1 and meta.get("diagnosa_sep_pdf"):
                diag_txt = _clean_diagnosa(meta.get("diagnosa_sep_pdf", ""))
            if not diag_txt:
                diag_txt = _clean_diagnosa(meta.get("diagnosa_sep_pdf") or meta.get("diagnosa_pengkajian_pdf") or "-")
            sugg = suggest_icd10_for_text(diag_txt)
            # If sheet had secondary diagnoses like OMSK alongside speech delayed, also check full context
            if idx == 1 and meta.get("diagnosa_sep_pdf") and not any(s["kode"] in meta.get("diagnosa_sep_pdf", "") for s in sugg):
                sugg = suggest_icd10_for_text(meta.get("diagnosa_sep_pdf", "")) + sugg
            kode_icd10 = ", ".join(dict.fromkeys(s["kode"] for s in sugg)) if sugg else ""
            diagnosa_rows.append({
                "poli": poli,
                "diagnosa": diag_txt,
                "icd10": kode_icd10,
                "deskripsi_icd10": sugg[0]["deskripsi"] if sugg else "",
            })
            tugas_tind = (sheet.get("tindakan") or "").strip()
            if tugas_tind:
                _add_tindakan(poli, tugas_tind)
    else:
        poli_1 = _clean_poli(pm_single.get("poli") or meta.get("poli_pdf") or konsul.get("poli_asal") or "-")
        diag_1 = _clean_diagnosa(pm_single.get("diagnosis_a") or meta.get("diagnosa_pengkajian_pdf") or meta.get("diagnosa_sep_pdf") or "-")
        sugg_1 = suggest_icd10_for_text(diag_1)
        if not sugg_1 and meta.get("diagnosa_sep_pdf"):
            sugg_1 = suggest_icd10_for_text(meta.get("diagnosa_sep_pdf", ""))
        diagnosa_rows.append({
            "poli": poli_1,
            "diagnosa": diag_1,
            "icd10": ", ".join(dict.fromkeys(s["kode"] for s in sugg_1)) if sugg_1 else "",
            "deskripsi_icd10": sugg_1[0]["deskripsi"] if sugg_1 else "",
        })
        seen_diag_pairs.add((poli_1.lower(), diag_1.lower()))

        # If Konsultasi exists on a 1-sheet Pengkajian, add the 2nd consult Poliklinik + Diagnosa
        if konsul.get("ada") and (konsul.get("poli_tujuan") or konsul.get("hasil_konsul")):
            poli_2 = _clean_poli(konsul.get("poli_tujuan") or "Poli Konsulan")
            diag_2 = _clean_diagnosa(konsul.get("hasil_konsul") or meta.get("diagnosa_sep_pdf") or diag_1)
            if (poli_2.lower(), diag_2.lower()) not in seen_diag_pairs:
                sugg_2 = suggest_icd10_for_text(diag_2)
                diagnosa_rows.append({
                    "poli": poli_2,
                    "diagnosa": diag_2,
                    "icd10": ", ".join(dict.fromkeys(s["kode"] for s in sugg_2)) if sugg_2 else "",
                    "deskripsi_icd10": sugg_2[0]["deskripsi"] if sugg_2 else "",
                })

        tind_1 = (pm_single.get("tindakan") or meta.get("tindakan_pdf") or "").strip()
        if tind_1:
            _add_tindakan(poli_1, tind_1)

    # Add clinically meaningful procedures from Rincian Biaya & Penunjang (exclude pharmacy/obat rows)
    for rit in rincian_items:
        unit = _clean_poli(rit.get("unit") or "")
        nama = (rit.get("nama_item") or "").strip()
        if not nama or "depo obat" in unit.lower() or "tab" in nama.lower():
            continue
        _add_tindakan(unit or (diagnosa_rows[0]["poli"] if diagnosa_rows else "-"), nama)

    if not tindakan_rows and penunjang.get("ada") and penunjang.get("jenis"):
        _add_tindakan(
            diagnosa_rows[0]["poli"] if diagnosa_rows else "-",
            penunjang.get("jenis", ""),
        )

    # Apply manual koding override if saved by Admin
    if override.get("diagnosa_rows"):
        diagnosa_rows = override["diagnosa_rows"]
    if override.get("tindakan_rows"):
        tindakan_rows = override["tindakan_rows"]

    poliklinik_list = list(dict.fromkeys(d["poli"] for d in diagnosa_rows if d.get("poli") and d["poli"] != "-"))

    return {
        "id": mr_check.id,
        "periode": mr_check.periode,
        "no_sep": mr_check.no_sep,
        "is_konsul": len(diagnosa_rows) > 1 or bool(konsul.get("ada")),
        "poliklinik": poliklinik_list or [diagnosa_rows[0]["poli"] if diagnosa_rows else "-"],
        "diagnosa_rows": diagnosa_rows,
        "tindakan_rows": tindakan_rows,
    }

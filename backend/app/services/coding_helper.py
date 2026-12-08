from datetime import datetime
import re
from typing import Any, Dict, List, Optional, Tuple

from app.services.icd_dictionary import suggest_from_icd_refs


# Kamus pemetaan istilah klinis Indonesia / singkatan RS ke ICD-10
ICD10_RULES: List[Tuple[List[str], str, str]] = [
    (["bph", "benign prostatic", "hiperplasia prostat"], "N40", "Benign prostatic hyperplasia"),
    (["delayed speech", "speech delayed", "terlambat bicara"], "F80.9", "Developmental disorder of speech and language"),
    (["omsk", "chronic suppurative otitis media", "otitis media supuratif"], "H66.3", "Other chronic suppurative otitis media"),
    (["lbp", "low back pain", "nyeri punggung bawah"], "M54.5", "Low back pain"),
    (["dispepsia", "dyspepsia", "maagh", "nyeri ulu hati"], "K30", "Functional dyspepsia"),
    (["hhd", "hypertensive heart disease", "penyakit jantung hipertensi"], "I11.9", "Hypertensive heart disease"),
    (["oa genu", "osteoarthritis genu", "gonarthrosis", "oa lutut"], "M17.0", "Primary gonarthrosis, bilateral"),
    (["sciatica", "ischialgia"], "M54.3", "Sciatica"),
    (["emfisema", "emphysema"], "J43.9", "Emphysema, unspecified"),
    (["chf", "gagal jantung", "heart failure", "dekompensasi kordis"], "I50.0", "Congestive heart failure"),
    (["cad", "coronary artery", "penyakit jantung koroner", "angina"], "I25.1", "Atherosclerotic heart disease"),
    (["ppok", "copd", "penyakit paru obstruktif"], "J44.9", "Chronic obstructive pulmonary disease"),
    (["pneumonia", "bronkopneumonia"], "J18.9", "Pneumonia, unspecified"),
    (["sepsis", "septicemia"], "A41.9", "Sepsis, unspecified"),
    (["hipertensi", "hypertension", "ht"], "I10", "Essential (primary) hypertension"),
    (
        [
            "dm neuropati",
            "neuropati diabetik",
            "polineuropati diabetik",
            "diabetic neuropathy",
            "diabetic polyneuropathy",
            "dm dengan neuropati",
            "diabetes neuropati",
        ],
        "E11.4† G63.2*",
        "Type 2 diabetes mellitus with neurological complications (diabetic polyneuropathy)",
    ),
    (
        [
            "dm retinopati",
            "retinopati diabetik",
            "diabetic retinopathy",
            "dm dengan retinopati",
            "diabetes retinopati",
        ],
        "E11.3† H36.0*",
        "Type 2 diabetes mellitus with ophthalmic complications (diabetic retinopathy)",
    ),
    (
        [
            "dm katarak",
            "katarak diabetik",
            "diabetic cataract",
            "dm dengan katarak",
        ],
        "E11.3† H28.0*",
        "Type 2 diabetes mellitus with ophthalmic complications (diabetic cataract)",
    ),
    (
        [
            "dm nefropati",
            "nefropati diabetik",
            "diabetic nephropathy",
            "dm dengan komplikasi ginjal",
            "dm dengan nefropati",
        ],
        "E11.2† N08.3*",
        "Type 2 diabetes mellitus with renal complications (glomerular disorders in diabetes)",
    ),
    (
        [
            "dm angiopati",
            "angiopati diabetik",
            "diabetic angiopathy",
            "angiopati perifer diabetik",
        ],
        "E11.5† I79.2*",
        "Type 2 diabetes mellitus with peripheral circulatory complications (diabetic angiopathy)",
    ),
    (
        [
            "tb meningitis",
            "meningitis tb",
            "meningitis tuberkulosis",
            "tuberculous meningitis",
        ],
        "A17.0† G01*",
        "Tuberculous meningitis",
    ),
    (
        [
            "spondylitis tb",
            "spondilitis tb",
            "tb tulang belakang",
            "pott disease",
        ],
        "A18.0† M49.0*",
        "Tuberculosis of spine",
    ),
    (
        [
            "anemia pada ckd",
            "anemia renal",
            "anemia penyakit kronis",
            "anemia on ckd",
            "anemia ec ckd",
        ],
        "N18.9† D63.8*",
        "Anaemia in chronic kidney disease",
    ),
    (["diabetes mellitus", "diabetes", "dm tipe 2", "dm ii", "dm type 2", "dm", "hiperglikemia"], "E11.9", "Type 2 diabetes mellitus without complications"),
    (["lower abdominal pain", "nyeri perut bawah", "nyeri abdomen", "abdominal pain", "nyeri perut"], "R10.4", "Other and unspecified abdominal pain"),
    (["nyeri epigastrium", "epigastric pain"], "R10.1", "Pain localized to upper abdomen"),
    (["cml", "chronic myeloid leukemia"], "C92.1", "Chronic myeloid leukaemia, BCR/ABL-positive"),
    (["febris", "demam"], "R50.9", "Fever, unspecified"),
    (["tia", "transient ischaemic attack"], "G45.9", "Transient cerebral ischaemic attack, unspecified"),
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
    (["treadmill", "stress test"], "89.41", "Cardiovascular stress test using treadmill"),
    (["funduskopi", "oftalmoskop", "ophthalmoscopy"], "16.21", "Ophthalmoscopy"),
    (["benda asing kornea", "foreign body cornea", "corpus alienum kornea"], "98.21", "Removal of superficial foreign body from eye without incision"),
    (["t3", "t4", "tsh", "radioimmunoassay", "laboratorium", "kimia klinik", "hematologi", "immuno-serologi", "sampling", "- lab", "cek darah"], "90.59", "Microscopic examination of blood / clinical laboratory"),
    (["vena seksi", "venous cutdown"], "38.94", "Venous cutdown"),
    (["revisi av shunt", "repair av shunt", "av shunt"], "39.42", "Revision of arteriovenous shunt for renal dialysis"),
    (["enukleasi kista", "kista radikuler", "kista gigi"], "24.4", "Excision of dental lesion of jaw"),
    (["rehecting", "hecting ulang", "jahit ulang luka"], "86.59", "Closure of skin and subcutaneous tissue of other sites"),
    (["induksi obat", "induksi persalinan", "oksitosin", "misoprostol"], "73.4", "Medical induction of labor"),
    (["tubektomi", "mow", "sterilisasi"], "66.39", "Other bilateral destruction or occlusion of fallopian tubes"),
    (["nebulizer", "inhalasi"], "93.94", "Respiratory medication administered by nebulizer"),
    (["konsul dokter", "konsultasi"], "89.07", "Consultation, described as comprehensive"),
]


def _clean_poli(val: Any) -> str:
    """Keep only the first line of a Poli value so patient names never leak in."""
    if not val:
        return ""
    return str(val).split("\n")[0].strip()


SINGKATAN_DIAGNOSA = sorted(
    [
        "STEMI", "NSTEMI", "GERD", "ISPA", "PPOK", "COPD", "OMSK", "BPH",
        "CHF", "CAD", "CKD", "HHD", "DHF", "SLE", "CVD", "AMI", "UAP",
        "LBP", "HNP", "CTS", "ISK", "OA", "RA", "HF", "HT", "DM", "TB", "AF",
    ],
    key=len,
    reverse=True,
)

_ABBR_BOUNDARY_RE = re.compile(
    r"(?<=[a-z])(?=(?:OA|DM|HT|TB|LBP|CHF|PPOK|CAD|CKD|HHD|DHF|OMSK|BPH|GERD|ISK|ISPA|ACS|CVD|HNP|CTS)(?![a-zA-Z]))"
    r"|(?<=[a-z]{3})(?=[A-Z][a-z]{3,})"
)


def _split_upper_abbreviations(token: str) -> List[str]:
    """Split merged uppercase medical abbreviations like 'LBPOA' -> ['LBP', 'OA'], 'CHFPPOK' -> ['CHF', 'PPOK']."""
    if not (token.isupper() and token.isalpha() and len(token) >= 4):
        return [token]
    memo: Dict[str, Optional[List[str]]] = {}

    def _solve(rem: str) -> Optional[List[str]]:
        if not rem:
            return []
        if rem in memo:
            return memo[rem]
        for abbr in SINGKATAN_DIAGNOSA:
            if rem.startswith(abbr):
                rest = _solve(rem[len(abbr):])
                if rest is not None:
                    memo[rem] = [abbr] + rest
                    return memo[rem]
        memo[rem] = None
        return None

    parts = _solve(token)
    return parts if parts and len(parts) > 1 else [token]


def split_merged_diagnosa(val: Any) -> str:
    """Clean 'Diagnosa :' prefixes and split merged diagnoses such as 'LBPOA Genu' or 'SciaticaOA genu'."""
    if not val:
        return ""
    raw_lines = [ln.strip() for ln in str(val).splitlines() if ln.strip()]
    out_parts: List[str] = []
    seen_lower = set()

    for ln in raw_lines:
        cleaned = re.sub(
            r"^\s*(?:Diagnosa(?:\s+(?:Primer|Sekunder|Utama|Tambahan|Awal|Kerja|Banding))?\s*[:\-]\s*)+",
            "",
            ln,
            flags=re.IGNORECASE,
        ).strip(" ;,-")
        if not cleaned or cleaned.lower().startswith("jam"):
            continue
        # Insert separator between lowercase end and uppercase diagnosis/abbreviation (e.g. SciaticaOA -> Sciatica ; OA)
        cleaned = _ABBR_BOUNDARY_RE.sub(" ; ", cleaned)
        for seg in re.split(r"\s*;\s*|\s+\+\s*", cleaned):
            seg = seg.strip(" ;,-")
            if not seg:
                continue
            words = seg.split()
            if words and words[0].isupper() and words[0].isalpha() and len(words[0]) >= 4:
                split_first = _split_upper_abbreviations(words[0])
                if len(split_first) > 1:
                    tail = " ".join(words[1:]).strip()
                    for idx_p, abbr in enumerate(split_first):
                        piece = f"{abbr} {tail}".strip() if (idx_p == len(split_first) - 1 and tail) else abbr
                        if piece.lower() not in seen_lower:
                            seen_lower.add(piece.lower())
                            out_parts.append(piece)
                    continue
            if seg.lower() not in seen_lower:
                seen_lower.add(seg.lower())
                out_parts.append(seg)

    return " ; ".join(out_parts) if out_parts else str(val).strip()


def _clean_diagnosa(val: Any) -> str:
    return split_merged_diagnosa(val)


def _split_tindakan_items(raw_tind: str) -> List[str]:
    """Split semicolon/newline-joined Pengkajian Tindakan text into individual procedure items."""
    if not raw_tind or not raw_tind.strip():
        return []
    parts = re.split(r"\s*;\s*|\n+", raw_tind.strip())
    items: List[str] = []
    for p in parts:
        item = re.sub(r"^\s*[-•]+\s*", "", p).strip()
        if item and item not in {"-", "--"}:
            items.append(item)
    return items


def _tindakan_key(val: str) -> str:
    """Normalize a procedure name by removing trailing parenthetical doctor/poli notes."""
    if not val:
        return ""
    base = val
    # Remove one or more trailing "( ... )" groups (doctor names, unit notes)
    base = re.sub(r"\s*\([^()]*\)\s*$", "", base).strip()
    base = re.sub(r"\s*\([^()]*\)\s*$", "", base).strip()
    return re.sub(r"\s+", " ", base).lower()


def _suggest_icd10_single_segment(
    src: str,
    ref_by_code: Dict[str, str],
    extra_refs: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, str]]:
    """Suggest ICD-10 codes for a single diagnosis segment."""
    seg = (src or "").strip()
    if not seg or seg == "-":
        return []
    found: List[Dict[str, str]] = []
    seen_codes = set()

    # 1. Explicit ICD-10 code already written in text (including dagger † / + and asterisk *)
    explicit_tokens: List[str] = []
    for m in re.finditer(r"\b([A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?(?:[†+*])?)(?![A-Z0-9])", seg.upper()):
        tok = m.group(1)
        if tok.endswith("+"):
            tok = tok[:-1] + "†"
        explicit_tokens.append(tok)

    # Combine adjacent dagger + asterisk explicit pair (e.g. E11.4† G63.2*) into one dual code string
    merged_explicit: List[str] = []
    i = 0
    while i < len(explicit_tokens):
        cur = explicit_tokens[i]
        if cur.endswith("†") and i + 1 < len(explicit_tokens) and explicit_tokens[i + 1].endswith("*"):
            merged_explicit.append(f"{cur} {explicit_tokens[i + 1]}")
            i += 2
        else:
            merged_explicit.append(cur)
            i += 1

    for code in merged_explicit:
        if code not in seen_codes:
            seen_codes.add(code)
            base_lookup = code.split()[0].rstrip("†+*")
            found.append({
                "kode": code,
                "deskripsi": ref_by_code.get(code) or ref_by_code.get(base_lookup) or "Terdeteksi langsung di rekam medis",
                "sumber": "ekstrak",
            })

    # 2. Dictionary clinical term matching (local Indonesian rules)
    low = seg.lower()
    for keywords, code, desc in ICD10_RULES:
        if any(re.search(rf"\b{re.escape(kw)}\b", low) if len(kw) <= 4 else kw in low for kw in keywords):
            # Avoid appending generic standalone fallbacks when a more specific dagger/asterisk combination already matched
            if code == "E11.9" and any(c.startswith(("E10", "E11", "E12", "E13", "E14")) for c in seen_codes):
                continue
            if code == "A15.0" and any(c.startswith(("A17", "A18")) for c in seen_codes):
                continue
            if code == "H26.9" and any("H28" in c for c in seen_codes):
                continue
            if code in {"N18.9", "D64.9"} and any("†" in c or "*" in c for c in seen_codes):
                continue
            if code not in seen_codes:
                seen_codes.add(code)
                found.append({"kode": code, "deskripsi": ref_by_code.get(code, desc), "sumber": "kamus_ai"})

    # 3. Fallback to imported PDF/CSV/JSON ICD-10 dictionary when no match yet for this segment
    if not found and extra_refs:
        for ref_hit in suggest_from_icd_refs(seg, extra_refs, limit=1):
            if ref_hit["kode"] not in seen_codes:
                seen_codes.add(ref_hit["kode"])
                found.append(ref_hit)

    return found


def suggest_icd10_for_text(
    text: str,
    extra_refs: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, str]]:
    """Extract explicit ICD-10 codes or suggest matching ICD-10 codes per diagnosis segment."""
    if not text or not text.strip():
        return []
    ref_by_code = {r["kode"]: r["deskripsi"] for r in extra_refs} if extra_refs else {}
    segments = [s.strip() for s in re.split(r"\s*;\s*|\n+", text.strip()) if s.strip()]
    if not segments:
        return []

    combined: List[Dict[str, str]] = []
    seen_codes = set()
    for seg in segments:
        for hit in _suggest_icd10_single_segment(seg, ref_by_code, extra_refs=extra_refs):
            if hit["kode"] not in seen_codes:
                seen_codes.add(hit["kode"])
                combined.append(hit)
    return combined


def suggest_icd9_for_text(
    text: str,
    extra_refs: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, str]]:
    """Extract explicit ICD-9-CM codes or suggest matching ICD-9-CM codes from procedure text & imported dictionary."""
    if not text or not text.strip():
        return []
    src = text.strip()
    found: List[Dict[str, str]] = []
    seen_codes = set()
    ref_by_code = {r["kode"]: r["deskripsi"] for r in extra_refs} if extra_refs else {}

    # 1. Explicit ICD-9-CM (+ IM) code already written in text
    for m in re.finditer(r"\b([0-9]{2}\.[0-9]{1,3}(?:\.[0-9A-Z]{1,2})?)\b", src.upper()):
        code = m.group(1)
        if code not in seen_codes:
            seen_codes.add(code)
            found.append({
                "kode": code,
                "deskripsi": ref_by_code.get(code, "Terdeteksi langsung di rekam medis"),
                "sumber": "ekstrak",
            })

    # 2. Dictionary clinical procedure matching
    low = src.lower()
    for keywords, code, desc in ICD9_RULES:
        if any(kw in low for kw in keywords):
            if code not in seen_codes:
                seen_codes.add(code)
                found.append({"kode": code, "deskripsi": ref_by_code.get(code, desc), "sumber": "kamus_ai"})

    # 3. Fallback to imported PDF/CSV/JSON ICD-9 dictionary when no match yet
    if not found and extra_refs:
        for ref_hit in suggest_from_icd_refs(src, extra_refs, limit=1):
            if ref_hit["kode"] not in seen_codes:
                seen_codes.add(ref_hit["kode"])
                found.append(ref_hit)

    return found


def build_koding_entry(
    mr_check: Any,
    icd10_refs: Optional[List[Dict[str, Any]]] = None,
    icd9_refs: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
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
        # Match ICD-9 against the procedure name itself (strip non-code parenthetical unit/doctor notes),
        # never the Poliklinik name, so clinic names like "Poli Rehab Medik" don't force 93.39.
        clean_proc_name = re.sub(r"\s*\((?![0-9]{2}\.[0-9]{1,3}(?:\.[0-9A-Z]{1,2})?\))[^()]*\)", " ", nama).strip() or nama
        key = _tindakan_key(nama)
        if key in tind_index:
            # Prefer the more detailed variant (e.g. one carrying the doctor name)
            idx = tind_index[key]
            if len(nama) > len(tindakan_rows[idx]["tindakan"]):
                s9 = suggest_icd9_for_text(clean_proc_name, extra_refs=icd9_refs)
                tindakan_rows[idx] = {
                    "poli": poli,
                    "tindakan": nama,
                    "icd9": ", ".join(dict.fromkeys(s["kode"] for s in s9)) if s9 else "",
                    "deskripsi_icd9": s9[0]["deskripsi"] if s9 else "",
                }
            return
        s9 = suggest_icd9_for_text(clean_proc_name, extra_refs=icd9_refs)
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
            sugg = suggest_icd10_for_text(diag_txt, extra_refs=icd10_refs)
            if not sugg and idx == 1 and meta.get("diagnosa_sep_pdf"):
                sugg = suggest_icd10_for_text(meta.get("diagnosa_sep_pdf", ""), extra_refs=icd10_refs)
            kode_icd10 = ", ".join(dict.fromkeys(s["kode"] for s in sugg)) if sugg else ""
            diagnosa_rows.append({
                "poli": poli,
                "diagnosa": diag_txt,
                "icd10": kode_icd10,
                "deskripsi_icd10": sugg[0]["deskripsi"] if sugg else "",
            })
            tugas_tind = (sheet.get("tindakan") or "").strip()
            for t_item in _split_tindakan_items(tugas_tind):
                _add_tindakan(poli, t_item)
    else:
        poli_1 = _clean_poli(pm_single.get("poli") or meta.get("poli_pdf") or konsul.get("poli_asal") or "-")
        diag_1 = _clean_diagnosa(pm_single.get("diagnosis_a") or meta.get("diagnosa_pengkajian_pdf") or meta.get("diagnosa_sep_pdf") or "-")
        sugg_1 = suggest_icd10_for_text(diag_1, extra_refs=icd10_refs)
        if not sugg_1 and meta.get("diagnosa_sep_pdf"):
            sugg_1 = suggest_icd10_for_text(meta.get("diagnosa_sep_pdf", ""), extra_refs=icd10_refs)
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
                sugg_2 = suggest_icd10_for_text(diag_2, extra_refs=icd10_refs)
                diagnosa_rows.append({
                    "poli": poli_2,
                    "diagnosa": diag_2,
                    "icd10": ", ".join(dict.fromkeys(s["kode"] for s in sugg_2)) if sugg_2 else "",
                    "deskripsi_icd10": sugg_2[0]["deskripsi"] if sugg_2 else "",
                })

        tind_1 = (pm_single.get("tindakan") or meta.get("tindakan_pdf") or "").strip()
        for t_item in _split_tindakan_items(tind_1):
            _add_tindakan(poli_1, t_item)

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

    # Apply manual/AI koding override if saved, while keeping merged diagnoses split & Rehab Medik filter clean
    if override.get("diagnosa_rows"):
        diagnosa_rows = [
            {**dr, "diagnosa": split_merged_diagnosa(dr.get("diagnosa", ""))}
            for dr in override["diagnosa_rows"]
        ]
    if override.get("tindakan_rows"):
        ov_tind = override["tindakan_rows"]
        if not meta.get("koding_manual"):
            # Drop legacy unsplit combined rows containing multiple '; - ' procedures
            ov_tind = [
                tr for tr in ov_tind
                if not (";" in (tr.get("tindakan") or "") and " - " in (tr.get("tindakan") or ""))
            ]
        tindakan_rows = ov_tind

    # For Rehab Medik / KFR clinics, keep only procedures tagged with 'Rehab Medik' when present
    # (excludes Konsul Dokter and truncated non-Rehab Medik rows).
    is_rehab_poli = any(
        "rehab" in (d.get("poli") or "").lower() or "kfr" in (d.get("poli") or "").lower()
        for d in diagnosa_rows
    )
    if is_rehab_poli and not meta.get("koding_manual") and any("rehab medik" in (tr.get("tindakan") or "").lower() for tr in tindakan_rows):
        tindakan_rows = [
            tr
            for tr in tindakan_rows
            if "rehab medik" in (tr.get("tindakan") or "").lower()
        ]

    poliklinik_list = list(dict.fromkeys(d["poli"] for d in diagnosa_rows if d.get("poli") and d["poli"] != "-"))

    return {
        "id": mr_check.id,
        "periode": mr_check.periode,
        "no_sep": mr_check.no_sep,
        "is_konsul": len(poliklinik_list) > 1 or bool(konsul.get("ada")),
        "poliklinik": poliklinik_list or [diagnosa_rows[0]["poli"] if diagnosa_rows else "-"],
        "diagnosa_rows": diagnosa_rows,
        "tindakan_rows": tindakan_rows,
    }


def _to_iso_date(val: Any) -> str:
    """Normalize a date string like YYYY-MM-DD or DD-MM-YYYY into YYYY-MM-DD."""
    if not val:
        return ""
    s = str(val).strip()
    if not s or s.lower() in {"nan", "none", "nat", "-"}:
        return ""
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d", "%Y%m%d"):
        try:
            return datetime.strptime(s[:10], fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return ""


def _extract_mr_date_hint(mr_check: Any) -> str:
    meta = getattr(mr_check, "extracted_metadata", None) or {}
    for cand in (
        meta.get("tgl_sep_pdf"),
        (meta.get("pengkajian_medis") or {}).get("tanggal_waktu"),
        meta.get("tanggal_text"),
    ):
        iso = _to_iso_date(cand)
        if iso:
            return iso
    pm_list = meta.get("pengkajian_medis_list") or []
    if pm_list and isinstance(pm_list[0], dict):
        return _to_iso_date(pm_list[0].get("tanggal_waktu"))
    return ""


def resolve_mr_dates(db: Any, facility_id: int, records: List[Any]) -> Dict[int, str]:
    """Resolve YYYY-MM-DD visit/SEP dates for MedicalRecordCheck rows via metadata, V-Claim, or E-Klaim."""
    from app.models import EklaimClaim, VclaimVisit

    date_map: Dict[int, str] = {}
    missing_seps: List[str] = []
    for mr in records:
        iso = _extract_mr_date_hint(mr)
        if iso:
            date_map[mr.id] = iso
        else:
            date_map[mr.id] = ""
            if getattr(mr, "no_sep", None):
                missing_seps.append(mr.no_sep)

    if missing_seps:
        unique_seps = list(dict.fromkeys(missing_seps))
        sep_date: Dict[str, str] = {}
        for no_sep, tgl_sep in (
            db.query(VclaimVisit.no_sep, VclaimVisit.tgl_sep)
            .filter(
                VclaimVisit.facility_id == facility_id,
                VclaimVisit.no_sep.in_(unique_seps),
                VclaimVisit.tgl_sep != "",
            )
            .all()
        ):
            iso = _to_iso_date(tgl_sep)
            if iso and no_sep not in sep_date:
                sep_date[no_sep] = iso

        still_missing = [s for s in unique_seps if s not in sep_date]
        if still_missing:
            for no_sep, tgl_masuk in (
                db.query(EklaimClaim.no_sep, EklaimClaim.tgl_masuk)
                .filter(
                    EklaimClaim.facility_id == facility_id,
                    EklaimClaim.no_sep.in_(still_missing),
                    EklaimClaim.tgl_masuk != "",
                )
                .all()
            ):
                iso = _to_iso_date(tgl_masuk)
                if iso and no_sep not in sep_date:
                    sep_date[no_sep] = iso

        for mr in records:
            if not date_map.get(mr.id) and mr.no_sep in sep_date:
                date_map[mr.id] = sep_date[mr.no_sep]

    return date_map


def filter_mr_by_date_range(
    records: List[Any],
    date_map: Dict[int, str],
    tanggal_awal: Optional[str] = None,
    tanggal_akhir: Optional[str] = None,
) -> List[Any]:
    """Filter MedicalRecordCheck rows against YYYY-MM-DD range (falls back to periode YYYY-MM if no exact day)."""
    t_start = _to_iso_date(tanggal_awal)
    t_end = _to_iso_date(tanggal_akhir)
    if not t_start and not t_end:
        return records

    out: List[Any] = []
    for mr in records:
        dt = date_map.get(mr.id, "")
        if dt:
            if t_start and dt < t_start:
                continue
            if t_end and dt > t_end:
                continue
            out.append(mr)
        else:
            p = (getattr(mr, "periode", "") or "")[:7]
            if t_start and p and p < t_start[:7]:
                continue
            if t_end and p and p > t_end[:7]:
                continue
            if p:
                out.append(mr)
    return out

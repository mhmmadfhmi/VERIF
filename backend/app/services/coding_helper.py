from datetime import datetime
import re
from typing import Any, Dict, List, Optional, Tuple

from app.services.icd_dictionary import suggest_from_icd_refs


# Kamus pemetaan istilah klinis Indonesia / singkatan RS ke ICD-10
ICD10_RULES: List[Tuple[List[str], str, str]] = [
    (["sopt", "sindrom obstruksi pasca tb", "sequele of tb", "sequelae of tb", "sequela tb", "pasca tb", "post tb", "bekas tb"], "B90.9", "Sequelae of respiratory and unspecified tuberculosis"),
    (["susp tb", "suspek tb", "suspect tb", "observasi tb", "obs tb", "susp. tb"], "Z03.0", "Observation for suspected tuberculosis"),
    (["susp", "suspek", "suspect", "observasi", "obs"], "Z03.8", "Observation for other suspected diseases and conditions"),
    (["bph", "benign prostatic", "hiperplasia prostat"], "N40", "Benign prostatic hyperplasia"),
    (["gbe"], "F80.1", "Expressive language disorder"),
    (["gbre"], "F80.2", "Receptive language disorder"),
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
    (["bronkitis akut", "bronkhitis akut"], "J20.9", "Acute bronchitis, unspecified"),
    (["disentri", "dysentery"], "A09.9", "Other gastroenteritis and colitis of infectious and unspecified origin"),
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
    (["usg obstetri", "usg kebidanan", "usg dasar (obgyn)", "usg dasar obgyn", "usg kehamilan", "usg dasar"], "88.78", "Diagnostic ultrasound of gravid uterus"),
    (["usg kepala", "usg transfontanel"], "88.71", "Diagnostic ultrasound of head and neck"),
    (["usg colli", "usg mammae", "usg soft tissue", "usg scrotum", "usg tiroid"], "88.79", "Other diagnostic ultrasound of other sites"),
    (["usg abd", "usg abdomen", "ultrasonografi"], "88.76", "Diagnostic ultrasound of abdomen and retroperitoneum"),
    (["ekokardiografi", "echocardiography", "echo"], "88.72", "Diagnostic ultrasound of heart"),
    (["holter"], "89.50", "Ambulatory cardiac monitoring"),
    (["spirometry", "spirometri"], "89.37", "Vital capacity determination"),
    (["hemodialisis", "hd"], "39.95", "Hemodialysis"),
    (["ventilator >= 96", "96.72"], "96.72", "Continuous invasive mechanical ventilation >= 96 hours"),
    (["ventilator", "intubasi"], "96.71", "Continuous invasive mechanical ventilation < 96 hours"),
    (["ektraksi benda asing telinga", "ekstraksi benda asing telinga", "benda asing telinga"], "98.11", "Removal of intraluminal foreign body from ear without incision"),
    (["irigasi hidung"], "96.59", "Other irrigation of wound or nasal passage"),
    (["irigasi"], "96.52", "Irrigation of ear"),
    (["apus hidung"], "90.39", "Microscopic examination of specimen from ear, nose, throat, and larynx"),
    (["audiometri"], "95.41", "Audiometry"),
    (["oae", "otoacoustic", "tes pendengaran"], "95.47", "Hearing examination, not otherwise specified"),
    (["terapi wicara", "speech therapy", "meningkatkan komunikasi"], "93.75", "Other speech training and therapy"),
    (["electrical stimulation"], "93.22", "Ambulation and gait training / electrical stimulation"),
    (["swd", "superlizer", "mwd", "ultrasound diathermy", "diathermy"], "93.35", "Other heat therapy"),
    (["rehab medik", "kedokteran fisik", "fisioterapi", "massage", "traksi", "ergo cycle", "uji fungsi kardiorespirasi", "latihan fungsi", "latihan sensasi", "latihan motorik", "latihan fleksibilitas", "latihan aktivitas", "latihan koordinasi", "neurofasilitasi", "terapi perilaku", "assesment fungsi", "assesment sensibilitas", "assesment kekuatan otot", "assesment fleksibilitas"], "93.39", "Other physical therapy"),
    (["foto thorax", "rontgen thorax", "rontgen dada", "thorak ap"], "87.44", "Routine chest x-ray"),
    (["panoramic"], "87.12", "Other dental x-ray"),
    (["vertebrae lumbalis", "vertebrae"], "87.24", "Other lumbosacral x-ray"),
    (["x-ray cr/dr - genu", "x-ray cr/dr - humerus"], "88.2", "Skeletal x-ray of extremities and pelvis"),
    (["ct scan kepala"], "87.03", "Computerized axial tomography of head"),
    (["ct stonogram"], "87.71", "Computerized axial tomography of kidney"),
    (["msct scan"], "88.38", "Other computerized axial tomography"),
    (["ekg", "elektrokardiografi"], "89.52", "Electrocardiogram"),
    (["treadmill", "stress test"], "89.41", "Cardiovascular stress test using treadmill"),
    (["funduskopi", "oftalmoskop", "ophthalmoscopy"], "16.21", "Ophthalmoscopy"),
    (["refraksi", "autorefratokeratometri", "autorefraktokeratometri", "slit lamp", "biometri"], "95.02", "Comprehensive eye examination"),
    (["tonometri"], "89.11", "Tonometry"),
    (["optical computed tomography", "oct"], "95.09", "Other diagnostic procedures on eye"),
    (["benda asing kornea", "foreign body cornea", "corpus alienum kornea", "corpal kornea"], "98.21", "Removal of superficial foreign body from eye without incision"),
    (["urinalisis", "urine lengkap"], "91.39", "Microscopic examination of urine"),
    (["pewarnaan bta", "pewarnaan gram"], "90.49", "Microscopic examination of specimen from lower respiratory tract and of sputum"),
    (["t3", "t4", "tsh", "radioimmunoassay", "laboratorium", "kimia klinik", "hematologi", "immuno-serologi", "sampling", "- lab", "cek darah"], "90.59", "Microscopic examination of blood / clinical laboratory"),
    (["tambalan sementara", "tumpatan"], "23.2", "Restoration of tooth by filling"),
    (["saluran akar"], "23.70", "Root canal, not otherwise specified"),
    (["pencabutan gigi", "ekstraksi gigi"], "23.09", "Extraction of other tooth"),
    (["curettage per regio"], "24.31", "Excision of lesion or tissue of gum"),
    (["keradangan akut", "dry socket"], "24.99", "Other dental operations"),
    (["pemeriksaan obstetri", "pemeriksaan gynaecology", "vt"], "89.26", "Gynecological examination"),
    (["injeksi intra artikuller", "intraartikuler"], "81.92", "Injection of therapeutic substance into joint or ligament"),
    (["angkat jahitan", "buka hecting", "lepas jahitan"], "97.89", "Removal of other therapeutic device"),
    (["dressing", "rawat luka perineum"], "93.57", "Application of other wound dressing"),
    (["debridemen", "necrotomi", "nekrotomi"], "86.22", "Excisional debridement of wound, infection, or burn"),
    (["insisi abses"], "86.04", "Other incision with drainage of skin and subcutaneous tissue"),
    (["bedah minor", "cauterisasi", "tutul condiloma", "tutul tca"], "86.3", "Other local excision or destruction of lesion or tissue of skin and subcutaneous tissue"),
    (["tes fungsi luhur"], "94.08", "Other psychologic evaluation and testing"),
    (["vena seksi", "venous cutdown"], "38.94", "Venous cutdown"),
    (["revisi av shunt", "repair av shunt", "av shunt"], "39.42", "Revision of arteriovenous shunt for renal dialysis"),
    (["enukleasi kista", "kista radikuler", "kista gigi"], "24.4", "Excision of dental lesion of jaw"),
    (["rehecting", "hecting ulang", "jahit ulang luka"], "86.59", "Closure of skin and subcutaneous tissue of other sites"),
    (["induksi obat", "induksi persalinan", "oksitosin", "misoprostol"], "73.4", "Medical induction of labor"),
    (["tubektomi", "mow", "sterilisasi"], "66.39", "Other bilateral destruction or occlusion of fallopian tubes"),
    (["nebulizer", "inhalasi"], "93.94", "Respiratory medication administered by nebulizer"),
    (["konsul dokter", "konsultasi"], "89.07", "Consultation, described as comprehensive"),
]


def is_biaya_obat_text(text: str) -> bool:
    """Deteksi item biaya obat / farmasi agar dikecualikan dari analisis tindakan ICD-9."""
    low = re.sub(r"\s+", " ", (text or "").strip().lower())
    if not low:
        return False
    return bool(
        re.search(
            r"\b(?:biaya\s*obat|depo\s*obat|obat[\s\-]*obatan|pemakaian\s*obat|resep\s*obat)\b",
            low,
        )
    )


def is_konsultasi_dokter_text(text: str) -> bool:
    """Deteksi tindakan konsultasi/visite dokter agar dikecualikan dari validasi ICD-9."""
    low = re.sub(r"\s+", " ", (text or "").strip().lower())
    if not low:
        return False
    if low in {"konsul", "konsultasi"}:
        return True
    return bool(
        re.search(
            r"\b(?:konsul(?:tasi)?\s*(?:dokter|spesialis|rawat\s*jalan|poli|medis|dan\s*medikasi)|visite\s*dokter|pemeriksaan\s*dokter)\b",
            low,
        )
        or re.search(r"\bkonsul(?:tasi)?\s*(?:\(|dr\.?|sp\.?)", low)
    )


def classify_excluded_tindakan(text: str) -> Optional[str]:
    """Kembalikan kategori pengecualian ('biaya_obat' / 'konsul_dokter') atau None."""
    if is_biaya_obat_text(text):
        return "biaya_obat"
    if is_konsultasi_dokter_text(text):
        return "konsul_dokter"
    return None


def _icd9_keyword_match(low_text: str, kw: str) -> bool:
    """Match short alphanumeric tokens on word boundaries so 'hd' never matches 'hdl'."""
    if len(kw) <= 3 and kw.replace("-", "").isalnum():
        return bool(re.search(rf"\b{re.escape(kw)}\b", low_text))
    return kw in low_text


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
    r"|(?<=[a-zA-Z0-9])(?=G[0-9]+\s*P|P[0-9]{4}\b)"
    r"|(?<=[a-z]{3})(?=[A-Z]{2,})"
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
        # Insert separator between lowercase/digit end and uppercase diagnosis/obstetric code
        cleaned = _ABBR_BOUNDARY_RE.sub(" ; ", cleaned)
        raw_segs: List[str] = []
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
                        raw_segs.append(f"{abbr} {tail}".strip() if (idx_p == len(split_first) - 1 and tail) else abbr)
                    continue
            raw_segs.append(seg)

        for seg in raw_segs:
            seg_norm = re.sub(r"\s+", " ", seg.strip().lower())
            if not seg_norm or seg_norm in seen_lower:
                continue
            # Drop repeated/wrapped fragments from duplicate PDF columns already covered by kept segments
            if len(seg_norm) >= 2 and out_parts:
                kept_joined = " ".join(re.sub(r"\s+", " ", p.lower()) for p in out_parts)
                if re.search(rf"(?<![a-z0-9]){re.escape(seg_norm)}(?![a-z0-9])", kept_joined):
                    seen_lower.add(seg_norm)
                    continue
            seen_lower.add(seg_norm)
            out_parts.append(seg)

    return " ; ".join(out_parts) if out_parts else str(val).strip()


def _clean_diagnosa(val: Any) -> str:
    return split_merged_diagnosa(val)


_DIABETES_TEXT_RE = re.compile(r"\b(?:dm|diabetes(?:\s+(?:mellitus|melitus))?)\b", re.IGNORECASE)
_DIABETES_EXCLUDE_RE = re.compile(r"\b(?:insipidus|gestasional|gestational)\b", re.IGNORECASE)
_DIABETES_TYPE_CODE_RE = re.compile(r"E1[0-4]", re.IGNORECASE)


def is_diabetes_diagnosa(text: Any) -> bool:
    """True when diagnosis clearly refers to diabetes mellitus (not insipidus/gestational)."""
    low = str(text or "").lower()
    if not low or _DIABETES_EXCLUDE_RE.search(low):
        return False
    return bool(_DIABETES_TEXT_RE.search(low))


def _dm_target_code(code: str, use_type1: bool) -> str:
    prefix = "E10" if use_type1 else "E11"
    if not _DIABETES_TYPE_CODE_RE.search(code or ""):
        return ""
    swapped = _DIABETES_TYPE_CODE_RE.sub(prefix, code)
    # Bare "E11"/"E10" -> "E11.9"/"E10.9"
    return re.sub(r"^(E1[01])([†*+]?)$", lambda m: f"{m.group(1)}.9{m.group(2)}", swapped)


def resolve_diabetes_type_override(
    kode: str,
    diag_text: str,
    age_ctx: Optional[Dict[str, Any]],
) -> Optional[Tuple[str, str]]:
    """Semua DM -> tipe 2 untuk dewasa, tipe 1 untuk pasien anak (WHO ICD-10)."""
    if not is_diabetes_diagnosa(diag_text):
        return None
    use_type1 = bool((age_ctx or {}).get("is_pediatric"))
    cur = (kode or "").strip()
    target = _dm_target_code(cur, use_type1) or ("E10.9" if use_type1 else "E11.9")
    if not target or target.upper() == cur.upper():
        return None
    desc = "Type 1 diabetes mellitus" if use_type1 else "Type 2 diabetes mellitus"
    return (target, desc)


def _apply_diabetes_type_rule(
    diagnosa_rows: List[Dict[str, Any]],
    age_ctx: Optional[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    use_type1 = bool((age_ctx or {}).get("is_pediatric"))
    for row in diagnosa_rows:
        if not is_diabetes_diagnosa(row.get("diagnosa")):
            continue
        cur = (row.get("icd10") or "").strip()
        override = resolve_diabetes_type_override(cur, row.get("diagnosa") or "", age_ctx)
        if not override:
            continue
        new_code, default_desc = override
        row["icd10"] = new_code
        desc = (row.get("deskripsi_icd10") or "").strip()
        if desc:
            if use_type1:
                desc = re.sub(r"\btype\s*2\b|\btipe\s*2\b", "Type 1", desc, flags=re.IGNORECASE)
            else:
                desc = re.sub(r"\btype\s*1\b|\btipe\s*1\b", "Type 2", desc, flags=re.IGNORECASE)
            row["deskripsi_icd10"] = desc
        else:
            # Only use the generic description for the uncomplicated .9 codes;
            # complication codes should keep the DB/WHO description.
            if re.fullmatch(r"E1[01]\.9[†*+]?", new_code):
                row["deskripsi_icd10"] = default_desc
        if cur:
            if not row.get("icd10_ai_awal"):
                row["icd10_ai_awal"] = cur
            row["icd10_replaced_by_db"] = True
    return diagnosa_rows


_REHAB_CONTEXT_RE = re.compile(r"rehab|kfr")


def is_rehab_context_text(*values: Any) -> bool:
    """True when any poli/unit text refers to Rehab Medik / KFR."""
    return any(_REHAB_CONTEXT_RE.search(str(v or "").lower()) for v in values)


def _raw_diagnosa_blob(meta: Dict[str, Any]) -> str:
    """Collect original doctor-written diagnosis text before AI translation/override."""
    parts: List[str] = []
    pm_single = meta.get("pengkajian_medis") or {}
    pm_list = meta.get("pengkajian_medis_list") or []
    for sheet in [pm_single, *pm_list]:
        if isinstance(sheet, dict):
            for key in ("diagnosis_a", "diagnosa"):
                val = str(sheet.get(key) or "").strip()
                if val:
                    parts.append(val)
    for key in ("diagnosa_pengkajian_pdf", "diagnosa_sep_pdf", "diagnosa_tindakan_pdf"):
        val = str(meta.get(key) or "").strip()
        if val:
            parts.append(val)
    return " ; ".join(dict.fromkeys(parts))


def _apply_rehab_diagnosa_corrections(
    diagnosa_rows: List[Dict[str, Any]],
    raw_diag_text: str,
    is_rehab: bool,
) -> List[Dict[str, Any]]:
    """Apply rehab-specific shorthand rules that override stale AI translations.

    Rehab Medik: GBE = Gangguan Bahasa Ekspresif (F80.1), ASD = Autism Spectrum
    Disorder (F84.0), never atrial septal defect (Q21.1).
    """
    if not is_rehab or not diagnosa_rows:
        return diagnosa_rows
    raw = (raw_diag_text or "").lower()
    if not raw:
        return diagnosa_rows

    has_gbe = bool(re.search(r"\bgbe\b", raw))
    has_gastro = bool(re.search(r"gastro|diare|diarrh|colitis", raw))
    has_asd = bool(re.search(r"\basd|autis", raw))
    has_cardiac_asd = bool(
        re.search(r"defek\s*septum|septum\s*atrium|atrial\s*septal|jantung|cardiac|q21", raw)
    )
    asd_susp = bool(
        re.search(r"\b(?:susp|suspek|suspect|observasi|obs)\b", raw)
    ) and has_asd

    for row in diagnosa_rows:
        txt = str(row.get("diagnosa") or "").lower()
        code = str(row.get("icd10") or "").strip().upper()

        # GBE is a language disorder shorthand in this hospital, not gastroenteritis.
        if has_gbe and not has_gastro:
            if code.startswith(("A09", "A08", "K52")) or "gastroenteritis" in txt:
                row["icd10"] = "F80.1"
                row["deskripsi_icd10"] = "Expressive language disorder"
                if "gastroenteritis" in txt or re.search(r"\bgbe\b", txt):
                    row["diagnosa"] = "GBE"
                row["sumber"] = "kaidah_rehab"

        # In Rehab Medik, ASD = Autism Spectrum Disorder, not atrial septal defect.
        if has_asd and not has_cardiac_asd:
            is_cardiac_row = bool(
                re.search(r"septum|atrial|jantung|cardiac", txt)
            ) or code.startswith("Q21")
            is_asd_row = bool(re.search(r"\basd\b|autis", txt)) or is_cardiac_row
            if is_asd_row:
                target = "Z03.8" if asd_susp and not re.search(r"autis", raw) else "F84.0"
                row["icd10"] = target
                row["deskripsi_icd10"] = (
                    "Observation for other suspected diseases and conditions"
                    if target == "Z03.8"
                    else "Childhood autism"
                )
                if is_cardiac_row:
                    row["diagnosa"] = "ASD"
                row["sumber"] = "kaidah_rehab"

    # Remove duplicate rows produced when stale AI split one shorthand into two rows
    # (e.g. "ASD" -> "Defek septum atrium (ASD)" + "AUTISM SPECTRUM DISORDER").
    deduped: List[Dict[str, Any]] = []
    seen_rehab_codes = set()
    for row in diagnosa_rows:
        code = str(row.get("icd10") or "").strip().upper()
        if row.get("sumber") == "kaidah_rehab" and code in seen_rehab_codes:
            continue
        if row.get("sumber") == "kaidah_rehab":
            seen_rehab_codes.add(code)
        deduped.append(row)
    return deduped


def _normalize_tindakan_match_text(value: str) -> str:
    base = re.sub(r"\s*\([^()]*\)\s*", " ", value or "")
    return re.sub(r"[^a-z0-9]+", " ", base.lower()).strip()


def _match_doctor_tindakan_override(
    doctor_name: str,
    override_rows: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Find AI/manual override row derived from the same doctor-written procedure."""
    doc_key = _normalize_tindakan_match_text(doctor_name)
    if not doc_key:
        return None
    for row in override_rows:
        ov_key = _normalize_tindakan_match_text(str(row.get("tindakan") or ""))
        if not ov_key:
            continue
        if doc_key == ov_key or doc_key in ov_key or ov_key in doc_key:
            return row
    return None



_EXPLICIT_ICD9_ITEM_RE = re.compile(r"^\(?\s*(\d{2}\.\d{1,3}(?:\.\d{1,2})?)\s*\)?$")

_ICD9_RULE_DESCRIPTIONS: Dict[str, str] = {code: desc for _, code, desc in ICD9_RULES}


def _split_tindakan_items(raw_tind: str) -> List[str]:
    """Split semicolon/newline-joined Pengkajian Tindakan text into individual procedure items."""
    if not raw_tind or not raw_tind.strip():
        return []
    parts = re.split(r"\s*;\s*|\n+", raw_tind.strip())
    items: List[str] = []
    for p in parts:
        item = re.sub(r"^\s*[-•]+\s*", "", p).strip()
        if not item or item in {"-", "--"}:
            continue
        # Skip standalone ICD-9 code labels such as "(93.75)" or "93.75".
        # These are captured separately by _extract_explicit_icd9_codes and used
        # as the doctor-written ICD-9 code for the procedure group.
        if _EXPLICIT_ICD9_ITEM_RE.match(item):
            continue
        items.append(item)
    return items


def _extract_explicit_icd9_codes(raw_tind: str) -> List[str]:
    """Collect ICD-9-CM codes the doctor typed explicitly in the Tindakan text.

    Rehab Medik doctors often write the procedure code first, e.g.
    ``(93.83); Konsul Dokter ...; Rawat Jalan - Latihan motorik halus ...``.
    The code must be shown as-is in the Kode ICD-9 CM+IM column.
    """
    if not raw_tind or not raw_tind.strip():
        return []
    codes: List[str] = []
    for part in re.split(r"\s*;\s*|\n+", raw_tind.strip()):
        match = _EXPLICIT_ICD9_ITEM_RE.match(part.strip())
        if not match:
            continue
        code = match.group(1)
        if code not in codes:
            codes.append(code)
    return codes


def _icd9_description_from_code(code: str) -> str:
    """Description for a typed ICD-9 code (from the built-in procedure dictionary)."""
    return _ICD9_RULE_DESCRIPTIONS.get((code or "").strip(), "")


def _pick_best_explicit_icd9_for_row(
    tindakan_text: str,
    pool: List[str],
    fallback_idx: int,
) -> str:
    """Select the best matching doctor-written ICD-9 code for a procedure row."""
    if not pool:
        return ""
    if len(pool) == 1:
        return pool[0]
    low = (tindakan_text or "").lower()
    is_assess = any(k in low for k in ("assesment", "assessment", "asesmen", "evaluasi", "uji fungsi"))
    is_therapy = any(k in low for k in ("latihan", "terapi", "tatalaksana", "tata laksana", "training", "diathermy", "stimul", "massage", "traksi"))

    best_code = ""
    best_score = -1
    for code in pool:
        score = 0
        desc_low = _icd9_description_from_code(code).lower()
        if code in {"89.01", "89.03", "89.05"} or code.startswith("93.0"):
            if is_assess:
                score += 4
            elif is_therapy:
                score -= 2
        if code in {"94.33"} or code.startswith(("93.1", "93.2", "93.3", "93.7", "93.8")):
            if is_therapy:
                score += 3
            elif is_assess:
                score -= 1
        if is_assess and ("interview" in desc_low or "evaluation" in desc_low or "examination" in desc_low):
            score += 2
        if "ultrasound" in low and code in {"93.34", "93.35"}:
            score += 5
        if ("stimul" in low or "tens" in low) and code in {"93.39", "93.38"}:
            score += 5
        if ("wicara" in low or "bahasa" in low or "bicara" in low) and code.startswith("93.7"):
            score += 5
        if score > best_score:
            best_score = score
            best_code = code
    if best_code and best_score > 0:
        return best_code
    return pool[fallback_idx] if fallback_idx < len(pool) else pool[-1]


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
        base_tok = re.sub(r"[†+*]+$", "", code)
        # Guard against unverified clinical shorthand (e.g. H12 = hari ke-12 obgyn)
        # when an imported ICD-10 reference dictionary is active.
        if extra_refs and "." not in base_tok and "†" not in code and "*" not in code and base_tok not in ref_by_code:
            continue
        if code not in seen_codes:
            seen_codes.add(code)
            base_lookup = code.split()[0].rstrip("†+*")
            found.append({
                "kode": code,
                "deskripsi": ref_by_code.get(code) or ref_by_code.get(base_lookup) or "Terdeteksi langsung di rekam medis",
                "sumber": "ekstrak",
            })

    # 1b. Obstetric Z35.2 / Z35.5 / Z35.6 rules (WHO ICD-10 2010)
    z35_hit = resolve_obstetric_z35_code(seg)
    if z35_hit and z35_hit[0] not in seen_codes:
        seen_codes.add(z35_hit[0])
        found.append({
            "kode": z35_hit[0],
            "deskripsi": ref_by_code.get(z35_hit[0], z35_hit[1]),
            "sumber": "kamus_ai",
        })

    # 2. Dictionary clinical term matching (local Indonesian rules)
    low = seg.lower()
    for keywords, code, desc in ICD10_RULES:
        if any(re.search(rf"\b{re.escape(kw)}\b", low) if len(kw) <= 4 else kw in low for kw in keywords):
            # Avoid appending generic standalone fallbacks when a more specific dagger/asterisk combination already matched
            if code == "E11.9" and any(c.startswith(("E10", "E11", "E12", "E13", "E14")) for c in seen_codes):
                continue
            if code == "A15.0" and any(c.startswith(("A17", "A18", "B90", "Z03.0")) for c in seen_codes):
                continue
            if code == "Z03.8" and "Z03.0" in seen_codes:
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

    # 4. Fallback to bundled WHO ICD-10 2010 Vol.3 -> Vol.1 engine (high-confidence exact/valid match only)
    if not found and not extra_refs and len(seg) >= 3:
        try:
            from app.services.icd10 import get_icd10_service

            who_res = get_icd10_service().suggest_code(seg)
            alts = who_res.get("alternatif") or []
            top_skor = float(alts[0].get("skor") or 0.0) if alts else 0.0
            conf = float((who_res.get("ekstraksi") or {}).get("confidence") or 0.0)
            kode_who = (who_res.get("kode_otomatis") or "").strip()
            if (
                kode_who
                and who_res.get("status") == "VALID"
                and conf >= 0.8
                and top_skor >= 0.8
                and kode_who not in seen_codes
            ):
                seen_codes.add(kode_who)
                found.append({
                    "kode": kode_who,
                    "deskripsi": who_res.get("judul_kode") or "",
                    "sumber": "kamus_who_2010",
                })
        except Exception:
            pass

    return found


def suggest_icd10_for_text(
    text: str,
    extra_refs: Optional[List[Dict[str, Any]]] = None,
    use_ref_fallback: bool = True,
) -> List[Dict[str, str]]:
    """Extract explicit ICD-10 codes or suggest matching ICD-10 codes per diagnosis segment."""
    if not text or not text.strip():
        return []
    ref_by_code = build_icd10_ref_index(extra_refs)["by_code"] if extra_refs else {}
    segments = [s.strip() for s in re.split(r"\s*;\s*|\n+", text.strip()) if s.strip()]
    if not segments:
        return []

    combined: List[Dict[str, str]] = []
    seen_codes = set()
    for seg in segments:
        for hit in _suggest_icd10_single_segment(
            seg,
            ref_by_code,
            extra_refs=extra_refs if use_ref_fallback else None,
        ):
            if hit["kode"] not in seen_codes:
                seen_codes.add(hit["kode"])
                combined.append(hit)
    if any(h["kode"] in {"Z35.5", "Z35.6"} for h in combined):
        combined = [h for h in combined if h["kode"] != "Z35.2"]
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
        if any(_icd9_keyword_match(low, kw) for kw in keywords):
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
    include_db_saran: bool = True,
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
    has_diag_override = bool(override.get("diagnosa_rows"))
    has_tind_override = bool(override.get("tindakan_rows"))

    early_polis = [
        pm_single.get("poli") if isinstance(pm_single, dict) else "",
        meta.get("poli_pdf"),
        konsul.get("poli_asal"),
        konsul.get("poli_tujuan"),
    ]
    for sheet in pm_list:
        if isinstance(sheet, dict):
            early_polis.append(sheet.get("poli"))
    is_rehab_context = is_rehab_context_text(*early_polis)

    def _add_tindakan(poli: str, tindakan: str) -> None:
        nama = (tindakan or "").strip()
        if not nama:
            return
        # Match ICD-9 against the procedure name itself (strip non-code parenthetical unit/doctor notes),
        # never the Poliklinik name, so clinic names like "Poli Rehab Medik" don't force 93.39.
        clean_proc_name = re.sub(r"\s*\((?![0-9]{2}\.[0-9]{1,3}(?:\.[0-9A-Z]{1,2})?\))[^()]*\)", " ", nama).strip() or nama
        key = _tindakan_key(nama)
        skip_s9 = has_tind_override and not is_rehab_context
        if key in tind_index:
            # Prefer the more detailed variant (e.g. one carrying the doctor name)
            idx = tind_index[key]
            if len(nama) > len(tindakan_rows[idx]["tindakan"]):
                s9 = [] if skip_s9 else suggest_icd9_for_text(clean_proc_name, extra_refs=icd9_refs)
                tindakan_rows[idx] = {
                    "poli": poli,
                    "tindakan": nama,
                    "icd9": ", ".join(dict.fromkeys(s["kode"] for s in s9)) if s9 else "",
                    "deskripsi_icd9": s9[0]["deskripsi"] if s9 else "",
                }
            return
        s9 = [] if skip_s9 else suggest_icd9_for_text(clean_proc_name, extra_refs=icd9_refs)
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
            sugg = [] if has_diag_override else suggest_icd10_for_text(diag_txt, extra_refs=icd10_refs, use_ref_fallback=include_db_saran)
            if not has_diag_override and not sugg and idx == 1 and meta.get("diagnosa_sep_pdf"):
                sugg = suggest_icd10_for_text(meta.get("diagnosa_sep_pdf", ""), extra_refs=icd10_refs, use_ref_fallback=include_db_saran)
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
        sugg_1 = [] if has_diag_override else suggest_icd10_for_text(diag_1, extra_refs=icd10_refs, use_ref_fallback=include_db_saran)
        if not has_diag_override and not sugg_1 and meta.get("diagnosa_sep_pdf"):
            sugg_1 = suggest_icd10_for_text(meta.get("diagnosa_sep_pdf", ""), extra_refs=icd10_refs, use_ref_fallback=include_db_saran)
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
                sugg_2 = [] if has_diag_override else suggest_icd10_for_text(diag_2, extra_refs=icd10_refs, use_ref_fallback=include_db_saran)
                diagnosa_rows.append({
                    "poli": poli_2,
                    "diagnosa": diag_2,
                    "icd10": ", ".join(dict.fromkeys(s["kode"] for s in sugg_2)) if sugg_2 else "",
                    "deskripsi_icd10": sugg_2[0]["deskripsi"] if sugg_2 else "",
                })

        tind_1 = (pm_single.get("tindakan") or ("" if is_rehab_context else meta.get("tindakan_pdf")) or "").strip()
        for t_item in _split_tindakan_items(tind_1):
            _add_tindakan(poli_1, t_item)

    # For Rehab Medik / KFR clinics, procedures must follow only the doctor's written
    # Tindakan from Pengkajian Harian Pasien Rawat Jalan (not Rincian Biaya / Penunjang).
    if not is_rehab_context:
        for rit in rincian_items:
            unit = _clean_poli(rit.get("unit") or "")
            nama = (rit.get("nama_item") or "").strip()
            if not nama or "depo obat" in unit.lower() or "tab" in nama.lower() or is_biaya_obat_text(nama):
                continue
            _add_tindakan(unit or (diagnosa_rows[0]["poli"] if diagnosa_rows else "-"), nama)

        if not tindakan_rows and penunjang.get("ada") and penunjang.get("jenis"):
            _add_tindakan(
                diagnosa_rows[0]["poli"] if diagnosa_rows else "-",
                penunjang.get("jenis", ""),
            )

    # Snapshot the doctor-written procedures before any AI/manual override is applied.
    doctor_tindakan_rows = [dict(row) for row in tindakan_rows]

    diagnosa_bawaan: List[Dict[str, str]] = [
        {"poli": dr["poli"], "diagnosa": dr["diagnosa"]}
        for dr in diagnosa_rows
        if dr.get("diagnosa") and dr["diagnosa"] != "-"
    ]

    tindakan_bawaan: List[Dict[str, str]] = []
    seen_tb_raw = set()
    for sheet in ([*pm_list[:2]] if len(pm_list) >= 2 else [pm_single]):
        if not isinstance(sheet, dict):
            continue
        raw_t = str(sheet.get("tindakan") or "").strip()
        if raw_t and raw_t != "-":
            p_raw = _clean_poli(sheet.get("poli") or meta.get("poli_pdf") or "-")
            key_tb = (p_raw.lower(), raw_t.lower())
            if key_tb not in seen_tb_raw:
                seen_tb_raw.add(key_tb)
                tindakan_bawaan.append({"poli": p_raw, "tindakan": raw_t})
    if not tindakan_bawaan:
        fallback_t = str(meta.get("tindakan_pdf") or "").strip()
        if fallback_t and fallback_t != "-":
            tindakan_bawaan.append({
                "poli": _clean_poli(meta.get("poli_pdf") or "-"),
                "tindakan": fallback_t,
            })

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

    # For Rehab Medik / KFR clinics, keep only procedures typed by the doctor in
    # Pengkajian Harian Pasien Rawat Jalan. Override rows may contribute only their
    # ICD-9 code when the procedure text matches the doctor's text; they can never
    # add procedures from Rincian Biaya / Penunjang.
    is_rehab_poli = is_rehab_context or any(
        "rehab" in (d.get("poli") or "").lower() or "kfr" in (d.get("poli") or "").lower()
        for d in diagnosa_rows
    )
    if is_rehab_poli and not meta.get("koding_manual"):
        doctor_rows = [
            row for row in doctor_tindakan_rows
            if not is_konsultasi_dokter_text(row.get("tindakan") or "")
        ]
        override_tind = list(override.get("tindakan_rows") or [])
        if override_tind:
            merged_rows: List[Dict[str, Any]] = []
            for row in doctor_rows:
                merged = dict(row)
                match = _match_doctor_tindakan_override(row.get("tindakan") or "", override_tind)
                if match:
                    merged["icd9"] = match.get("icd9") or ""
                    merged["deskripsi_icd9"] = match.get("deskripsi_icd9") or ""
                    merged["sumber"] = match.get("sumber") or "ai"
                merged_rows.append(merged)
            tindakan_rows = merged_rows
        else:
            tindakan_rows = doctor_rows

        # Rehab Medik doctors type the ICD-9-CM code explicitly at the start of the
        # Tindakan text or in icd9_dokter, e.g. "(93.83); Konsul Dokter ...; Latihan motorik halus ...".
        # Show those doctor-typed codes as-is in Kode ICD-9 CM+IM (override AI codes).
        raw_tind_parts: List[str] = []
        raw_code_sources: List[str] = []
        for sheet in [pm_single, *pm_list]:
            if not isinstance(sheet, dict):
                continue
            sheet_poli = str(sheet.get("poli") or "")
            if sheet_poli and not is_rehab_context_text(sheet_poli):
                continue
            raw_t = str(sheet.get("tindakan") or "").strip()
            if raw_t and raw_t not in raw_tind_parts:
                raw_tind_parts.append(raw_t)
                raw_code_sources.append(raw_t)
            icd9_dok = str(sheet.get("icd9_dokter") or "").strip()
            if icd9_dok and icd9_dok not in raw_code_sources:
                raw_code_sources.append(icd9_dok)
        if not raw_tind_parts:
            raw_t = str(pm_single.get("tindakan") or "").strip()
            if raw_t:
                raw_tind_parts.append(raw_t)
                raw_code_sources.append(raw_t)
        raw_tind_blob = " ; ".join(raw_tind_parts)
        explicit_codes = _extract_explicit_icd9_codes(" ; ".join(raw_code_sources))
        if explicit_codes:
            # When doctor wrote consultation code 89.07 alongside Rehab therapy code(s) and Konsul
            # was excluded from tindakan_rows, keep 89.07 out of non-consultation therapy rows.
            non_consult_codes = (
                [c for c in explicit_codes if c != "89.07"]
                if (
                    len(explicit_codes) > 1
                    and "89.07" in explicit_codes
                    and is_konsultasi_dokter_text(raw_tind_blob)
                    and len(tindakan_rows) > 0
                )
                else explicit_codes
            )
            if not non_consult_codes:
                non_consult_codes = explicit_codes

            rehab_poli_name = (
                (diagnosa_rows[0].get("poli") if diagnosa_rows else "")
                or pm_single.get("poli")
                or meta.get("poli_pdf")
                or "-"
            )
            existing_count = len(tindakan_rows)
            for idx, row in enumerate(tindakan_rows):
                code = _pick_best_explicit_icd9_for_row(
                    row.get("tindakan") or "",
                    non_consult_codes,
                    idx,
                )
                row["icd9"] = code
                row["deskripsi_icd9"] = (
                    _icd9_description_from_code(code) or row.get("deskripsi_icd9") or ""
                )
                row["sumber"] = "teks_dokter"
            for code in explicit_codes[existing_count:]:
                if existing_count > 0 and code == "89.07" and is_konsultasi_dokter_text(raw_tind_blob):
                    continue
                if existing_count > 0 and code in {r.get("icd9") for r in tindakan_rows}:
                    continue
                desc = _icd9_description_from_code(code)
                tindakan_rows.append({
                    "poli": rehab_poli_name,
                    "tindakan": desc or f"Tindakan Rehab Medik ({code})",
                    "icd9": code,
                    "deskripsi_icd9": desc,
                    "sumber": "teks_dokter",
                })

    age_ctx = resolve_patient_age_context(mr_check, diagnosa_rows=diagnosa_rows)
    diagnosa_rows = _apply_diabetes_type_rule(diagnosa_rows, age_ctx)
    diagnosa_rows = _apply_rehab_diagnosa_corrections(
        diagnosa_rows,
        _raw_diagnosa_blob(meta),
        is_rehab_poli,
    )

    if icd10_refs:
        icd10_index = build_icd10_ref_index(icd10_refs)
        sep_is_pregnant = is_pregnancy_context(mr_check, diagnosa_rows)
        enriched_diags: List[Dict[str, Any]] = []
        for dr in diagnosa_rows:
            row_copy = dict(dr)
            val = validate_icd10_against_db(
                row_copy.get("icd10") or "",
                row_copy.get("diagnosa") or "",
                icd10_refs,
                ref_index=icd10_index,
                include_saran=include_db_saran,
                is_pregnancy=sep_is_pregnant,
            )
            row_copy["icd10_valid_db"] = val["valid"]
            row_copy["icd10_db_status"] = val["status"]
            row_copy["icd10_db_kode"] = val["matched_kode"]
            row_copy["icd10_db_deskripsi"] = val["db_deskripsi"]
            row_copy["icd10_db_is_im"] = val["is_im"]
            row_copy["icd10_db_saran"] = val["saran_kode"]
            row_copy["icd10_db_saran_deskripsi"] = val["saran_deskripsi"]
            row_copy["icd10_replaced_by_db"] = bool(dr.get("icd10_replaced_by_db"))
            row_copy["icd10_ai_awal"] = dr.get("icd10_ai_awal") or ""
            if not (row_copy.get("deskripsi_icd10") or "").strip() and val["db_deskripsi"]:
                row_copy["deskripsi_icd10"] = val["db_deskripsi"]
            enriched_diags.append(row_copy)
        diagnosa_rows = enriched_diags

    poliklinik_list = list(dict.fromkeys(d["poli"] for d in diagnosa_rows if d.get("poli") and d["poli"] != "-"))
    is_konsul_sep = len(poliklinik_list) > 1 or bool(konsul.get("ada"))

    def _dedup_by_code(rows: List[Dict[str, Any]], code_field: str) -> List[Dict[str, Any]]:
        seen_keys = set()
        out: List[Dict[str, Any]] = []
        for row in rows:
            raw_c = str(row.get(code_field) or "").strip().upper()
            norm_c = re.sub(r"\s+", " ", raw_c)
            if not norm_c:
                out.append(row)
                continue
            if is_konsul_sep:
                p_norm = re.sub(
                    r"^(?:poli(?:klinik)?|instalasi)\s+",
                    "",
                    str(row.get("poli") or "").strip().lower(),
                ).strip()
                k: Any = (p_norm, norm_c)
            else:
                k = norm_c
            if k in seen_keys:
                continue
            seen_keys.add(k)
            out.append(row)
        return out

    diagnosa_rows = _dedup_by_code(diagnosa_rows, "icd10")
    tindakan_rows = _dedup_by_code(tindakan_rows, "icd9")
    no_sitb = str(
        meta.get("matched_no_sitb")
        or meta.get("no_sitb")
        or penunjang.get("sitb")
        or ""
    ).strip()
    if not no_sitb:
        for dr in diagnosa_rows:
            if dr.get("no_sitb"):
                no_sitb = str(dr["no_sitb"]).strip()
                break
    tb_tanpa_sitb = any(
        dr.get("tb_sitb_status") == "TANPA_SITB" or dr.get("tb_kode_asal")
        for dr in diagnosa_rows
    )

    uji_fungsi_raw = str(penunjang.get("uji_fungsi") or "").strip()
    uji_fungsi_iso = _to_iso_date(uji_fungsi_raw)
    sep_iso = _extract_mr_date_hint(mr_check)
    uji_fungsi_sama_sep = bool(
        uji_fungsi_iso and sep_iso and uji_fungsi_iso == sep_iso
    )

    return {
        "id": mr_check.id,
        "periode": mr_check.periode,
        "no_sep": mr_check.no_sep,
        "is_konsul": len(poliklinik_list) > 1 or bool(konsul.get("ada")),
        "poliklinik": poliklinik_list or [diagnosa_rows[0]["poli"] if diagnosa_rows else "-"],
        "diagnosa_bawaan": diagnosa_bawaan,
        "tindakan_bawaan": tindakan_bawaan,
        "diagnosa_sep": _clean_diagnosa(meta.get("diagnosa_sep_pdf") or ""),
        "diagnosa_rows": diagnosa_rows,
        "tindakan_rows": tindakan_rows,
        "no_sitb": no_sitb,
        "tb_tanpa_sitb": tb_tanpa_sitb,
        "uji_fungsi_sama_sep": uji_fungsi_sama_sep,
        "umur_tahun": age_ctx.get("umur_tahun"),
        "umur_hari": age_ctx.get("umur_hari"),
        "kategori_umur": age_ctx.get("kategori_umur") or "",
        "kaidah_kasus_icd10": override.get("kaidah_kasus_icd10") or None,
    }


_ICD10_INDEX_CACHE: Dict[Tuple[int, int], Dict[str, Any]] = {}


def build_icd10_ref_index(
    icd10_refs: Optional[List[Dict[str, Any]]],
) -> Dict[str, Any]:
    """Build and cache O(1) exact, raw by_code, and undotted lookup maps for imported ICD-10 refs."""
    if not icd10_refs:
        return {"exact": {}, "undotted": {}, "by_code": {}}
    cache_key = (id(icd10_refs), len(icd10_refs))
    cached = _ICD10_INDEX_CACHE.get(cache_key)
    if cached is not None:
        return cached

    exact: Dict[str, Dict[str, Any]] = {}
    undotted: Dict[str, Dict[str, Any]] = {}
    by_code: Dict[str, str] = {}
    for ref in icd10_refs:
        raw_kode = str(ref.get("kode") or "").strip()
        kode = raw_kode.upper()
        if not kode:
            continue
        desc = str(ref.get("deskripsi") or "").strip()
        if raw_kode not in by_code:
            by_code[raw_kode] = desc
        item = {
            "kode": kode,
            "deskripsi": desc,
            "is_im": bool(ref.get("is_im")),
        }
        if kode not in exact:
            exact[kode] = item
        nodot = kode.replace(".", "")
        if nodot and nodot not in undotted:
            undotted[nodot] = item

    built = {"exact": exact, "undotted": undotted, "by_code": by_code}
    if len(_ICD10_INDEX_CACHE) >= 16:
        _ICD10_INDEX_CACHE.clear()
    _ICD10_INDEX_CACHE[cache_key] = built
    return built


def _lookup_single_icd10_token(
    tok: str,
    exact: Dict[str, Dict[str, Any]],
    undotted: Dict[str, Dict[str, Any]],
) -> Optional[Tuple[Dict[str, Any], str]]:
    """Resolve one ICD-10 code token against exact, 4-char prefix, or 3-char category DB keys."""
    base = re.sub(r"[†+*]+$", "", (tok or "").strip().upper())
    if not base:
        return None
    hit = exact.get(base) or undotted.get(base.replace(".", ""))
    if hit:
        return hit, "exact"
    if "." in base and len(base) > 5:
        sub4 = base[:5]
        hit4 = exact.get(sub4) or undotted.get(sub4.replace(".", ""))
        if hit4:
            return hit4, "exact"
    if "." in base:
        cat3 = base.split(".", 1)[0]
        hit3 = exact.get(cat3)
        if hit3:
            return hit3, "parent"
    return None


_PREG_TEXT_RE = re.compile(
    r"(?:\bg\s*[0-9]+\s*p\s*[0-9]+|\bp\s*[0-9]{4}\b|\bgravida\b|\bprimigravida\b|\bmultigravida\b|"
    r"\bgrandemultipara\b|\bhamil\b|\bkehamilan\b|\bantenatal\b|\bgestasi(?:onal)?\b|"
    r"\bpartus\b|\bsctp\b|\bpersalinan\b|\bnifas\b|\bpuerper|\buk\s*\.?\s*[0-9]+)",
    re.IGNORECASE,
)

_OBGYN_SIMPLE_PAIR_RULES: List[Tuple[Tuple[str, ...], str]] = [
    (("J45",), "O99.5"),
    (("K30", "K29", "K21"), "O99.6"),
    (("E05", "E03"), "O99.2"),
    (("I50", "I25", "I48"), "O99.4"),
    (("A15", "A16"), "O98.0"),
    (("B18", "B16"), "O98.4"),
]


def is_pregnancy_context(
    mr_check: Any,
    diagnosa_rows: Optional[List[Dict[str, Any]]] = None,
) -> bool:
    """Detect whether a visit/SEP is an obstetric pregnancy/delivery/puerperium case."""
    meta = getattr(mr_check, "extracted_metadata", None) or {}
    texts: List[str] = [
        str(meta.get("diagnosa_sep_pdf") or ""),
        str(meta.get("diagnosa_pengkajian_pdf") or ""),
        str((meta.get("pengkajian_medis") or {}).get("diagnosis_a") or ""),
    ]
    for sheet in meta.get("pengkajian_medis_list") or []:
        if isinstance(sheet, dict):
            texts.append(str(sheet.get("diagnosis_a") or ""))
    for dr in diagnosa_rows or []:
        texts.append(str(dr.get("diagnosa") or ""))

    if any(_PREG_TEXT_RE.search(t) for t in texts if t):
        return True

    poli_low = " ".join(
        [
            str(meta.get("poli_pdf") or ""),
            str((meta.get("pengkajian_medis") or {}).get("poli") or ""),
            *(str(dr.get("poli") or "") for dr in (diagnosa_rows or [])),
        ]
    ).lower()
    if re.search(r"\b(?:poli\s+anak|sp\.?\s*a|perinatologi|nicu|picu)\b", poli_low):
        return False

    for dr in diagnosa_rows or []:
        code_u = str(dr.get("icd10") or "").strip().upper()
        if re.search(r"\b(?:O[0-9]{2}|Z3[456])\b", code_u):
            return True
    return False


def resolve_obstetric_z35_code(diag_text: str) -> Optional[Tuple[str, str]]:
    """Resolve WHO ICD-10 Z35.5 (>35th/grandemultipara), Z35.6 (<20th), or Z35.2 (obstetric G..P..A..)."""
    low = (diag_text or "").strip().lower()
    if not low:
        return None
    has_obs = bool(
        re.search(
            r"(?:\bg\s*[0-9]+\s*p\s*[0-9]+|\bp\s*[0-9]{4}\b|\bgrandemultipara\b|\buk\s*\.?\s*[0-9]+)",
            low,
        )
    )
    if not has_obs:
        return None
    if re.search(r"(?:umur|usia)\s*<\s*20|kurang\s+dari\s+20\s*th|<\s*20\s*(?:th|tahun)", low):
        return "Z35.6", "Supervision of very young primigravida / kehamilan usia < 20 tahun"
    if re.search(r"(?:umur|usia)\s*>\s*35|lebih\s+dari\s+35\s*th|>\s*35\s*(?:th|tahun)|\bgrandemultipara\b", low):
        return "Z35.5", "Supervision of elderly primigravida / grandemultipara usia > 35 tahun"
    return "Z35.2", "Supervision of pregnancy with other poor reproductive or obstetric history"


def resolve_patient_age_context(
    mr_check: Any,
    diagnosa_rows: Optional[List[Dict[str, Any]]] = None,
    eklaim_claim: Optional[Any] = None,
) -> Dict[str, Any]:
    """Derive patient age flags (umur_tahun, umur_hari, is_neonate < 28d, is_child_under15, is_pediatric)."""
    meta = getattr(mr_check, "extracted_metadata", None) or {}
    pm_single = meta.get("pengkajian_medis") or {}
    pm_list = meta.get("pengkajian_medis_list") or []
    diag_list = diagnosa_rows or []

    umur_tahun: Optional[int] = None
    umur_hari: Optional[int] = None

    if eklaim_claim is not None:
        ek_days = getattr(eklaim_claim, "umur_hari", None)
        ek_years = getattr(eklaim_claim, "umur_tahun", None)
        if isinstance(ek_days, int) and ek_days > 0:
            umur_hari = ek_days
        if isinstance(ek_years, int) and (ek_years > 0 or (ek_days or 0) > 0):
            umur_tahun = ek_years

    if umur_hari is None and isinstance(meta.get("umur_hari"), int) and meta["umur_hari"] >= 0:
        umur_hari = meta["umur_hari"]
    if umur_tahun is None and isinstance(meta.get("umur_tahun"), int) and meta["umur_tahun"] >= 0:
        umur_tahun = meta["umur_tahun"]

    # Compute age from tgl_lahir vs tgl_sep if still missing
    tgl_lahir = (meta.get("tgl_lahir") or (getattr(eklaim_claim, "tgl_lahir", "") if eklaim_claim else "") or "").strip()
    tgl_sep = (meta.get("tgl_sep_pdf") or (getattr(eklaim_claim, "tgl_masuk", "") if eklaim_claim else "") or "").strip()
    if tgl_lahir and tgl_sep and (umur_hari is None or umur_tahun is None):
        try:
            d_birth = datetime.strptime(tgl_lahir[:10], "%Y-%m-%d")
            d_sep = datetime.strptime(tgl_sep[:10], "%Y-%m-%d")
            diff_days = (d_sep - d_birth).days
            if diff_days >= 0:
                if umur_hari is None:
                    umur_hari = diff_days
                if umur_tahun is None:
                    umur_tahun = diff_days // 365
        except Exception:
            pass

    # Parse explicit age strings from clinical assessment notes
    clinical_texts: List[str] = [
        str(pm_single.get("subyektif_s") or ""),
        str(pm_single.get("obyektif_o") or ""),
        str(pm_single.get("diagnosis_a") or ""),
    ]
    for sheet in pm_list:
        if isinstance(sheet, dict):
            clinical_texts.extend(
                [
                    str(sheet.get("subyektif_s") or ""),
                    str(sheet.get("obyektif_o") or ""),
                    str(sheet.get("diagnosis_a") or ""),
                ]
            )
    for dr in diag_list:
        clinical_texts.append(str(dr.get("diagnosa") or ""))
    clinical_blob = " ".join(t for t in clinical_texts if t).lower()

    if umur_hari is None:
        m_days = re.search(r"(?:umur|usia|bayi)\s*[:=]?\s*(\d{1,2})\s*(?:hari|hr)\b", clinical_blob)
        if m_days:
            d_val = int(m_days.group(1))
            if 0 <= d_val < 365:
                umur_hari = d_val
                if umur_tahun is None:
                    umur_tahun = 0
    if umur_tahun is None:
        m_mo = re.search(r"(?:umur|usia)\s*[:=]?\s*(\d{1,2})\s*(?:bulan|bln)\b", clinical_blob)
        if m_mo:
            months = int(m_mo.group(1))
            umur_tahun = months // 12
            if umur_hari is None:
                umur_hari = months * 30
    if umur_tahun is None:
        m_yr = re.search(r"(?:umur|usia)\s*[:=]?\s*(\d{1,3})\s*(?:th|thn|tahun)\b", clinical_blob)
        if m_yr:
            yrs = int(m_yr.group(1))
            umur_tahun = yrs
            if umur_hari is None:
                umur_hari = yrs * 365

    poli_blob = " ".join(
        [
            str(meta.get("poli_pdf") or ""),
            str(pm_single.get("poli") or ""),
            str(meta.get("dokter_pdf") or ""),
            *(str(dr.get("poli") or "") for dr in diag_list),
        ]
    ).lower()
    nama_pasien = str(getattr(mr_check, "nama_pasien", "") or meta.get("nama_pasien") or "")
    nama_low = nama_pasien.lower()

    # Check if explicit > 1 month / > 1 year excludes neonatal window
    has_older_than_neonate = (
        (umur_hari is not None and umur_hari >= 28)
        or (umur_tahun is not None and umur_tahun >= 1)
    )
    is_neonate = False
    if umur_hari is not None and 0 <= umur_hari < 28 and (umur_tahun is None or umur_tahun == 0):
        is_neonate = True
    elif not has_older_than_neonate:
        if re.search(r"\b(?:neonat(?:us|al)?|newborn|perinat(?:al|ologi)?|nicu|bbl|bblr)\b|<\s*28\s*hari", f"{poli_blob} {clinical_blob} {nama_low}"):
            is_neonate = True
        elif re.search(r"(?:,\s*by\.?\s*$|\bby\.?\s+ny\b)", nama_low) and not re.search(r"\b(?:bulan|bln|tahun|thn|th)\b", clinical_blob):
            is_neonate = True

    is_pediatric = bool(
        is_neonate
        or (umur_tahun is not None and umur_tahun < 18)
        or re.search(r"\b(?:poli\s+anak|sp\.?\s*a|perinatologi|nicu|picu)\b", poli_blob)
        or bool(re.search(r",\s*(?:an|by)\.?\s*$", nama_low))
    )
    is_child_under15 = bool(
        is_neonate
        or (umur_tahun is not None and umur_tahun < 15)
        or (is_pediatric and (umur_tahun is None or umur_tahun < 15))
    )

    if is_neonate:
        kategori = "BAYI_NEONATUS"
    elif is_child_under15 or is_pediatric:
        kategori = "ANAK"
    else:
        kategori = ""

    return {
        "umur_tahun": umur_tahun,
        "umur_hari": umur_hari,
        "is_neonate": is_neonate,
        "is_child_under15": is_child_under15,
        "is_pediatric": is_pediatric,
        "kategori_umur": kategori,
    }


def resolve_age_specific_icd10_override(
    kode: str,
    diag_text: str,
    age_ctx: Optional[Dict[str, Any]],
) -> Optional[Tuple[str, str]]:
    """
    Apply WHO ICD-10 2010 age-dependent coding rules:
    1) Bayi < 28 hari -> Bab XVI (P00-P96) perinatal equivalents
    2) Anak < 15 tahun / Poli Anak -> bronkitis non-kronis J40 -> J20.9 (WHO Vol.1 J40 Note)
    """
    if not age_ctx:
        return None
    cur = re.sub(r"[†*]", "", (kode or "").strip().upper())
    low = (diag_text or "").strip().lower()
    if not cur and not low:
        return None

    dm_override = resolve_diabetes_type_override(kode, diag_text, age_ctx)
    if dm_override:
        return dm_override

    is_neonate = bool(age_ctx.get("is_neonate"))
    is_child_under15 = bool(age_ctx.get("is_child_under15"))
    umur_hari = age_ctx.get("umur_hari")

    # WHO Vol.1 J40 Note: Bronchitis not specified as acute or chronic under 15 years -> J20.-
    is_chronic_bronch = any(k in low for k in ("kronis", "kronik", "chronic", "ppok", "copd"))
    if (is_child_under15 or is_neonate) and not is_chronic_bronch:
        if cur == "J40" or (
            re.search(r"\bbron[kc]h?itis\b", low) and "akut" not in low and "acute" not in low and cur.startswith("J40")
        ):
            return ("J20.9", "Acute bronchitis, unspecified")

    if not is_neonate:
        return None

    # Neonatus (< 28 hari) -> Bab XVI (P00-P96)
    if cur == "Z09.8" and isinstance(umur_hari, int) and 0 <= umur_hari < 7:
        return ("P96.8", "Other specified conditions originating in the perinatal period")
    if cur.startswith("A41") or cur == "A40.9":
        return ("P36.9", "Bacterial sepsis of newborn, unspecified")
    if cur.startswith("J18") and "mekon" not in low and "meconium" not in low:
        return ("P23.9", "Congenital pneumonia, unspecified")
    if cur == "R17" or cur in {"E80.4", "E80.6", "E80.7"}:
        return ("P59.9", "Neonatal jaundice, unspecified")
    if (cur in {"R56.8", "R56.0"} or cur.startswith("G40")) and "epilep" not in low:
        return ("P90", "Convulsions of newborn")
    if cur.startswith("R50"):
        return ("P81.9", "Disturbance of temperature regulation of newborn, unspecified")
    if cur == "R11":
        return ("P92.0", "Vomiting in newborn")
    if cur in {"A09", "A09.9", "K52.9"}:
        return ("P78.3", "Noninfective neonatal diarrhoea")
    if cur in {"R06.0", "J80", "J96.0", "R09.2"}:
        if any(k in low for k in ("rds", "hmd", "hyaline", "surfaktan")):
            return ("P22.0", "Respiratory distress syndrome of newborn")
        return ("P22.9", "Respiratory distress of newborn, unspecified")
    if cur.startswith("H10"):
        return ("P39.1", "Neonatal conjunctivitis and dacryocystitis")
    if cur in {"E16.1", "E16.2"}:
        return ("P70.4", "Other neonatal hypoglycaemia")
    if cur.startswith("L08") and any(k in low for k in ("omfal", "umbilic", "tali pusat", "pusat")):
        return ("P38", "Omphalitis of newborn with or without mild haemorrhage")
    if cur == "R09.0":
        return ("P21.9", "Birth asphyxia, unspecified")

    return None


def map_us_icd10cm_to_who(
    code_str: str,
    diag_text: str,
    exact: Dict[str, Dict[str, Any]],
) -> Optional[str]:
    """Translate common US ICD-10-CM codes into WHO ICD-10 2010 codes present in DB."""
    raw = re.sub(r"[†+*]+$", "", (code_str or "").strip().upper())
    low = (diag_text or "").lower()
    if raw.startswith("O09.") or raw == "O09":
        if re.search(r"(?:umur|usia)\s*<\s*20|<\s*20\s*(?:th|tahun)", low):
            cand = "Z35.6"
        elif re.search(r"(?:umur|usia)\s*>\s*35|>\s*35\s*(?:th|tahun)|\bgrandemultipara\b|\bprimigravida\b", low):
            cand = "Z35.5"
        elif "riwayat" in low or "iufd" in low or "abortus" in low or re.search(r"\bg\s*[0-9]+\s*p\s*[0-9]+", low):
            cand = "Z35.2"
        else:
            cand = "Z35.9"
        return cand if cand in exact else ("Z35" if "Z35" in exact else None)
    if raw.startswith("K64.") or raw == "K64":
        if "trombos" in low or "thrombos" in low:
            cand = "I84.0" if "intern" in low else "I84.7"
        elif "intern" in low and any(k in low for k in ("perdarah", "bleed", "prolaps", "derajat", "grade")):
            cand = "I84.1"
        elif "intern" in low:
            cand = "I84.2"
        elif "ekstern" in low:
            cand = "I84.5"
        else:
            cand = "I84.9"
        return cand if cand in exact else ("I84" if "I84" in exact else None)
    if raw == "I96" and "R02" in exact:
        return "R02"
    if raw.startswith("G89.") or raw == "G89":
        cand = "R52.2" if any(k in low for k in ("kron", "chronic", "pasca", "sentral")) else "R52.9"
        return cand if cand in exact else ("R52" if "R52" in exact else None)
    return None


def apply_obgyn_chapter15_rule(
    code_str: str,
    diag_text: str,
    is_pregnancy: bool,
) -> Optional[Tuple[str, str]]:
    """Enforce WHO ICD-10 Chapter XV (O99/O98/O23/O24/O36) dual-coding rules on pregnancy cases."""
    if not is_pregnancy:
        return None
    low = (diag_text or "").strip().lower()
    # Skip unsplit multi-diagnosis doctor notes (';' or newline) until split per diagnosis
    if ";" in low or "\n" in low:
        return None
    raw_u = (code_str or "").strip().upper()
    toks = [re.sub(r"[†+*]+$", "", t) for t in re.findall(r"[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?", raw_u)]
    tok_set = set(toks)

    def _same_codes(target: str) -> bool:
        target_toks = re.findall(r"[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?", target.upper())
        return set(target_toks) == tok_set and "+" in raw_u if len(target_toks) > 1 else target.upper() == raw_u

    # 1. Anemia in pregnancy -> O99.0 + D64.9 (or specific anemia D50/D64)
    if "anemia" in low or any(t.startswith(("O99.0", "D64", "D50")) for t in toks):
        spec = next((t for t in toks if t.startswith(("D64", "D50"))), "D64.9")
        target = f"O99.0 + {spec}"
        if not _same_codes(target):
            return target, "Anemia dalam kehamilan wajib kode ganda Bab XV: O99.0 + kode spesifik anemia"

    # 2. Obesity in pregnancy -> O99.2 + E66.9 (or specific E66.x)
    if "obesitas" in low or "obesity" in low or any(t.startswith("E66") for t in toks):
        spec = next((t for t in toks if t.startswith("E66")), "E66.9")
        target = f"O99.2 + {spec}"
        if not _same_codes(target):
            return target, "Obesitas pada kehamilan wajib kode ganda Bab XV: O99.2 + E66.x"

    # 3. Vaginitis / genital tract infection in pregnancy -> O23.5 + N76.0
    if any(k in low for k in ("vaginitis", "vulvovaginitis", "keputihan", "fluor albus")) or any(
        t.startswith("N76") for t in toks
    ):
        spec = next((t for t in toks if t.startswith("N76")), "N76.0")
        target = f"O23.5 + {spec}"
        if not _same_codes(target):
            return target, "Infeksi genital/vaginitis pada kehamilan wajib kode Bab XV: O23.5 + N76.x"

    # 4. ISK in pregnancy -> O23.4 + N39.0
    if any(k in low for k in ("infeksi saluran kemih", "urinary tract infection")) or re.search(r"\bisk\b", low) or "N39.0" in tok_set:
        if not any(t.startswith("O23") for t in toks):
            target = "O23.4 + N39.0"
            if not _same_codes(target):
                return target, "ISK pada kehamilan wajib kode Bab XV: O23.4 + N39.0"

    # 5. Diabetes mellitus in pregnancy -> O24.x
    if any(t.startswith(("E10", "E11", "E12", "E13", "E14")) for t in toks) and not any(t.startswith("O24") for t in toks):
        if "gestasional" in low or "gestational" in low:
            return "O24.4", "Diabetes melitus gestasional wajib kode Bab XV: O24.4"
        e_tok = next((t for t in toks if t.startswith(("E10", "E11", "E12", "E13", "E14"))), "E11.9")
        o24 = "O24.0" if e_tok.startswith("E10") else "O24.1"
        return f"{o24} + {e_tok}", f"Diabetes melitus pada kehamilan wajib kode Bab XV: {o24} + {e_tok}"

    # 6. Essential hypertension I10 alone in pregnancy -> O10.0
    if "I10" in tok_set and not any(t.startswith(("O10", "O11", "O12", "O13", "O14", "O15", "O16")) for t in toks):
        return "O10.0 + I10", "Hipertensi esensial pada kehamilan wajib kode Bab XV: O10.0 + I10"

    # 7. BMK / KMK fetal growth terms
    if re.search(r"\bbmk\b|besar masa kehamilan", low) and "O36.6" not in tok_set:
        return "O36.6", "Besar Masa Kehamilan (BMK) dikode O36.6"
    if re.search(r"\bkmk\b|kecil masa kehamilan", low) and "O36.5" not in tok_set:
        return "O36.5", "Kecil Masa Kehamilan (KMK) dikode O36.5"

    # 8. Other systemic chronic diseases coded outside Chapter XV in pregnancy
    if not any(t.startswith(("O", "Z3")) for t in toks):
        for prefixes, o_code in _OBGYN_SIMPLE_PAIR_RULES:
            hit_tok = next((t for t in toks if t.startswith(prefixes)), None)
            if hit_tok:
                return f"{o_code} + {hit_tok}", f"Kondisi penyerta kehamilan wajib kode Bab XV: {o_code} + {hit_tok}"

    return None


def validate_icd10_against_db(
    code_str: str,
    diag_text: str,
    icd10_refs: Optional[List[Dict[str, Any]]],
    ref_index: Optional[Dict[str, Any]] = None,
    include_saran: bool = True,
    is_pregnancy: bool = False,
) -> Dict[str, Any]:
    """Validate an ICD-10 code string against IcdReference and pregnancy Chapter XV coding rules."""
    empty_res: Dict[str, Any] = {
        "valid": None,
        "status": None,
        "matched_kode": "",
        "db_deskripsi": "",
        "is_im": False,
        "saran_kode": "",
        "saran_deskripsi": "",
    }
    raw_code = (code_str or "").strip().upper()
    if not raw_code or raw_code == "-" or not icd10_refs:
        return empty_res

    idx = ref_index if ref_index is not None else build_icd10_ref_index(icd10_refs)
    exact = idx["exact"]
    undotted = idx["undotted"]
    if not exact:
        return empty_res

    tokens = re.findall(r"[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?(?:[†*])?", raw_code)
    matched: List[Tuple[Dict[str, Any], str]] = []
    unmatched: List[str] = []

    for tok in tokens:
        res = _lookup_single_icd10_token(tok, exact, undotted)
        if res:
            matched.append(res)
        else:
            unmatched.append(tok)

    obg_upgrade = apply_obgyn_chapter15_rule(raw_code, diag_text, is_pregnancy)
    if obg_upgrade and matched and not unmatched:
        target_code, reason = obg_upgrade
        matched_codes = list(dict.fromkeys(item["kode"] for item, _ in matched if item.get("kode")))
        matched_descs = list(dict.fromkeys(item["deskripsi"] for item, _ in matched if item.get("deskripsi")))
        return {
            "valid": False,
            "status": "upgrade_bab_xv",
            "matched_kode": ", ".join(matched_codes),
            "db_deskripsi": "; ".join(matched_descs),
            "is_im": any(item.get("is_im") for item, _ in matched),
            "saran_kode": target_code,
            "saran_deskripsi": reason,
        }

    if matched and not unmatched:
        all_exact = all(kind == "exact" for _, kind in matched)
        matched_codes = list(dict.fromkeys(item["kode"] for item, _ in matched if item.get("kode")))
        matched_descs = list(dict.fromkeys(item["deskripsi"] for item, _ in matched if item.get("deskripsi")))
        return {
            "valid": True,
            "status": "exact" if all_exact else "parent",
            "matched_kode": ", ".join(matched_codes),
            "db_deskripsi": "; ".join(matched_descs),
            "is_im": any(item.get("is_im") for item, _ in matched),
            "saran_kode": "",
            "saran_deskripsi": "",
        }

    if matched and unmatched:
        matched_codes = list(dict.fromkeys(item["kode"] for item, _ in matched if item.get("kode")))
        matched_descs = list(dict.fromkeys(item["deskripsi"] for item, _ in matched if item.get("deskripsi")))
        return {
            "valid": False,
            "status": "partial",
            "matched_kode": ", ".join(matched_codes),
            "db_deskripsi": "; ".join(matched_descs),
            "is_im": any(item.get("is_im") for item, _ in matched),
            "saran_kode": obg_upgrade[0] if obg_upgrade else "",
            "saran_deskripsi": obg_upgrade[1] if obg_upgrade else "",
        }

    saran_kode = obg_upgrade[0] if obg_upgrade else ""
    saran_deskripsi = obg_upgrade[1] if obg_upgrade else ""
    diag_clean = (diag_text or "").strip()
    if not saran_kode:
        for tok in tokens:
            who_code = map_us_icd10cm_to_who(tok, diag_clean, exact)
            if who_code:
                saran_kode = who_code
                saran_deskripsi = exact[who_code]["deskripsi"]
                break
    if not saran_kode and include_saran and diag_clean and diag_clean != "-":
        sugg = suggest_from_icd_refs(diag_clean, icd10_refs, limit=1)
        if sugg:
            saran_kode = sugg[0].get("kode") or ""
            saran_deskripsi = sugg[0].get("deskripsi") or ""

    return {
        "valid": False,
        "status": "not_found",
        "matched_kode": "",
        "db_deskripsi": "",
        "is_im": False,
        "saran_kode": saran_kode,
        "saran_deskripsi": saran_deskripsi,
    }


def reconcile_icd10_with_db(
    code_str: str,
    diag_text: str,
    ai_desc: str,
    icd10_refs: Optional[List[Dict[str, Any]]],
    ref_index: Optional[Dict[str, Any]] = None,
    is_pregnancy: bool = False,
) -> Dict[str, Any]:
    """Validate an AI ICD-10 code against IcdReference + Chapter XV rules and replace/standardize it."""
    raw_code = (code_str or "").strip().upper()
    ai_desc_clean = (ai_desc or "").strip()
    if not icd10_refs:
        return {
            "kode": raw_code,
            "deskripsi": ai_desc_clean,
            "ai_awal": "",
            "replaced": False,
            "valid": None,
            "status": None,
            "db_kode": "",
            "db_deskripsi": "",
            "is_im": False,
            "saran_kode": "",
            "saran_deskripsi": "",
        }

    idx = ref_index if ref_index is not None else build_icd10_ref_index(icd10_refs)
    exact = idx["exact"]
    undotted = idx["undotted"]

    working_code = raw_code
    obg_upgrade = apply_obgyn_chapter15_rule(working_code, diag_text, is_pregnancy)
    if obg_upgrade:
        working_code = obg_upgrade[0].upper()

    tokens = re.findall(r"[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?(?:[†*])?", working_code)
    if tokens and working_code:
        # Translate any US ICD-10-CM codes to WHO ICD-10 2010 before DB lookup
        mapped_tokens: List[str] = []
        for tok in tokens:
            if _lookup_single_icd10_token(tok, exact, undotted):
                mapped_tokens.append(tok)
            else:
                who_code = map_us_icd10cm_to_who(tok, diag_text, exact)
                mapped_tokens.append(who_code if who_code else tok)
        tokens = mapped_tokens

        canon_tokens: List[str] = []
        canon_descs: List[str] = []
        canon_kinds: List[str] = []
        canon_im = False
        unmatched_tokens: List[str] = []

        for tok in tokens:
            suffix = ""
            m_suf = re.search(r"([†*]+)$", tok)
            if m_suf:
                suffix = m_suf.group(1)
            res = _lookup_single_icd10_token(tok, exact, undotted)
            if res:
                item, kind = res
                canon_kinds.append(kind)
                if item.get("deskripsi"):
                    canon_descs.append(item["deskripsi"])
                canon_im = canon_im or bool(item.get("is_im"))
                if kind == "exact":
                    canon_tokens.append(f"{item['kode']}{suffix}")
                else:
                    canon_tokens.append(tok)
            else:
                unmatched_tokens.append(tok)

        if canon_tokens and not unmatched_tokens:
            all_exact = all(k == "exact" for k in canon_kinds)
            status = "exact" if all_exact else "parent"
            is_dagger_pair = "†" in working_code or "*" in working_code
            is_plus_pair = "+" in working_code and not is_dagger_pair
            if is_dagger_pair and len(canon_tokens) == 2:
                sep = " "
            elif is_plus_pair:
                sep = " + "
            else:
                sep = ", "
            new_code = sep.join(canon_tokens)
            db_desc = "; ".join(dict.fromkeys(canon_descs))
            replaced = bool(raw_code and new_code != raw_code) or (not raw_code and bool(new_code))
            return {
                "kode": new_code,
                "deskripsi": (db_desc if all_exact and db_desc else (ai_desc_clean or db_desc)),
                "ai_awal": raw_code if replaced else "",
                "replaced": replaced,
                "valid": True,
                "status": status,
                "db_kode": ", ".join(
                    dict.fromkeys(
                        _lookup_single_icd10_token(t, exact, undotted)[0]["kode"]  # type: ignore[index]
                        for t in tokens
                    )
                ),
                "db_deskripsi": db_desc,
                "is_im": canon_im,
                "saran_kode": "",
                "saran_deskripsi": "",
            }

        if canon_tokens and unmatched_tokens:
            val_partial = validate_icd10_against_db(
                working_code, diag_text, icd10_refs, ref_index=idx, include_saran=False
            )
            replaced = bool(raw_code and working_code != raw_code)
            return {
                "kode": working_code,
                "deskripsi": ai_desc_clean or val_partial["db_deskripsi"],
                "ai_awal": raw_code if replaced else "",
                "replaced": replaced,
                "valid": val_partial["valid"],
                "status": val_partial["status"],
                "db_kode": val_partial["matched_kode"],
                "db_deskripsi": val_partial["db_deskripsi"],
                "is_im": val_partial["is_im"],
                "saran_kode": "",
                "saran_deskripsi": "",
            }

    # AI code not found in DB (or invalid non-ICD10 string) -> find & replace from DB
    rep_kode = ""
    rep_desc = ""
    rep_im = False

    diag_clean = (diag_text or "").strip()
    if diag_clean and diag_clean != "-":
        hits = suggest_from_icd_refs(diag_clean, icd10_refs, limit=1)
        if hits:
            rep_kode = hits[0].get("kode") or ""
            rep_desc = hits[0].get("deskripsi") or ""
            rep_im = bool(hits[0].get("is_im"))
        if not rep_kode:
            rule_hits = suggest_icd10_for_text(diag_clean, extra_refs=icd10_refs, use_ref_fallback=False)
            for rh in rule_hits:
                chk = validate_icd10_against_db(
                    rh["kode"], diag_clean, icd10_refs, ref_index=idx, include_saran=False
                )
                if chk["valid"] is True:
                    rep_kode = rh["kode"]
                    rep_desc = chk["db_deskripsi"] or rh["deskripsi"]
                    rep_im = bool(chk["is_im"])
                    break
    if not rep_kode and ai_desc_clean:
        hits_desc = suggest_from_icd_refs(ai_desc_clean, icd10_refs, limit=1)
        if hits_desc:
            rep_kode = hits_desc[0].get("kode") or ""
            rep_desc = hits_desc[0].get("deskripsi") or ""
            rep_im = bool(hits_desc[0].get("is_im"))

    if rep_kode:
        obg_after = apply_obgyn_chapter15_rule(rep_kode, diag_clean, is_pregnancy)
        if obg_after:
            rep_kode = obg_after[0]
        post_val = validate_icd10_against_db(
            rep_kode, diag_clean, icd10_refs, ref_index=idx, include_saran=False
        )
        return {
            "kode": rep_kode,
            "deskripsi": post_val["db_deskripsi"] or rep_desc or ai_desc_clean,
            "ai_awal": raw_code,
            "replaced": bool(raw_code and rep_kode.upper() != raw_code),
            "valid": True if post_val["valid"] is None else post_val["valid"],
            "status": post_val["status"] or "exact",
            "db_kode": post_val["matched_kode"] or rep_kode,
            "db_deskripsi": post_val["db_deskripsi"] or rep_desc,
            "is_im": rep_im or bool(post_val["is_im"]),
            "saran_kode": "",
            "saran_deskripsi": "",
        }

    return {
        "kode": raw_code,
        "deskripsi": ai_desc_clean,
        "ai_awal": "",
        "replaced": False,
        "valid": False,
        "status": "not_found",
        "db_kode": "",
        "db_deskripsi": "",
        "is_im": False,
        "saran_kode": "",
        "saran_deskripsi": "",
    }


def _to_iso_date(val: Any) -> str:
    """Normalize a date string like YYYY-MM-DD or DD-MM-YYYY into YYYY-MM-DD."""
    if not val:
        return ""
    s = str(val).strip()
    if not s or s.lower() in {"nan", "none", "nat", "-"}:
        return ""
    for fmt in (
        "%Y-%m-%d",
        "%d-%m-%Y",
        "%d/%m/%Y",
        "%Y/%m/%d",
        "%Y%m%d",
        "%d-%m-%y",
        "%d/%m/%y",
    ):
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

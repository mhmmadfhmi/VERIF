"""Core ICD-10 lookup, validation, lead-term extraction, and auto-coding service."""

import hashlib
import json
import os
import re
from typing import Dict, List, Optional, Tuple
import httpx

from .repository import ICD10Repository

# Deterministic bilingual (Indonesian/English) clinical normalizer for offline fallback.
ABBREVIATION_MAP = [
    (r"\bt2dm\b", "diabetes mellitus type 2"),
    (r"\bt1dm\b", "diabetes mellitus type 1"),
    (r"\bdm\s*tipe\s*2\b", "diabetes mellitus type 2"),
    (r"\bdm\s*tipe\s*1\b", "diabetes mellitus type 1"),
    (r"\bdm\b", "diabetes mellitus"),
    (r"\bhtn\b", "hypertension"),
    (r"\bht\b", "hypertension"),
    (r"\bhipertensi\b", "hypertension"),
    (r"\btekanan darah tinggi\b", "high blood pressure"),
    (r"\btb\s*paru\b", "tuberculosis lung"),
    (r"\btbc\b", "tuberculosis"),
    (r"\btb\b", "tuberculosis"),
    (r"\bbta\s*\+", "confirmed by sputum microscopy"),
    (r"\bbta\s*positif\b", "confirmed by sputum microscopy"),
    (r"\bispa\b", "acute upper respiratory infection"),
    (r"\bisk\b", "urinary tract infection"),
    (r"\binfeksi saluran kemih\b", "urinary tract infection"),
    (r"\bdiarr?ho?ea\b", "diarrhea"),
    (r"\bdiare\b", "diarrhea"),
    (r"\bana?emia\b", "anemia"),
    (r"\bgastroenteritis\b", "diarrhea infectious"),
    (r"\binfeksi\b", "infectious"),
    (r"\bakut\b", "acute"),
    (r"\bkroni[ks]\b", "chronic"),
    (r"\basma\b", "asthma"),
    (r"\bapendisitis\b", "appendicitis"),
    (r"\bappendisitis\b", "appendicitis"),
    (r"\bbronkitis\b", "bronchitis"),
    (r"\bfaringitis\b", "pharyngitis"),
    (r"\bfaringotonsilitis\b", "pharyngotonsillitis"),
    (r"\blaringitis\b", "laryngitis"),
    (r"\brinitis\b", "rhinitis"),
    (r"\bsinusitis\b", "sinusitis"),
    (r"\btonsilitis\b", "tonsillitis"),
    (r"\basfiksia\b", "asphyxia"),
    (r"\bdisfagia\b", "dysphagia"),
    (r"\bdispepsia\b", "dyspepsia"),
    (r"\bsirosis\b", "cirrhosis"),
    (r"\bserumen\b", "cerumen"),
    (r"\bselulitis\b", "cellulitis"),
    (r"\babses\b", "abscess"),
    (r"\bulkus\b", "ulcer"),
    (r"\bfraktur\b", "fracture"),
    (r"\bnefritis\b", "nephritis"),
    (r"\bnefropati\b", "nephropathy"),
    (r"\bneuropati\b", "neuropathy"),
    (r"\bsistitis\b", "cystitis"),
    (r"\bkonjungtivitis\b", "conjunctivitis"),
    (r"\bhipertrofi\b", "hypertrophy"),
    (r"\bhiperplasia\b", "hyperplasia"),
    (r"\bhipotiroid\b", "hypothyroidism"),
    (r"\bhipertiroid\b", "hyperthyroidism"),
    (r"\bhemoroid\b", "haemorrhoids"),
    (r"\bkolesistitis\b", "cholecystitis"),
    (r"\bkardiomiopati\b", "cardiomyopathy"),
    (r"\befusi\b", "effusion"),
    (r"\bpleura\b", "pleural"),
    (r"\bsifilis\b", "syphilis"),
    (r"\bmuntah\b", "vomiting"),
    (r"\bmual\b", "nausea"),
    (r"\bkejang\b", "convulsion"),
    (r"\bsesak\b", "dyspnoea"),
    (r"\bbatuk\b", "cough"),
    (r"\bnyeri\b", "pain"),
    (r"\bpapiloma\b", "papilloma"),
    (r"\bkatarak\b", "cataract"),
    (r"\bdemam\b", "fever"),
    (r"\bsakit kepala\b", "headache"),
    (r"\bcefalgia\b", "headache"),
    (r"\bcephalalgia\b", "headache"),
    (r"\bgastritis\b", "gastritis"),
    (r"\bbronkopneumonia\b", "pneumonia"),
    (r"\bami\b", "myocardial infarction acute"),
    (r"\bima\b", "myocardial infarction acute"),
    (r"\binfark miokard\b", "myocardial infarction"),
    (r"\bstroke\b", "stroke"),
    (r"\bcva\b", "cerebral infarction"),
    (r"\binfark serebri\b", "cerebral infarction"),
    (r"\bkolelitiasis\b", "cholelithiasis"),
    (r"\bbatu empedu\b", "cholelithiasis"),
    (r"\bretinopati\b", "retinopathy"),
    (r"\bdiabetik\b", "diabetic"),
    (r"\bgagal jantung\b", "heart failure"),
    (r"\bjantung\b", "heart"),
    (r"\bparu\b", "lung"),
    (r"\besensial\b", "essential"),
    (r"\bintrakranial\b", "intracranial"),
    (r"\bjinak\b", "benign"),
    (r"\btipe\s*2\b", "type 2"),
    (r"\btipe\s*1\b", "type 1"),
    (r"\bdg\b", "with"),
    (r"\bdengan\b", "with"),
    (r"\btanpa\b", "without"),
    (r"\bkomplikasi\b", "complications"),
    (r"\bsopt\b", "sequelae tuberculosis"),
    (r"\bsequell?(?:a|ae|e)\s+(?:of\s+)?tb\b", "sequelae tuberculosis"),
    (r"^\s*susp\.?\s*tb\b", "observation suspected tuberculosis"),
    (r"^\s*obser[vw]asi\s+tb\b", "observation suspected tuberculosis"),
    (r"^\s*susp(?:ek|ect)?\b", "observation suspected"),
    (r"^\s*obser[vw]asi\b", "observation suspected"),
    (r"\bhiv\b", "human immunodeficiency virus disease"),
    (r"\bdown'?s?\s+syndrome\b", "down syndrome"),
    (r"\bsindrom\s+down\b", "down syndrome"),
    (r"\bvsd\b", "ventricular septal defect"),
    (r"\bhipertensi\s+pulmonal\b", "pulmonary hypertension"),
    (r"\bhipertensi\s+paru\b", "pulmonary hypertension"),
    (r"\bph\b(?!\s*[0-9])", "pulmonary hypertension"),
    (r"\badhd\b", "hyperkinetic disorder attention deficit"),
    (r"\battention[\s-]+deficit\s+hyperactivity\s+disorder\b", "hyperkinetic disorder attention deficit"),
    (r"\bgdd\b", "global developmental delay"),
    (r"\bgangguan\s+artikulasi\b", "articulation disorder"),
    (r"\bskoliosis\b", "scoliosis"),
    (r"\bafasia\b", "aphasia"),
    (r"\bhiperurisemia\b", "hyperuricemia"),
    (r"\bkonstipasi\b", "constipation"),
    (r"\bepilepsi\b", "epilepsy"),
    (r"\bmalnutrisi\b", "malnutrition"),
    (r"\brhinitis\b", "rhinitis"),
    (r"\bspondylolistesis\b", "spondylolisthesis"),
    (r"\balergi(?:k|ka)?\b", "allergic"),
    (r"\bpolineuropati\b", "polyneuropathy"),
    (r"\bhemipares[ie]s\b", "hemiplegia"),
    (r"\bhemiparase\b", "hemiplegia"),
    (r"\b[kc]ardiomegali\b", "cardiomegaly"),
    (r"\bcerebral\s+infark\b", "cerebral infarction"),
    (r"\binfark\b", "infarction"),
    (r"\bfolikulitis\b", "folliculitis"),
    (r"\bmoluscum\b", "molluscum"),
    (r"\bbronkhitis\b", "bronchitis"),
    (r"\btriger\s+finger\b", "trigger finger"),
    (r"\bparkinson\s+vaskular\b", "vascular parkinsonism"),
    (r"\bhemoptisis\b", "haemoptysis"),
    (r"\bmikosis\b", "mycosis"),
    (r"\bpseudofakia\b", "pseudophakia"),
    (r"\bpolip\s+nasal\b", "polyp nasal"),
    (r"\bdry\s+eyes?\b", "dry eye syndrome"),
    (r"\bgrave'?s?\s+disease\b", "graves disease"),
    (r"\bhyperthyroid\b", "hyperthyroidism"),
    (r"\bmuscle\s+weakness\b", "weakness muscle"),
]

KNOWN_LEAD_TERMS = [
    ("human immunodeficiency virus", "Human immunodeficiency virus disease"),
    ("high blood pressure", "High blood pressure"),
    ("diabetes", "Diabetes"),
    ("hypertension", "Hypertension"),
    ("tuberculosis", "Tuberculosis"),
    ("diarrhea", "Diarrhea"),
    ("anemia", "Anemia"),
    ("pneumonia", "Pneumonia"),
    ("asthma", "Asthma"),
    ("appendicitis", "Appendicitis"),
    ("cholelithiasis", "Cholelithiasis"),
    ("retinopathy", "Retinopathy"),
    ("infarction", "Infarction"),
    ("infection", "Infection"),
]

STOPWORDS = {"with", "without", "and", "or", "of", "the", "due", "to", "in", "by", "on", "mellitus", "disease"}
MODIFIER_ADJECTIVES = {
    "acute", "chronic", "subacute", "benign", "malignant", "primary", "secondary",
    "essential", "unspecified", "bilateral", "left", "right", "severe", "mild",
    "type", "1", "2", "complications", "intracranial", "allergic", "viral", "bacterial",
    "congestive", "ventricular",
}
ANATOMICAL_MODIFIERS = {
    "heart", "cardiac", "renal", "kidney", "lung", "pulmonary", "liver", "hepatic",
    "brain", "cerebral", "eye", "ocular", "skin", "bone", "stomach", "gastric",
    "intestinal", "bladder", "nerve", "vascular", "coronary", "respiratory",
}


def _normalize_code(kode: str) -> str:
    return kode.strip().upper().rstrip("†*")


def _code_in_range(target: str, rule_expr: str) -> bool:
    """Return True if ICD-10 code `target` matches single code or range like A00-A08."""
    t = _normalize_code(target)
    t_cat = t.split(".")[0]
    expr = _normalize_code(rule_expr)
    if "-" in expr:
        start, end = [part.strip().split(".")[0] for part in expr.split("-", 1)]
        return start <= t_cat <= end
    return t == expr or t_cat == expr


DORSOPATHY_SITE_LABELS: Dict[str, str] = {
    "0": "Multiple sites in spine",
    "1": "Occipito-atlanto-axial region",
    "2": "Cervical region",
    "3": "Cervicothoracic region",
    "4": "Thoracic region",
    "5": "Thoracolumbar region",
    "6": "Lumbar region",
    "7": "Lumbosacral region",
    "8": "Sacral and sacrococcygeal region",
    "9": "Site unspecified",
}

_DORSOPATHY_SITE_CODE_RE = re.compile(r"^(M(?:4[0-9]|5[34])\.[0-9])([0-9])$")


class ICD10Service:
    """Application service implementing PRD F4-F12."""

    def __init__(self, repo: ICD10Repository):
        self.repo = repo

    def get_meta(self) -> dict:
        return self.repo.get_meta()

    def _resolve_dorsopathy_site_detail(self, norm: str) -> Optional[dict]:
        """Support WHO ICD-10 'See site code before M40' (5th char 0-9 for M40-M49, M53-M54)."""
        m = _DORSOPATHY_SITE_CODE_RE.match(norm or "")
        if not m:
            return None
        parent_code, site_digit = m.group(1), m.group(2)
        parent_detail = self.repo.lookup_code(parent_code)
        if not parent_detail:
            return None
        site_label = DORSOPATHY_SITE_LABELS.get(site_digit, "")
        detail = dict(parent_detail)
        detail["kode"] = norm
        detail["parent"] = parent_code
        detail["judul"] = f"{parent_detail['judul']} ({site_label})" if site_label else parent_detail["judul"]
        detail["children"] = []
        return detail

    def lookup_code(self, kode: str) -> Optional[dict]:
        """F4: Return Vol 1 details for a code."""
        if not kode or not kode.strip():
            return None
        norm = _normalize_code(kode)
        return self.repo.lookup_code(norm) or self._resolve_dorsopathy_site_detail(norm)

    def search_dictionary(self, query: str) -> dict:
        """Search both Vol 1 Tabular codes and Vol 3 Index terms."""
        q = (query or "").strip()
        if not q:
            return {"vol1": [], "vol3": []}
        vol1 = self.repo.search_vol1(q, limit=25)
        tokens = [tok for tok in re.split(r"[\s,;]+", q) if tok]
        vol3 = self.repo.search_index_fts(tokens, limit=25)
        return {"vol1": vol1, "vol3": vol3}

    def validate_code(self, kode: str) -> dict:
        """F5: Verify a code exists in Vol 1 and is sufficiently specific."""
        norm = _normalize_code(kode)
        detail = self.repo.lookup_code(norm) or self._resolve_dorsopathy_site_detail(norm)
        if not detail:
            return {
                "kode": norm,
                "status": "KODE_TIDAK_DITEMUKAN",
                "valid": False,
                "alasan": f"Kode {norm} tidak ditemukan di ICD-10 Volume 1 yang aktif.",
                "subkode_tersedia": [],
                "halaman_pdf": None,
            }

        children = detail.get("children", [])
        std_children = [c for c in children if not c.get("is_im")]
        if len(norm) == 3 and std_children:
            return {
                "kode": detail["kode"],
                "judul": detail["judul"],
                "status": "KURANG_SPESIFIK",
                "valid": False,
                "alasan": f"Kode kategori {detail['kode']} memiliki {len(std_children)} subkategori 4-karakter yang lebih spesifik.",
                "subkode_tersedia": [
                    {"kode": c["kode"], "judul": c["judul"], "halaman_pdf": c["halaman_pdf"]}
                    for c in std_children
                ],
                "halaman_pdf": detail["halaman_pdf"],
            }

        return {
            "kode": detail["kode"],
            "judul": detail["judul"],
            "status": "VALID",
            "valid": True,
            "alasan": "Kode valid dan berada pada tingkat spesifisitas yang sesuai di Volume 1.",
            "subkode_tersedia": [],
            "halaman_pdf": detail["halaman_pdf"],
            "dagger": detail["dagger"],
            "asterisk": detail["asterisk"],
            "paired_code": detail["paired_code"],
            "is_im": bool(detail.get("is_im")),
            "catatan": detail.get("catatan", ""),
        }

    def extract_lead_term(self, teks: str) -> dict:
        """F6 + F12: Extract lead term and modifiers with SQLite cache and optional AI API."""
        raw = " ".join((teks or "").split())
        if not raw:
            return {
                "lead_term": "",
                "modifiers": [],
                "normalized_text": "",
                "confidence": 0.0,
                "provider": "empty",
                "cached": False,
            }

        text_hash = hashlib.sha256(f"v7:{raw.lower()}".encode("utf-8")).hexdigest()
        cached = self.repo.get_cache(text_hash)
        if cached:
            return cached

        api_key = os.getenv("ICD10_AI_API_KEY", "").strip()
        api_url = os.getenv("ICD10_AI_URL", "").strip()
        if api_key and api_url:
            ai_res = self._call_external_llm(raw, api_url, api_key)
            if ai_res:
                self.repo.set_cache(text_hash, raw, ai_res)
                return ai_res

        local_res = self._extract_lead_term_local(raw)
        self.repo.set_cache(text_hash, raw, local_res)
        return local_res

    def _call_external_llm(self, diagnosis_text: str, api_url: str, api_key: str) -> Optional[dict]:
        """Call configured OpenAI-compatible endpoint with diagnosis text only (no PII)."""
        model = os.getenv("ICD10_AI_MODEL", "gpt-4o-mini")
        prompt = (
            "Extract the ICD-10 Volume 3 English lead_term and clinical modifiers from this diagnosis text. "
            "Expand Indonesian/medical abbreviations. Respond ONLY as JSON with keys: "
            "lead_term (string), modifiers (array of strings), normalized_text (string), confidence (0..1).\n"
            f"Diagnosis: {diagnosis_text}"
        )
        try:
            resp = httpx.post(
                api_url,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.0,
                    "response_format": {"type": "json_object"},
                },
                timeout=10,
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            parsed = json.loads(content)
            return {
                "lead_term": str(parsed.get("lead_term", "")).strip(),
                "modifiers": [str(m).strip().lower() for m in parsed.get("modifiers", []) if str(m).strip()],
                "normalized_text": str(parsed.get("normalized_text", diagnosis_text)).strip(),
                "confidence": float(parsed.get("confidence", 0.75)),
                "provider": f"llm_api:{model}",
                "cached": False,
            }
        except Exception:
            return None

    def _extract_lead_term_local(self, raw: str) -> dict:
        """Deterministic bilingual normalizer fallback when no external AI key is active."""
        normalized = raw.lower()
        for pattern, replacement in ABBREVIATION_MAP:
            normalized = re.sub(pattern, replacement, normalized)
        normalized = " ".join(re.sub(r"[,;/()]+", " ", normalized).split())

        lead_term = ""
        for key, canonical in KNOWN_LEAD_TERMS:
            if key in normalized:
                if key == "high blood pressure" and not self.repo.has_main_term("high blood pressure") and self.repo.has_main_term("high"):
                    lead_term = "High"
                elif key == "diarrhea" and not self.repo.has_main_term("diarrhea") and self.repo.has_main_term("diarrhoea"):
                    lead_term = "Diarrhoea"
                elif key == "anemia" and not self.repo.has_main_term("anemia") and self.repo.has_main_term("anaemia"):
                    lead_term = "Anaemia"
                else:
                    lead_term = canonical
                break

        tokens = [tok for tok in normalized.split() if tok not in STOPWORDS]
        if not lead_term and tokens:
            # Prefer clinical condition nouns over modifier adjectives and anatomical sites (e.g. "Heart failure" -> "Failure").
            cond_hits = [
                t for t in tokens
                if t not in MODIFIER_ADJECTIVES and t not in ANATOMICAL_MODIFIERS and self.repo.has_main_term(t)
            ]
            noun_hits = cond_hits or [
                t for t in tokens if t not in MODIFIER_ADJECTIVES and self.repo.has_main_term(t)
            ]
            any_hits = noun_hits or [t for t in tokens if self.repo.has_main_term(t)]
            if any_hits:
                lead_term = any_hits[0].capitalize()
                confidence = 0.88
            else:
                lead_term = tokens[0].capitalize()
                confidence = 0.45
        elif lead_term:
            confidence = 0.88 if len(tokens) >= 1 else 0.6
        else:
            confidence = 0.2

        lead_words = set(lead_term.lower().split())
        modifiers = [
            tok for tok in normalized.split()
            if tok not in lead_words and tok not in STOPWORDS
        ]
        return {
            "lead_term": lead_term,
            "modifiers": modifiers,
            "normalized_text": normalized,
            "confidence": confidence,
            "provider": "local_normalizer",
            "cached": False,
        }

    def _find_index_guidance(self, lead_term: str, modifiers: List[str]) -> List[str]:
        """Collect free-text Vol 3 instructions (code to / see / see also) when no direct code matches."""
        mods = [m.lower() for m in modifiers if m.strip()]
        hits = self.repo.search_index_fts([lead_term] + mods if lead_term else mods, limit=15)
        guidance: List[str] = []
        lead_low = (lead_term or "").lower()
        for hit in hits:
            branch = self.repo.get_index_branch(hit["main_term_id"]) if hit.get("main_term_id") else [hit]
            for row in branch:
                row_low = row["teks"].lower()
                if row["level"] == 0 and lead_low and not row_low.startswith(lead_low):
                    continue
                if row["level"] > 0 and mods and not any(m in row_low for m in mods):
                    continue
                code_to_m = re.search(r"code to\s+(.+)$", row["teks"], re.IGNORECASE)
                if code_to_m and not row["kode_ref"]:
                    msg = f"code to {code_to_m.group(1).strip()}"
                    if msg not in guidance:
                        guidance.append(msg)
                if row.get("see") and not row["kode_ref"]:
                    msg = f"see {row['see']}"
                    if msg not in guidance:
                        guidance.append(msg)
                if row.get("see_also") and not row["kode_ref"]:
                    msg = f"see also {row['see_also']}"
                    if msg not in guidance:
                        guidance.append(msg)
        return guidance[:3]

    def search_index(self, lead_term: str, modifiers: Optional[List[str]] = None) -> List[dict]:
        """F7: Search Vol 3 index hierarchy, resolve see redirects, and score candidates."""
        mods = [m.lower() for m in (modifiers or []) if m.strip()]
        query_terms = [lead_term] + mods if lead_term else mods
        hits = self.repo.search_index_fts(query_terms, limit=20)
        if not hits:
            return []

        lead_low = (lead_term or "").lower()
        accepted_leads = {lead_low} if lead_low else set()
        main_ids: List[int] = []
        for hit in hits:
            hit_teks_low = (hit.get("teks") or "").lower()
            is_lead_hit = (
                not lead_low
                or (
                    hit.get("level") == 0
                    and bool(re.match(rf"^{re.escape(lead_low)}(?:[\s,(]|$)", hit_teks_low))
                )
            )
            if hit.get("see") and is_lead_hit:
                see_parts = [p.strip() for p in hit["see"].split(",") if p.strip()]
                if see_parts:
                    accepted_leads.add(see_parts[0].lower())
                    if not mods and len(see_parts) > 1:
                        for part in see_parts[1:]:
                            for w in part.lower().split():
                                if w not in STOPWORDS and w not in mods:
                                    mods.append(w)
                redirect_hits = self.repo.search_index_fts([hit["see"]], limit=10)
                for r in redirect_hits:
                    if r["main_term_id"] and r["main_term_id"] not in main_ids:
                        main_ids.append(r["main_term_id"])
            if is_lead_hit and hit.get("level") == 0 and hit.get("see_also") and lead_low:
                sa_lead = hit["see_also"].split(",")[0].strip().lower()
                if sa_lead and sa_lead not in {"condition", "disease", "disorder"}:
                    accepted_leads.add(sa_lead)
            if hit["main_term_id"] and hit["main_term_id"] not in main_ids:
                main_ids.append(hit["main_term_id"])

        candidates: Dict[str, dict] = {}
        query_mod_text = " ".join(mods)
        query_full_text = f"{lead_low} {query_mod_text}".strip()

        # Prepare modifier tokens once outside the branch loop.
        eff_mods = [m for m in mods if m not in {"type", "1", "2"}]
        if "type 2" in query_mod_text:
            eff_mods.append("type 2")
        if "type 1" in query_mod_text:
            eff_mods.append("type 1")

        _non_index_mods = {
            "left", "right", "dextra", "dektra", "sinistra", "sin", "dex", "dx",
            "improving", "perbaikan", "stabil", "stable", "kontrol", "control",
            "mild", "moderate", "severe", "grade", "stage",
        }
        _unstated_path_qualifiers = (
            "pregnancy", "childbirth", "puerperium", "maternal", "neonatal", "newborn",
            "congenital", "traumatic", "epidemic", "temporomandibular", "anal",
            "ejaculatory", "hypoxemia", "hypoxaemia", "syphilitic", "tuberculous",
            "postprocedural", "psychogenic", "hysterical", "hysteria", "hereditary",
            "familial", "bornholm", "costen", "nonorganic",
        )

        for mid in main_ids:
            branch = self.repo.get_index_branch(mid)
            by_id = {row["id"]: row for row in branch}
            branch_has_e11 = any("e11.-" in r["teks"].lower() for r in branch)
            for row in branch:
                # Rule A: single lead term without modifiers must NOT descend into "-" sub-terms.
                if not eff_mods and row["level"] > 0:
                    continue

                code_ref = row["kode_ref"]
                alt_dagger = row["kode_alt_dagger"]
                row_low = row["teks"].lower()
                combined_rule_text = f"{row['teks']} {row.get('see', '')} {row.get('see_also', '')}"
                sub4_m = re.search(
                    r"\b([A-Z]\d{2})\s*[-\u2013]\s*([A-Z]\d{2})[,]?\s+with\s+f\s*ourth\s+character\s+\.(\d)",
                    combined_rule_text,
                    re.IGNORECASE,
                )
                if sub4_m and sub4_m.group(1) == "E10":
                    digit = sub4_m.group(3)
                    if "type 1" in query_mod_text or "insulin-dependent" in query_mod_text:
                        target_dm = f"E10.{digit}"
                    elif "type 2" in query_mod_text or "non-insulin-dependent" in query_mod_text or branch_has_e11:
                        target_dm = f"E11.{digit}"
                    else:
                        target_dm = f"E14.{digit}"
                    if alt_dagger and alt_dagger.startswith("E14."):
                        alt_dagger = target_dm
                    elif not code_ref:
                        code_ref = target_dm
                elif not code_ref and sub4_m:
                    start_c, end_c, digit = sub4_m.group(1), sub4_m.group(2), sub4_m.group(3)
                    if start_c in ("F10", "F11") and end_c == "F19":
                        code_ref = f"F10.{digit}" if "alcohol" in query_mod_text else f"F19.{digit}"
                    elif start_c == "N00" and end_c == "N07":
                        code_ref = f"N05.{digit}"
                    else:
                        code_ref = f"{start_c}.{digit}"

                if not code_ref:
                    # Recover codes split by PDF space (e.g. "A09 .9") or trailing code in see_also.
                    tail_m = re.search(r"\b([A-Z]\d{2}(?:\s*\.\s*\d)?)\s*$", row["teks"])
                    if not tail_m and row.get("see_also"):
                        tail_m = re.search(r"\b([A-Z]\d{2}(?:\s*\.\s*\d)?)\s*$", row["see_also"])
                    if tail_m:
                        code_ref = re.sub(r"\s+", "", tail_m.group(1))
                    else:
                        cat_dash_m = re.search(r"\b([A-Z]\d{2})\.-", row["teks"])
                        if cat_dash_m:
                            code_ref = cat_dash_m.group(1)
                if not code_ref:
                    continue

                path_parts = []
                cur = row
                while cur:
                    path_parts.append(cur["teks"])
                    cur = by_id.get(cur["parent_id"]) if cur["parent_id"] else None
                path_parts.reverse()
                full_path = " > ".join(path_parts)
                path_low = " ".join(path_parts).lower()
                main_low = (path_parts[0] if path_parts else "").lower()
                main_matches_lead = bool(
                    accepted_leads
                    and any(re.match(rf"^{re.escape(al)}(?:[\s,(]|$)", main_low) for al in accepted_leads)
                )

                if not eff_mods:
                    if not main_matches_lead:
                        continue
                    if code_ref == "E14":
                        code_ref = "E14.9"
                    score = 0.92
                else:
                    # Guard: when a lead term is given, NEVER return completely unrelated branches
                    # that do not match the lead term (nor any 'see' redirect) anywhere in the branch path.
                    # Fixes e.g. Hemiparesis+right -> F07.8, Myalgia+rhomboid -> K14.2, Spasm+muscle -> G71.0.
                    if lead_low and not main_matches_lead and not any(al in path_low for al in accepted_leads):
                        continue

                    matched_mods = 0
                    row_matched_mods = 0
                    for mod in eff_mods:
                        if mod == "type 2":
                            hit = any(k in path_low for k in ("type 2", "type ii", "non-insulin-dependent"))
                            row_hit = any(k in row_low for k in ("type 2", "type ii", "non-insulin-dependent"))
                        elif mod == "type 1":
                            hit = any(k in path_low for k in ("type 1", "type i ", "type i)", "insulin-dependent"))
                            row_hit = any(k in row_low for k in ("type 1", "type i ", "type i)", "insulin-dependent"))
                        else:
                            hit = mod in path_low
                            row_hit = mod in row_low
                        if hit:
                            matched_mods += 1
                        if row_hit:
                            row_matched_mods += 1

                    # Rule B: never jump into "-" sub-terms whose qualifiers were not stated.
                    if row["level"] > 0 and row_matched_mods == 0:
                        continue

                    if row["level"] == 0 and main_matches_lead and matched_mods == 0:
                        # Exact level-0 main-term match when modifiers are non-indexable laterality/region/progress
                        # (e.g. Hemiparesis+right -> G81.9, Myalgia+hip/rhomboid -> M79.1, Spondylolisthesis+lumbar -> M43.1).
                        only_non_index = all(m in _non_index_mods for m in eff_mods)
                        score = 0.88 if only_non_index else 0.72
                    else:
                        score = 0.10 if (lead_low and (main_matches_lead or lead_low in path_low)) else 0.05
                        if main_matches_lead:
                            score += 0.30
                        elif lead_low and main_low.startswith(lead_low):
                            score += 0.25
                        score += 0.45 * (matched_mods / len(eff_mods))
                        score += 0.10 * (row_matched_mods / len(eff_mods))

                        if "." in code_ref and row_matched_mods > 0:
                            score += 0.04
                        if row["level"] > matched_mods:
                            score -= 0.08 * (row["level"] - matched_mods)

                    if code_ref in ("E10", "E11", "E14") and all(
                        m in {"type 1", "type 2", "without", "complications"} for m in eff_mods
                    ):
                        code_ref = f"{code_ref}.9"
                        score += 0.04

                    sub_path_low = " ".join(path_parts[1:]).lower() if len(path_parts) > 1 else ""
                    for special in _unstated_path_qualifiers:
                        if re.search(rf"\b{re.escape(special)}\b", path_low) and special not in query_full_text:
                            score -= 0.55 if (sub_path_low and re.search(rf"\b{re.escape(special)}\b", sub_path_low)) else 0.45

                    # Guard against jumping through an unstated intermediate clinical branch
                    # (e.g. Spondylolisthesis > traumatic (old) > acute (lumbar) -> S33.1 when "traumatic" was never stated).
                    if row["level"] >= 2 and len(path_parts) >= 3:
                        for mid_part in path_parts[1:-1]:
                            mid_words = {
                                w for w in re.findall(r"[a-z]+", mid_part.lower())
                                if len(w) >= 4 and w not in STOPWORDS and w not in {"continued", "with", "without", "other"}
                            }
                            if mid_words and not any(w in query_full_text for w in mid_words):
                                score -= 0.35

                score = round(max(0.05, min(0.99, score)), 2)

                primary_code = alt_dagger or code_ref
                paired_asterisk = code_ref if alt_dagger else ""
                existing = candidates.get(primary_code)
                if not existing or (score, -row["level"]) > (existing["skor"], -existing["_level"]):
                    candidates[primary_code] = {
                        "kode": primary_code,
                        "paired_asterisk": paired_asterisk,
                        "jalur_index": full_path,
                        "skor": score,
                        "halaman_index_pdf": row["halaman_pdf"],
                        "_level": row["level"],
                    }

        ranked = sorted(candidates.values(), key=lambda c: (-c["skor"], c["_level"], c["kode"]))
        for item in ranked:
            item.pop("_level", None)
        return ranked

    def check_excludes(self, daftar_kode: List[str]) -> List[dict]:
        """F8: Detect pairwise Excludes violations among codes in the same case."""
        clean_codes = [_normalize_code(k) for k in daftar_kode if k and k.strip()]
        conflicts = []
        seen_pairs = set()

        for src in clean_codes:
            rules = self.repo.get_excludes_for(src)
            for rule in rules:
                excluded_expr = rule["kode_atau_rentang_dikecualikan"]
                teks_asli_low = (rule.get("teks_asli") or "").lower()
                # WHO Vol.1 I10 "Excludes: involving vessels of: brain (I60-I69); eye (H35.0)"
                # means hypertensive encephalopathy/retinopathy belongs in I60-I69/H35.0,
                # NOT that essential hypertension (I10) cannot coexist with stroke sequelae (I69.3).
                if src == "I10" and "involving vessels of:" in teks_asli_low:
                    continue
                for other in clean_codes:
                    if other == src:
                        continue
                    if _code_in_range(other, excluded_expr):
                        pair_key = tuple(sorted([src, other]))
                        if pair_key in seen_pairs:
                            continue
                        seen_pairs.add(pair_key)
                        conflicts.append(
                            {
                                "kode_sumber": src,
                                "kode_konflik": other,
                                "aturan": excluded_expr,
                                "teks_asli": rule["teks_asli"],
                            }
                        )
        return conflicts

    def check_dagger_asterisk(self, daftar_kode: List[str]) -> List[dict]:
        """F9: Verify every dagger (†) or asterisk (*) code has its paired counterpart."""
        clean_set = {_normalize_code(k) for k in daftar_kode if k and k.strip()}
        details = {c: self.repo.lookup_code(c) for c in clean_set}
        issues = []

        def asterisk_accepts_dagger(ast_detail: dict, dag_code: str) -> bool:
            text_blob = f"{ast_detail.get('paired_code', '')}† {ast_detail.get('judul', '')} {ast_detail.get('includes_text', '')} {ast_detail.get('catatan', '')}"
            for expr in re.findall(r"\b([A-Z]\d{2}(?:\.\d)?(?:\s*-\s*[A-Z]\d{2}(?:\.\d)?)?)", text_blob):
                if _code_in_range(dag_code, expr):
                    return True
            return False

        for code in sorted(clean_set):
            detail = details.get(code)
            if not detail:
                continue

            if detail["dagger"]:
                explicit_ast = set(
                    re.findall(
                        r"\b([A-Z]\d{2}(?:\.\d)?)\*",
                        f"{detail.get('judul', '')} {detail.get('includes_text', '')}",
                    )
                )
                if detail.get("paired_code"):
                    explicit_ast.add(_normalize_code(detail["paired_code"]))
                # Satisfied if any present asterisk code is explicitly expected OR references this dagger code/range.
                satisfied = any(
                    other in explicit_ast
                    or (
                        details.get(other)
                        and details[other]["asterisk"]
                        and (asterisk_accepts_dagger(details[other], detail["kode"]) or not explicit_ast)
                    )
                    for other in clean_set
                    if other != code and details.get(other) and details[other]["asterisk"]
                )
                if not satisfied and explicit_ast:
                    hint = ", ".join(f"{a}*" for a in sorted(explicit_ast))
                    issues.append(
                        {
                            "kode": detail["kode"],
                            "jenis": "dagger_tanpa_asterisk",
                            "pasangan_diperlukan": hint,
                            "alasan": f"Kode etiologi {detail['kode']}† memerlukan kode manifestasi ({hint}).",
                        }
                    )

            if detail["asterisk"]:
                dagger_present = [
                    other for other in clean_set
                    if other != code and details.get(other) and details[other]["dagger"]
                ]
                explicit_dag = re.findall(
                    r"\b([A-Z]\d{2}(?:\.\d)?(?:\s*-\s*[A-Z]\d{2}(?:\.\d)?)?)†",
                    f"{detail.get('judul', '')} {detail.get('includes_text', '')}",
                )
                if detail.get("paired_code"):
                    explicit_dag.append(_normalize_code(detail["paired_code"]))
                if explicit_dag:
                    satisfied = any(
                        _code_in_range(d, expr)
                        for d in clean_set if d != code
                        for expr in explicit_dag
                    )
                else:
                    satisfied = len(dagger_present) > 0
                if not satisfied:
                    hint = ", ".join(f"{d}†" for d in explicit_dag) if explicit_dag else "kode etiologi (†)"
                    issues.append(
                        {
                            "kode": detail["kode"],
                            "jenis": "asterisk_tanpa_dagger",
                            "pasangan_diperlukan": hint,
                            "alasan": f"Kode manifestasi {detail['kode']}* memerlukan {hint}.",
                        }
                    )
        return issues

    def suggest_code(self, teks: str, context_codes: Optional[List[str]] = None) -> dict:
        """F10: End-to-end auto-coding: extract lead term -> Vol 3 -> Vol 1 verification."""
        from app.services.coding_helper import (
            ICD10_RULES,
            apply_clinical_im_decision_rules,
            normalize_clinical_diagnosis_text,
            split_dental_fdi_notation,
        )

        cleaned_dental, _ = split_dental_fdi_notation(teks or "")
        norm_teks = normalize_clinical_diagnosis_text(teks or "") or (teks or "")
        extraction = self.extract_lead_term(norm_teks)
        if not extraction["lead_term"]:
            return {
                "teks_diagnosa": teks,
                "kode_otomatis": None,
                "judul_kode": None,
                "status": "TIDAK_ADA_KANDIDAT",
                "alasan": "Teks diagnosa kosong atau tidak mengandung istilah medis yang dapat diekstrak.",
                "ekstraksi": extraction,
                "alternatif": [],
                "halaman_pdf": None,
            }

        raw_candidates = self.search_index(extraction["lead_term"], extraction["modifiers"])
        verified_candidates = []
        seen_vcodes = set()

        # Pemicu D: prioritize official IM codes whose Includes text explicitly matches normalized diagnosis
        norm_low = norm_teks.strip().lower()
        if len(norm_low) >= 4:
            for vh in self.repo.search_vol1(norm_teks, limit=15):
                if not vh.get("is_im"):
                    continue
                inc_low = str(vh.get("includes_text") or "").lower()
                if inc_low and norm_low in inc_low:
                    vol1 = self.validate_code(vh["kode"])
                    if vol1["status"] != "KODE_TIDAK_DITEMUKAN" and vol1["kode"] not in seen_vcodes:
                        seen_vcodes.add(vol1["kode"])
                        verified_candidates.append(
                            {
                                "kode": vol1["kode"],
                                "judul": vol1.get("judul", ""),
                                "skor": 1.0,
                                "status_vol1": vol1["status"],
                                "jalur_index": f"IM Includes ({vh['kode']})",
                                "paired_asterisk": vol1.get("paired_code", ""),
                                "is_im": True,
                                "catatan": vol1.get("catatan", ""),
                                "halaman_vol1_pdf": vol1.get("halaman_pdf"),
                                "halaman_index_pdf": None,
                            }
                        )

        for cand in raw_candidates:
            vol1 = self.validate_code(cand["kode"])
            if vol1["status"] == "KODE_TIDAK_DITEMUKAN" or vol1["kode"] in seen_vcodes:
                continue
            seen_vcodes.add(vol1["kode"])
            verified_candidates.append(
                {
                    "kode": vol1["kode"],
                    "judul": vol1.get("judul", ""),
                    "skor": cand["skor"],
                    "status_vol1": vol1["status"],
                    "jalur_index": cand["jalur_index"],
                    "paired_asterisk": cand.get("paired_asterisk", "") or vol1.get("paired_code", ""),
                    "is_im": bool(vol1.get("is_im")),
                    "catatan": vol1.get("catatan", ""),
                    "halaman_vol1_pdf": vol1.get("halaman_pdf"),
                    "halaman_index_pdf": cand.get("halaman_index_pdf"),
                }
            )

        # Fallback via clinical/Indonesian abbreviation & dental FDI dictionary when Vol 3 has no strong hit
        rule_low = (cleaned_dental or norm_teks).lower()
        is_leading_susp = bool(re.match(r"^\s*(?:susp(?:ek|ect)?\.?|obs(?:ervasi)?\.?)\b", rule_low))
        is_hnp_susp = is_leading_susp or bool(
            re.search(
                r"\b(?:susp(?:ek|ect)?\.?|obs(?:ervasi)?\.?)\s+(?:[^\s;,()]+\s+){0,2}(?:hnp|hernia)\b",
                rule_low,
            )
        )
        if not verified_candidates or float(verified_candidates[0].get("skor") or 0.0) < 0.75:
            for keywords, rule_code, _desc in ICD10_RULES:
                if rule_code in {"Z03.0", "Z03.8"} and not is_leading_susp:
                    continue
                if rule_code.startswith("M51") and is_hnp_susp:
                    continue
                if any(
                    (re.search(rf"\b{re.escape(kw)}\b", rule_low) if len(kw) <= 4 else kw in rule_low)
                    for kw in keywords
                ):
                    base_rule_code = rule_code.split()[0].rstrip("†+*")
                    vol1 = self.validate_code(base_rule_code)
                    if vol1["status"] != "KODE_TIDAK_DITEMUKAN":
                        hit_cand = {
                            "kode": vol1["kode"],
                            "judul": vol1.get("judul", ""),
                            "skor": 0.95,
                            "status_vol1": vol1["status"],
                            "jalur_index": f"Normalisasi Klinis ({rule_low[:40]})",
                            "paired_asterisk": vol1.get("paired_code", ""),
                            "is_im": bool(vol1.get("is_im")),
                            "catatan": vol1.get("catatan", ""),
                            "halaman_vol1_pdf": vol1.get("halaman_pdf"),
                            "halaman_index_pdf": None,
                        }
                        verified_candidates = [hit_cand] + [c for c in verified_candidates if c["kode"] != vol1["kode"]]
                        extraction["confidence"] = max(float(extraction.get("confidence") or 0.0), 0.92)
                        break

        if not verified_candidates:
            guidance = self._find_index_guidance(extraction["lead_term"], extraction["modifiers"])
            reason = (
                f"Lead term '{extraction['lead_term']}' merujuk ke instruksi Volume 3 ({'; '.join(guidance)}); "
                "lengkapi tipe/lokasi spesifik."
                if guidance
                else f"Lead term '{extraction['lead_term']}' tidak menghasilkan kandidat valid di kamus aktif."
            )
            return {
                "teks_diagnosa": teks,
                "kode_otomatis": None,
                "judul_kode": None,
                "status": "TIDAK_ADA_KANDIDAT",
                "alasan": reason,
                "instruksi_vol3": guidance,
                "ekstraksi": extraction,
                "alternatif": [],
                "halaman_pdf": None,
            }

        # Strict WHO Volume 3 -> Volume 1 rule: do NOT auto-promote standard WHO codes into ICD-10 IM
        # unspecified extensions. Only expand genuine WHO 3-char non-leaf categories (KURANG_SPESIFIK)
        # to their standard WHO .9 subcategory when available.
        if verified_candidates[0]["status_vol1"] == "KURANG_SPESIFIK":
            cat3_code = verified_candidates[0]["kode"]
            sub9 = self.validate_code(f"{cat3_code}.9")
            if sub9["status"] == "VALID" and not sub9.get("is_im"):
                top = verified_candidates[0]
                promoted = {
                    "kode": sub9["kode"],
                    "judul": sub9.get("judul", ""),
                    "skor": top["skor"],
                    "status_vol1": "VALID",
                    "jalur_index": f"{top['jalur_index']} (karakter ke-4 .9 untuk kondisi tidak spesifik)",
                    "paired_asterisk": sub9.get("paired_code", ""),
                    "is_im": False,
                    "catatan": sub9.get("catatan", ""),
                    "halaman_vol1_pdf": sub9.get("halaman_pdf"),
                    "halaman_index_pdf": top.get("halaman_index_pdf"),
                }
                verified_candidates = [promoted] + [c for c in verified_candidates if c["kode"] != sub9["kode"]]

        best = verified_candidates[0]
        im_decision = apply_clinical_im_decision_rules(best["kode"], teks)
        if im_decision and im_decision[0] != best["kode"]:
            vol1_im = self.validate_code(im_decision[0])
            if vol1_im["status"] != "KODE_TIDAK_DITEMUKAN":
                promoted_im = {
                    "kode": vol1_im["kode"],
                    "judul": vol1_im.get("judul") or im_decision[1],
                    "skor": best["skor"],
                    "status_vol1": vol1_im["status"],
                    "jalur_index": f"{best['jalur_index']} -> Aturan IM ({vol1_im['kode']})",
                    "paired_asterisk": vol1_im.get("paired_code", ""),
                    "is_im": bool(vol1_im.get("is_im") or im_decision[2]),
                    "catatan": vol1_im.get("catatan", ""),
                    "halaman_vol1_pdf": vol1_im.get("halaman_pdf"),
                    "halaman_index_pdf": best.get("halaman_index_pdf"),
                }
                verified_candidates = [promoted_im] + [c for c in verified_candidates if c["kode"] != vol1_im["kode"]]
                best = promoted_im
        other_codes = [_normalize_code(c) for c in (context_codes or []) if c and c.strip()]
        case_codes = list(dict.fromkeys([best["kode"]] + other_codes))

        excludes_conflicts = self.check_excludes(case_codes)
        relevant_excludes = [
            ex for ex in excludes_conflicts if best["kode"] in (ex["kode_sumber"], ex["kode_konflik"])
        ]
        dagger_issues = [
            di for di in self.check_dagger_asterisk(case_codes) if di["kode"] == best["kode"]
        ]

        if relevant_excludes:
            status = "MELANGGAR_EXCLUDES"
            first_ex = relevant_excludes[0]
            alasan = (
                f"Kode {best['kode']} berkonflik Excludes dengan {first_ex['kode_konflik'] if first_ex['kode_sumber'] == best['kode'] else first_ex['kode_sumber']}: "
                f"{first_ex['teks_asli']}."
            )
        elif dagger_issues:
            status = "DAGGER_ASTERISK_TIDAK_LENGKAP"
            alasan = dagger_issues[0]["alasan"]
        elif best["status_vol1"] == "KURANG_SPESIFIK":
            status = "KURANG_SPESIFIK"
            alasan = f"Kandidat terbaik {best['kode']} masih tingkat 3-karakter; perlu subkode 4-karakter."
        elif extraction["confidence"] < 0.65 or best["skor"] < 0.55:
            status = "PERLU_REVIEW"
            alasan = (
                f"Keyakinan pencocokan rendah (ekstraksi {extraction['confidence']:.2f}, skor {best['skor']:.2f}); "
                "perlu verifikasi koder."
            )
        else:
            status = "VALID"
            alasan = f"Terverifikasi di Volume 1 ({best['kode']}) melalui jalur Index: {best['jalur_index']}."

        return {
            "teks_diagnosa": teks,
            "kode_otomatis": best["kode"],
            "judul_kode": best["judul"],
            "paired_asterisk": best.get("paired_asterisk", ""),
            "is_im": bool(best.get("is_im")),
            "catatan_koder": best.get("catatan", ""),
            "status": status,
            "alasan": alasan,
            "ekstraksi": extraction,
            "alternatif": verified_candidates,
            "konflik_excludes": relevant_excludes,
            "isu_dagger_asterisk": dagger_issues,
            "halaman_pdf": {
                "vol1": best["halaman_vol1_pdf"],
                "vol3": best["halaman_index_pdf"],
            },
        }

    def check_combination_rules(
        self,
        results: List[dict],
        enable_ba_rules: bool = True,
    ) -> List[dict]:
        """Detect Vol 1 Excludes/Includes and BA Kesepakatan combination rules across diagnoses in one case."""
        combos = []
        seen_keys = set()

        def row_text_blob(entry: dict) -> str:
            parts = [
                entry.get("teks_diagnosa") or "",
                entry.get("judul_kode") or "",
                (entry.get("ekstraksi") or {}).get("lead_term") or "",
            ]
            return " ".join(parts).lower()

        codes_present = {entry.get("kode_otomatis") for entry in results if entry.get("kode_otomatis")}
        has_ht = any(c == "I10" for c in codes_present)
        has_hf = any(c.startswith("I50") or c == "I11.0" for c in codes_present)
        has_rf = any(c.startswith(("N18", "N19", "I12")) for c in codes_present)
        is_ckd_stage5 = any(
            (entry.get("kode_otomatis") or "").upper() == "N18.5"
            or (
                (
                    (entry.get("kode_otomatis") or "").startswith(("N18", "N19", "I12", "I13"))
                    or bool(re.search(r"\b(?:ckd|pgk|renal|ginjal)\b", row_text_blob(entry)))
                )
                and bool(
                    re.search(
                        r"\b(?:stage|st\.?|std|grade|gr)\s*5\b|\bg5\b|\besrd\b|\bon\s+hd\b|\bhemodial[iy]s",
                        row_text_blob(entry),
                    )
                )
            )
            for entry in results
        )

        # 1. Dynamic Vol 1 Excludes "(due to | with) <condition> (<code_ref>)" triggers.
        for entry in results:
            src_code = entry.get("kode_otomatis")
            if not src_code:
                continue
            cat3 = src_code.split(".")[0]
            detail = self.repo.lookup_code(cat3) or self.repo.lookup_code(src_code)
            if not detail or not detail.get("excludes_text"):
                continue

            for conn_kw, raw_phrase, raw_target in re.findall(
                r"\b(due to|with)\s+([a-z][a-z\s,/·-]{2,45}?)\s*\(\s*([A-Z]\d{2}(?:\.\d|\.-)?)\s*\)",
                detail["excludes_text"],
                re.IGNORECASE,
            ):
                phrase_clean = " ".join(raw_phrase.replace("·", " ").split()).strip(" ,.-").lower()
                phrase_tokens = [w for w in re.split(r"[\s,/-]+", phrase_clean) if len(w) >= 4 and w not in STOPWORDS]
                if not phrase_tokens:
                    continue

                target_base = raw_target.replace(".-", "")
                for other in results:
                    other_code = other.get("kode_otomatis")
                    if not other_code or other_code == src_code or other_code.startswith(target_base):
                        continue
                    blob = row_text_blob(other)
                    matched = all(tok in blob for tok in phrase_tokens)
                    if not matched and "renal" in phrase_tokens and other_code.startswith(("N18", "N19", "I12")):
                        matched = True
                    if matched and "renal" in phrase_tokens and other_code.startswith("N17"):
                        matched = False
                    # Guard: WHO 'due to hypertension (I11/I12/I13)' refers to systemic hypertension (I10-I15),
                    # never pulmonary (I27.*), portal (K76.6), intracranial (G93.2), or ocular (H40.0) hypertension.
                    if matched and target_base in {"I11", "I11.0", "I12", "I13"} and "hypertension" in phrase_tokens:
                        if not (other_code == "I10" or other_code.startswith(("I11", "I12", "I13", "I15"))):
                            matched = False
                    if not matched:
                        continue

                    resolved_target = target_base
                    if target_base == "I13":
                        if has_hf and has_rf:
                            resolved_target = "I13.2" if is_ckd_stage5 else "I13.0"
                        elif has_hf:
                            resolved_target = "I13.0"
                        elif has_rf:
                            resolved_target = "I13.1"
                    elif target_base == "K80" and src_code.startswith("K81"):
                        resolved_target = "K80.1"

                    target_detail = self.repo.lookup_code(resolved_target)
                    if not target_detail:
                        continue
                    key = (tuple(sorted([src_code, other_code])), target_detail["kode"])
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    combos.append(
                        {
                            "kode_gabungan": target_detail["kode"],
                            "judul": target_detail["judul"],
                            "dari_kode": [src_code, other_code],
                            "sumber_aturan": (
                                f"Aturan Excludes pada {detail['kode']} (Vol.1 hal. {detail.get('halaman_pdf') or '-'}): "
                                f"'{conn_kw} {phrase_clean} ({raw_target})'. Gabungkan {src_code} + {other_code} menjadi {target_detail['kode']}."
                            ),
                            "halaman_pdf": target_detail.get("halaman_pdf"),
                        }
                    )

        # 2. Vol 1 Includes combination rules for hypertensive renal / cardiorenal disease.
        if has_ht and has_rf and not has_hf:
            i12_detail = self.repo.lookup_code("I12.0") or self.repo.lookup_code("I12")
            rf_code = next((c for c in codes_present if c.startswith(("N18", "N19"))), "")
            if i12_detail and rf_code:
                key = (tuple(sorted(["I10", rf_code])), i12_detail["kode"])
                if key not in seen_keys:
                    seen_keys.add(key)
                    combos.append(
                        {
                            "kode_gabungan": i12_detail["kode"],
                            "judul": i12_detail["judul"],
                            "dari_kode": ["I10", rf_code],
                            "sumber_aturan": (
                                f"Aturan Includes pada I12 (Vol.1 hal. {i12_detail.get('halaman_pdf') or '-'}): "
                                f"kondisi ginjal ({rf_code}) akibat hipertensi (I10) dikodekan sebagai {i12_detail['kode']}."
                            ),
                            "halaman_pdf": i12_detail.get("halaman_pdf"),
                        }
                    )

        has_i13 = any(c.startswith("I13") for c in codes_present)
        if (
            (has_hf and has_rf)
            or (any(c.startswith("I11") for c in codes_present) and any(c.startswith("I12") for c in codes_present))
            or (has_i13 and any(c == "I10" or c.startswith(("I11", "I12", "I50", "N18", "N19")) for c in codes_present))
        ):
            target_i13 = "I13.2" if is_ckd_stage5 else "I13.0"
            i13_detail = self.repo.lookup_code(target_i13) or self.repo.lookup_code("I13")
            involved = sorted(
                [
                    c for c in codes_present
                    if c == "I10"
                    or c.startswith(("I11", "I12", "I13", "I50", "N18", "N19"))
                    or ((has_hf or has_i13) and (c == "J81" or c.startswith("J81.")))
                ]
            )
            if i13_detail and len(involved) >= 2:
                key = (tuple(involved), i13_detail["kode"])
                if key not in seen_keys:
                    seen_keys.add(key)
                    combos.append(
                        {
                            "kode_gabungan": i13_detail["kode"],
                            "judul": i13_detail["judul"],
                            "dari_kode": involved,
                            "sumber_aturan": (
                                f"Aturan Includes pada I13 (Vol.1 hal. {i13_detail.get('halaman_pdf') or '-'}): "
                                f"gabungkan keterlibatan jantung dan ginjal hipertensif menjadi {i13_detail['kode']}."
                            ),
                            "halaman_pdf": i13_detail.get("halaman_pdf"),
                        }
                    )

        # 2b. Vol 1 Includes on I11: HHD (I11.*) already includes HT (I10), and HHD + HF (I50.*) -> I11.0 (when no CKD/I13)
        if not has_rf and not has_i13:
            i11_codes = sorted(c for c in codes_present if c.startswith("I11"))
            if i11_codes:
                has_i11_0 = "I11.0" in i11_codes
                if has_i11_0 or has_hf:
                    target_i11 = "I11.0"
                else:
                    target_i11 = i11_codes[0]
                i11_detail = self.repo.lookup_code(target_i11) or self.repo.lookup_code("I11")
                involved_i11 = sorted(
                    [
                        c for c in codes_present
                        if c == "I10"
                        or c.startswith(("I11", "I50"))
                        or ((has_i11_0 or has_hf) and (c == "J81" or c.startswith("J81.")))
                    ]
                )
                if i11_detail and len(involved_i11) >= 2:
                    key = (tuple(involved_i11), i11_detail["kode"])
                    if key not in seen_keys:
                        seen_keys.add(key)
                        combos.append(
                            {
                                "kode_gabungan": i11_detail["kode"],
                                "judul": i11_detail["judul"],
                                "dari_kode": involved_i11,
                                "sumber_aturan": (
                                    f"Aturan Includes pada I11 (Vol.1 hal. {i11_detail.get('halaman_pdf') or '-'}): "
                                    f"gabungkan hipertensi/gagal jantung hipertensif ({', '.join(involved_i11)}) menjadi {i11_detail['kode']}."
                                ),
                                "halaman_pdf": i11_detail.get("halaman_pdf"),
                            }
                        )

        # 3. Vol 1 Excludes: tuberculous pneumothorax (current disease) is included in A15-A16, not J93.-
        tb_codes = sorted(c for c in codes_present if c.startswith(("A15", "A16")))
        j93_codes = sorted(c for c in codes_present if c.startswith("J93"))
        if tb_codes and j93_codes:
            tb_code = tb_codes[0]
            tb_detail = self.repo.lookup_code(tb_code)
            j93_detail = self.repo.lookup_code("J93") or self.repo.lookup_code(j93_codes[0])
            if tb_detail:
                for j_code in j93_codes:
                    key = (tuple(sorted([tb_code, j_code])), tb_detail["kode"])
                    if key not in seen_keys:
                        seen_keys.add(key)
                        combos.append(
                            {
                                "kode_gabungan": tb_detail["kode"],
                                "judul": tb_detail["judul"],
                                "dari_kode": [tb_code, j_code],
                                "sumber_aturan": (
                                    f"Aturan Excludes pada J93 (Vol.1 hal. {(j93_detail or {}).get('halaman_pdf') or '-'}): "
                                    f"'pneumothorax tuberculous (current disease) (A15-A16)'. "
                                    f"Gabungkan {tb_code} + {j_code} menjadi {tb_detail['kode']}."
                                ),
                                "halaman_pdf": tb_detail.get("halaman_pdf"),
                            }
                        )

        # 3b. Vol 1 Excludes on J81: pulmonary oedema with mention of heart disease NOS or heart failure -> I50.1 / I11.0 / I13.*
        j81_codes = sorted(c for c in codes_present if c == "J81" or c.startswith("J81."))
        if j81_codes:
            i13_hf_codes = sorted(c for c in codes_present if c in {"I13.0", "I13.2"})
            i11_0_codes = sorted(c for c in codes_present if c == "I11.0")
            i50_hf_codes = sorted(c for c in codes_present if c in {"I50", "I50.0", "I50.9"})
            j81_detail = self.repo.lookup_code("J81")
            if i13_hf_codes:
                tgt_code = "I13.2" if "I13.2" in i13_hf_codes else "I13.0"
                tgt_detail = self.repo.lookup_code(tgt_code)
                if tgt_detail:
                    for src_c in i13_hf_codes:
                        for j81_c in j81_codes:
                            key = (tuple(sorted([src_c, j81_c])), tgt_detail["kode"])
                            if key not in seen_keys:
                                seen_keys.add(key)
                                combos.append(
                                    {
                                        "kode_gabungan": tgt_detail["kode"],
                                        "judul": tgt_detail["judul"],
                                        "dari_kode": [src_c, j81_c],
                                        "sumber_aturan": (
                                            f"Aturan Excludes pada J81 (Vol.1 hal. {(j81_detail or {}).get('halaman_pdf') or '-'}): "
                                            f"edem paru akibat gagal jantung sudah tercakup pada {tgt_detail['kode']}."
                                        ),
                                        "halaman_pdf": tgt_detail.get("halaman_pdf"),
                                    }
                                )
            elif i11_0_codes:
                i11_0_detail = self.repo.lookup_code("I11.0")
                if i11_0_detail:
                    for j81_c in j81_codes:
                        key = (tuple(sorted(["I11.0", j81_c])), i11_0_detail["kode"])
                        if key not in seen_keys:
                            seen_keys.add(key)
                            combos.append(
                                {
                                    "kode_gabungan": i11_0_detail["kode"],
                                    "judul": i11_0_detail["judul"],
                                    "dari_kode": ["I11.0", j81_c],
                                    "sumber_aturan": (
                                        f"Aturan Excludes pada J81 (Vol.1 hal. {(j81_detail or {}).get('halaman_pdf') or '-'}): "
                                        f"edem paru akibat gagal jantung hipertensif sudah tercakup pada I11.0."
                                    ),
                                    "halaman_pdf": i11_0_detail.get("halaman_pdf"),
                                }
                            )
            elif i50_hf_codes and not has_rf and not has_i13 and not any(c.startswith("I11") for c in codes_present):
                i50_1_detail = self.repo.lookup_code("I50.1")
                if i50_1_detail:
                    for hf_c in i50_hf_codes:
                        for j81_c in j81_codes:
                            key = (tuple(sorted([hf_c, j81_c])), i50_1_detail["kode"])
                            if key in seen_keys:
                                continue
                            seen_keys.add(key)
                            combos.append(
                                {
                                    "kode_gabungan": i50_1_detail["kode"],
                                    "judul": i50_1_detail["judul"],
                                    "dari_kode": [hf_c, j81_c],
                                    "sumber_aturan": (
                                        f"Aturan Excludes pada J81 (Vol.1 hal. {(j81_detail or {}).get('halaman_pdf') or '-'}): "
                                        f"'pulmonary oedema with mention of heart disease NOS or heart failure (I50.1)'. "
                                        f"Gabungkan {hf_c} + {j81_c} menjadi {i50_1_detail['kode']}."
                                    ),
                                    "halaman_pdf": i50_1_detail.get("halaman_pdf"),
                                }
                            )

        # 4. BA Kesepakatan 2023 & PMK 26/2021 combination rules (KK-005)
        if enable_ba_rules:
            ba_specs = [
                (("K35.2",), ("K63.1",), "K35.2", "Apendisitis perforasi (K35.2) sudah mencakup perforasi usus (K63.1) [BA 2023]."),
                (("N13.0", "N13.1", "N13.2", "N13.3", "N13.8", "N13.9"), ("N20", "N21", "N22", "N23"), "N13.2", "Hidronefrosis dengan batu saluran kemih digabung ke N13.2 [BA 2023 No. 6, 29]."),
                (("N13.6",), ("N20", "N21", "N22", "N23"), "N13.6", "Pyonephrosis dengan batu saluran kemih digabung ke N13.6 [BA 2023 No. 32]."),
                (("N13.3", "N13.8", "N13.9"), ("N13.5",), "N13.1", "Hidronefrosis dengan penyempitan ureter digabung ke N13.1 [BA 2023 No. 7]."),
                (("N20", "N21", "N22", "N23"), ("N39.0",), "__LEFT__", "ISK (N39.0) sudah tercakup dalam batu saluran kemih (N20-N23) [BA 2023 No. 3, 33]."),
                (("G72.3",), ("G72.9",), "G72.3", "Kelemahan otot (G72.9) sudah termasuk dalam G72.3 Periodic paralysis [BA 2023 No. 8]."),
                (("K80",), ("K83.0",), "K80.3", "Cholelithiasis (K80.-) dengan cholangitis (K83.0) digabung ke K80.3 [BA 2023 No. 31]."),
                (("K80",), ("K83.1",), "__LEFT__", "Cholelithiasis (K80.-) mengecualikan K83.1 [BA 2023 No. 30]."),
            ]
            for left_p, right_p, target_tpl, desc_rule in ba_specs:
                l_hits = sorted(c for c in codes_present if c.startswith(left_p))
                r_hits = sorted(c for c in codes_present if c.startswith(right_p))
                if not (l_hits and r_hits):
                    continue
                resolved = l_hits[0] if target_tpl == "__LEFT__" else target_tpl
                det = self.repo.lookup_code(resolved) or self.repo.lookup_code(resolved.split(".")[0])
                if not det:
                    continue
                for lc in l_hits:
                    for rc in r_hits:
                        if lc == rc:
                            continue
                        key = (tuple(sorted([lc, rc])), det["kode"])
                        if key in seen_keys:
                            continue
                        seen_keys.add(key)
                        combos.append(
                            {
                                "kode_gabungan": det["kode"],
                                "judul": det["judul"],
                                "dari_kode": [lc, rc],
                                "sumber_aturan": f"{desc_rule} Gabungkan {lc} + {rc} menjadi {det['kode']}.",
                                "halaman_pdf": det.get("halaman_pdf"),
                            }
                        )

        return combos

    def suggest_batch(
        self,
        items: List[dict],
        enable_ba_rules: bool = True,
    ) -> dict:
        """F11: Auto-code and validate a whole case (list of diagnosis texts and/or manual codes)."""
        results = []
        resolved_codes: List[str] = []

        for idx, item in enumerate(items):
            manual_code = (item.get("code") or "").strip()
            diag_text = (item.get("diagnosis_text") or "").strip()

            if manual_code:
                val = self.validate_code(manual_code)
                entry = {
                    "index": idx,
                    "mode": "kode_manual",
                    "teks_diagnosa": diag_text,
                    "kode_otomatis": val.get("kode") if val["status"] != "KODE_TIDAK_DITEMUKAN" else manual_code.upper(),
                    "judul_kode": val.get("judul"),
                    "paired_asterisk": val.get("paired_code", ""),
                    "catatan_koder": val.get("catatan", ""),
                    "status": val["status"],
                    "alasan": val["alasan"],
                    "subkode_tersedia": val.get("subkode_tersedia", []),
                    "alternatif": [],
                    "halaman_pdf": {"vol1": val.get("halaman_pdf"), "vol3": None},
                }
                if val["status"] != "KODE_TIDAK_DITEMUKAN":
                    resolved_codes.append(val["kode"])
                for ex_c in item.get("extra_codes") or []:
                    ex_val = self.validate_code(str(ex_c))
                    if ex_val["status"] != "KODE_TIDAK_DITEMUKAN":
                        resolved_codes.append(ex_val["kode"])
                results.append(entry)
            else:
                sug = self.suggest_code(diag_text, context_codes=None)
                sug["index"] = idx
                sug["mode"] = "auto_coding"
                if sug.get("kode_otomatis"):
                    resolved_codes.append(sug["kode_otomatis"])
                results.append(sug)

        case_excludes = self.check_excludes(resolved_codes)
        case_dagger = self.check_dagger_asterisk(resolved_codes)
        case_combos = self.check_combination_rules(results, enable_ba_rules=enable_ba_rules)

        # Reconcile case-level Excludes, combination rules, and Dagger-Asterisk status after all rows resolve.
        for entry in results:
            code = entry.get("kode_otomatis")
            if not code:
                continue
            row_ex = [ex for ex in case_excludes if code in (ex["kode_sumber"], ex["kode_konflik"])]
            row_combo = [cb for cb in case_combos if code in cb["dari_kode"]]
            row_da = [da for da in case_dagger if da["kode"] == code]
            if row_ex and entry["status"] in ("VALID", "DAGGER_ASTERISK_TIDAK_LENGKAP"):
                entry["status"] = "MELANGGAR_EXCLUDES"
                other = row_ex[0]["kode_konflik"] if row_ex[0]["kode_sumber"] == code else row_ex[0]["kode_sumber"]
                entry["alasan"] = f"Berbenturan Excludes dengan {other}: {row_ex[0]['teks_asli']}."
            elif row_combo and entry["status"] == "VALID":
                entry["status"] = "MELANGGAR_EXCLUDES"
                entry["alasan"] = row_combo[0]["sumber_aturan"]
            elif row_da and entry["status"] == "VALID":
                entry["status"] = "DAGGER_ASTERISK_TIDAK_LENGKAP"
                entry["alasan"] = row_da[0]["alasan"]
            elif not row_da and entry["status"] == "DAGGER_ASTERISK_TIDAK_LENGKAP":
                entry["status"] = "VALID"
                entry["alasan"] = f"Pasangan dagger/asterisk untuk {code} lengkap dalam kasus ini."

        # Enforce rule 5: asterisk (*) code cannot be the primary diagnosis (row 0) alone or first.
        if results and results[0].get("kode_otomatis"):
            first_detail = self.repo.lookup_code(results[0]["kode_otomatis"])
            if first_detail and first_detail.get("asterisk"):
                results[0]["status"] = "DAGGER_ASTERISK_TIDAK_LENGKAP"
                results[0]["alasan"] = (
                    f"Kode asterisk ({first_detail['kode']}*) adalah manifestasi dan tidak boleh menjadi diagnosis utama (baris #1); "
                    "letakkan kode dagger (†) sebagai diagnosis utama."
                )

        statuses = [r["status"] for r in results]
        if any(s == "MELANGGAR_EXCLUDES" for s in statuses):
            case_status = "MELANGGAR_EXCLUDES"
        elif any(s == "DAGGER_ASTERISK_TIDAK_LENGKAP" for s in statuses):
            case_status = "DAGGER_ASTERISK_TIDAK_LENGKAP"
        elif any(s in ("KODE_TIDAK_DITEMUKAN", "KURANG_SPESIFIK", "TIDAK_ADA_KANDIDAT") for s in statuses):
            case_status = "PERLU_REVIEW"
        elif any(s == "PERLU_REVIEW" for s in statuses):
            case_status = "PERLU_REVIEW"
        elif results:
            case_status = "VALID"
        else:
            case_status = "TIDAK_ADA_KANDIDAT"

        return {
            "status_kasus": case_status,
            "kode_terkumpul": resolved_codes,
            "konflik_excludes": case_excludes,
            "isu_dagger_asterisk": case_dagger,
            "saran_kode_gabungan": case_combos,
            "hasil": results,
        }

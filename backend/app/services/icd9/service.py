"""Core ICD-9-CM 4-step coding engine: Lead Term -> Index Strip -> Tabular List -> INA-CBG validation."""

import hashlib
import re
from typing import Any, Dict, List, Optional, Tuple

from .repository import ICD9Repository

ICD9_ABBREVIATION_MAP = [
    (r"\b(?:usg|ultrasonografi)\b", "ultrasonography"),
    (r"\bekg\b", "electrocardiogram"),
    (r"\becg\b", "electrocardiogram"),
    (r"\becho(?:kardiografi)?\b", "echocardiography"),
    (r"\bspirometr[iy]\b", "spirometry"),
    (r"\baudiometr[iy]\b", "audiometry"),
    (r"\bt[iy]mpanometr[iy]\b", "tympanogram"),
    (r"\b(?:foto|rontgen|x-?ray)\s*(?:toraks|thorax|dada)\b", "x-ray chest"),
    (r"\bct[\s-]*scan\b", "computerized axial tomography"),
    (r"\bmri\b", "magnetic resonance imaging"),
    (r"\bswd\b", "diathermy"),
    (r"\bmwd\b", "diathermy"),
    (r"\birr\b", "heat therapy"),
    (r"\bsuperlizer\b", "heat therapy"),
    (r"\btens\b", "stimulation electrical"),
    (r"\belectrical\s+stimulation\b", "physical therapy stimulation"),
    (r"\bultrasound\s+diathermy\b", "ultrasound therapy"),
    (r"\btraksi\b", "traction"),
    (r"\bterapi\s+wicara\b", "speech therapy"),
    (r"\bterapi\s+perilaku\b", "behavior therapy"),
    (r"\bkonsul(?:tasi)?\s+dokter\b", "consultation"),
    (r"\btonsil+ektomi\b", "tonsillectomy"),
    (r"\b(?:ekstraksi\s*/\s*irigasi|irigasi\s*/\s*ekstraksi|ekstraksi|irigasi)\s+(?:serumen|cerumen)\b", "irrigation ear"),
    (r"\bekstraksi\s+serumen\b", "irrigation ear"),
    (r"\birigasi\s+telinga\b", "irrigation ear"),
    (r"\bnebulizer\b", "nebulizer therapy"),
    (r"\bfisioterapi\b", "physical therapy"),
    (r"\beksisi\b", "excision"),
    (r"\binsisi\b", "incision"),
    (r"\bbiopsi\b", "biopsy"),
    (r"\brepair\b", "repair"),
    (r"\brekonstruksi\b", "reconstruction"),
    (r"\bpemasangan\b", "insertion"),
    (r"\bpengangkatan\b", "removal"),
    (r"\bpelepasan\b", "removal"),
    (r"\bperbaikan\b", "repair"),
    (r"\bjahit(?:an)?\b", "suture"),
    (r"\bhemodialis(?:a|is)\b", "hemodialysis"),
    (r"\btransfusi\b", "transfusion"),
    (r"\bkemoterapi\b", "chemotherapy"),
    (r"\bkuret(?:ase)?\b", "curettage"),
    (r"\b(?:sectio\s+caesar(?:ea)?|seksio\s+sesarea)\b", "cesarean section"),
    (r"\bkateterisasi\b", "catheterization"),
    (r"\bevacuation\b", "evacuation"),
    (r"\bevakuasi\b", "evacuation"),
    (r"\blaparoskopi(?:k)?\b", "laparoscopic"),
    (r"\bendoskopi(?:k)?\b", "endoscopic"),
    (r"\bperkutan\b", "percutaneous"),
    (r"\bterbuka\b", "open"),
    (r"\brawat\s+jalan\b", ""),
    (r"\(\s*rehab\s+medik\s*\)", ""),
    (r"\(\s*tht\s*\)", ""),
]

# Organs/anatomy must NOT be chosen as primary lead term when a procedure action exists.
ANATOMICAL_ORGAN_MODIFIERS = {
    "abdomen", "abdominal", "adenoid", "ankle", "arm", "artery", "biliary", "bladder",
    "blood", "bone", "brain", "breast", "bronchus", "cerumen", "cervical", "cervix",
    "chest", "colon", "cornea", "corneal", "coronary", "duodenum", "ear", "elbow",
    "esophagus", "eye", "eyelid", "face", "femur", "finger", "foot", "forearm",
    "gallbladder", "gastric", "genital", "hand", "head", "heart", "hip", "intestine",
    "joint", "kidney", "knee", "larynx", "leg", "lip", "liver", "lumbar", "lung",
    "lymph", "mouth", "muscle", "nasal", "neck", "nerve", "nose", "ovary", "pancreas",
    "pelvic", "peritoneal", "pharynx", "pleura", "prostate", "rectum", "renal",
    "salivary", "shoulder", "sinus", "skin", "spine", "spleen", "stomach", "tendon",
    "thorax", "throat", "thyroid", "tibia", "tongue", "tonsil", "trachea", "ureter",
    "urethra", "uterus", "vagina", "vein", "vertebra", "vessel", "wrist",
}

PROCEDURE_MODIFIERS = {
    "open", "closed", "laparoscopic", "endoscopic", "percutaneous", "transurethral",
    "bilateral", "unilateral", "diagnostic", "therapeutic", "other", "with", "without",
    "by", "via", "of", "in", "to", "for", "and", "or", "the", "a", "an",
}


def _normalize_icd9_code(kode: str) -> str:
    return re.sub(r"\s+", "", (kode or "").strip().upper())


def _parse_code_range(expr: str) -> Optional[Tuple[int, int]]:
    cleaned = expr.strip().upper().replace(" ", "")
    if "-" in cleaned:
        a, b = cleaned.split("-", 1)
    else:
        a = b = cleaned
    if not re.match(r"^\d{2}(?:\.\d{1,2})?$", a) or not re.match(r"^\d{2}(?:\.\d{1,2})?$", b):
        return None
    def _to_num(c: str) -> int:
        if "." in c:
            p, s = c.split(".", 1)
            return int(p) * 100 + int(s.ljust(2, "0")[:2])
        return int(c) * 100
    lo = _to_num(a)
    hi = _to_num(b if "." in b else f"{b}.99")
    return (min(lo, hi), max(lo, hi))


MICROSCOPIC_EXAM_4TH_LABELS: Dict[str, str] = {
    "1": "Bacterial smear",
    "2": "Culture",
    "3": "Culture and sensitivity",
    "4": "Parasitology",
    "5": "Toxicology",
    "6": "Cell block and Papanicolaou smear",
    "8": "Other microscopic examination",
    "9": "Unspecified microscopic examination",
}

_MICROSCOPIC_EXAM_SUBCODE_RE = re.compile(r"^(9[01]\.[0-9])([1-689])$")


class ICD9Service:
    """Service layer implementing the 4-step ICD-9-CM coding & validation workflow."""

    def __init__(self, repo: ICD9Repository):
        self.repo = repo

    def get_meta(self) -> Dict[str, str]:
        return self.repo.get_meta()

    def _resolve_microscopic_exam_detail(self, norm: str) -> Optional[dict]:
        """Support official ICD-9-CM shared 4th-digit table (1-6, 8, 9) for 90.0-91.9 microscopic exams."""
        m = _MICROSCOPIC_EXAM_SUBCODE_RE.match(norm or "")
        if not m:
            return None
        parent_code, sub_digit = m.group(1), m.group(2)
        parent_detail = self.repo.lookup_code(parent_code)
        if not parent_detail:
            return None
        sub_label = MICROSCOPIC_EXAM_4TH_LABELS.get(sub_digit, "")
        detail = dict(parent_detail)
        detail["kode"] = norm
        detail["parent"] = parent_code
        detail["judul"] = (
            f"{parent_detail['judul']} — {sub_label}" if sub_label else parent_detail["judul"]
        )
        detail["children"] = []
        return detail

    def lookup_code(self, kode: str) -> Optional[dict]:
        norm = _normalize_icd9_code(kode)
        if not norm:
            return None
        return self.repo.lookup_code(norm) or self._resolve_microscopic_exam_detail(norm)

    def search_dictionary(self, query: str) -> dict:
        q = (query or "").strip()
        if not q:
            return {"tabular": [], "index": []}
        tabular = self.repo.search_tabular(q, limit=25)
        tokens = [tok for tok in re.split(r"[\s,;]+", q) if tok]
        index = self.repo.search_index_fts(tokens, limit=25)
        return {"tabular": tabular, "index": index}

    def validate_code(self, kode: str) -> dict:
        norm = _normalize_icd9_code(kode)
        detail = self.repo.lookup_code(norm) or self._resolve_microscopic_exam_detail(norm)
        if not detail:
            return {
                "kode": norm,
                "status": "KODE_TIDAK_DITEMUKAN",
                "valid": False,
                "alasan": f"Kode ICD-9-CM {norm} tidak ditemukan di kamus aktif.",
                "subkode_tersedia": [],
                "halaman_pdf": None,
            }
        children = detail.get("children") or []
        if len(norm) <= 4 and children:
            return {
                "kode": detail["kode"],
                "judul": detail["judul"],
                "status": "KURANG_SPESIFIK",
                "valid": False,
                "alasan": f"Kode {detail['kode']} memiliki {len(children)} subkode 4-digit yang lebih spesifik.",
                "subkode_tersedia": [
                    {"kode": c["kode"], "judul": c["judul"], "halaman_pdf": c["halaman_pdf"]}
                    for c in children
                ],
                "halaman_pdf": detail["halaman_pdf"],
            }
        return {
            "kode": detail["kode"],
            "judul": detail["judul"],
            "status": "VALID",
            "valid": True,
            "alasan": "Kode valid sesuai Tabular List ICD-9-CM.",
            "subkode_tersedia": [],
            "halaman_pdf": detail["halaman_pdf"],
            "includes_text": detail.get("includes_text", ""),
            "excludes_text": detail.get("excludes_text", ""),
            "catatan": detail.get("catatan", ""),
        }

    def extract_lead_term(self, teks: str) -> dict:
        """Step 1: Identify procedure Lead Term (action/procedure noun, not organ) + modifiers."""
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
        text_hash = hashlib.sha256(f"icd9v5:{raw.lower()}".encode("utf-8")).hexdigest()
        cached = self.repo.get_cache(text_hash)
        if cached:
            return cached

        normalized = raw.lower()
        for pat, rep in ICD9_ABBREVIATION_MAP:
            normalized = re.sub(pat, rep, normalized)
        normalized = " ".join(re.sub(r"[,;/()\[\]]+", " ", normalized).split())

        tokens = [t for t in normalized.split() if len(t) >= 2]
        # Prefer non-organ, non-modifier action words that exist as Index main terms
        action_hits = [
            t for t in tokens
            if t not in ANATOMICAL_ORGAN_MODIFIERS
            and t not in PROCEDURE_MODIFIERS
            and self.repo.has_main_term(t)
        ]
        fallback_hits = action_hits or [
            t for t in tokens if t not in PROCEDURE_MODIFIERS and self.repo.has_main_term(t)
        ]
        lead_term = fallback_hits[0].capitalize() if fallback_hits else (tokens[0].capitalize() if tokens else "")
        conf = 0.88 if fallback_hits else 0.55
        modifiers = [t for t in tokens if t != lead_term.lower() and t not in {"of", "in", "to", "for", "and", "or", "the"}]
        res = {
            "lead_term": lead_term,
            "modifiers": modifiers,
            "normalized_text": normalized,
            "confidence": conf,
            "provider": "local_normalizer",
            "cached": False,
        }
        self.repo.set_cache(text_hash, raw, res)
        return res

    def _resolve_main_term_subtree(
        self,
        lead_term: str,
        modifiers: List[str],
        depth: int = 0,
        visited: Optional[set] = None,
    ) -> List[dict]:
        """Step 2: Traverse Index to Procedures strip hierarchy (-, --, ---) and follow 'see' / 'see also'."""
        if not lead_term or depth > 2:
            return []
        seen_terms = set(visited or set())
        lt_low = lead_term.strip().lower()
        if lt_low in seen_terms:
            return []
        seen_terms.add(lt_low)

        main_row = self.repo.find_main_term(lead_term)
        if not main_row:
            return []

        if main_row.get("see") and not main_row.get("kode_ref"):
            target = str(main_row["see"]).split(",")[0].strip()
            return self._resolve_main_term_subtree(target, modifiers, depth=depth + 1, visited=seen_terms)

        subtree = self.repo.get_index_subtree(main_row["id"], limit=1000)
        by_id = {row["id"]: row for row in subtree}
        mod_set = set(m.lower() for m in modifiers)
        scored: List[dict] = []

        for node in subtree:
            kode = _normalize_icd9_code(node.get("kode_ref") or "")
            teks_node = str(node.get("teks") or "")
            omit_code = "omit code" in teks_node.lower()
            node_see = str(node.get("see") or "").strip()
            node_see_also = str(node.get("see_also") or "").strip()

            # Follow sub-term 'see <Other Term>' when no code is attached directly
            if not kode and not omit_code and node_see and depth < 2:
                sub_target = node_see.split(",")[0].strip()
                if sub_target and sub_target.lower() not in seen_terms:
                    sub_hits = self._resolve_main_term_subtree(
                        sub_target, modifiers, depth=depth + 1, visited=seen_terms
                    )
                    scored.extend(sub_hits)
                continue

            if not kode and not omit_code and not node_see_also:
                continue
            # Reconstruct strip path (level 0 -> level 1 -> level 2 ...)
            path_parts: List[str] = []
            cur = node
            guard = 0
            while cur and guard < 6:
                path_parts.append(str(cur.get("teks") or ""))
                pid = cur.get("parent_id")
                cur = by_id.get(pid) if pid else None
                guard += 1
            path_str = " > ".join(reversed(path_parts))
            path_tokens = set(re.findall(r"[a-z0-9]+", path_str.lower()))
            overlap = len(mod_set & path_tokens)
            # Sub-strips that match modifiers score higher than the bare level-0 default
            skor = round(min(0.99, 0.55 + 0.16 * overlap), 2)
            scored.append({
                "kode": kode,
                "jalur_index": path_str,
                "skor": skor,
                "omit_code": omit_code,
                "see_also": node_see_also,
            })

            # Also follow 'see also' when modifier overlap suggests exploring cross-reference
            if node_see_also and depth < 1 and overlap > 0:
                also_target = node_see_also.split(",")[0].strip()
                if also_target and also_target.lower() not in seen_terms:
                    for sub_hit in self._resolve_main_term_subtree(
                        also_target, modifiers, depth=depth + 1, visited=seen_terms
                    ):
                        sub_hit["skor"] = round(max(0.45, sub_hit["skor"] - 0.05), 2)
                        scored.append(sub_hit)

        return scored

    def suggest_code(self, teks: str) -> dict:
        """Execute Steps 1-3: Lead Term -> Index Strip Traversal -> Tabular List Verification."""
        ekstrak = self.extract_lead_term(teks)
        norm_text = ekstrak.get("normalized_text") or ""
        lead = ekstrak.get("lead_term") or ""
        modifiers = ekstrak.get("modifiers") or []

        candidates: List[dict] = []
        seen_codes = set()
        omit_flags: List[str] = []
        see_also_notes: List[str] = []
        q_tokens_all = set(re.findall(r"[a-z0-9]+", norm_text.lower()))

        def _tabular_adjust_score(base_skor: float, detail: dict) -> float:
            skor = base_skor
            inc_txt = (detail.get("includes_text") or "").lower()
            exc_txt = (detail.get("excludes_text") or "").lower()
            if inc_txt and q_tokens_all:
                inc_tokens = set(re.findall(r"[a-z0-9]+", inc_txt))
                if len(q_tokens_all & inc_tokens) >= 2:
                    skor += 0.08
            if exc_txt and len(modifiers) >= 1:
                exc_lines = [ln.strip() for ln in re.split(r"[;|]+", exc_txt) if ln.strip()]
                mod_set_low = {m.lower() for m in modifiers if len(m) >= 4}
                for ln in exc_lines:
                    ln_tokens = set(re.findall(r"[a-z0-9]+", ln))
                    if mod_set_low and len(mod_set_low & ln_tokens) >= 2:
                        skor -= 0.12
                        break
            return round(max(0.1, min(0.99, skor)), 2)

        # Step 2a: Walk strip hierarchy under Lead Term
        for item in self._resolve_main_term_subtree(lead, modifiers):
            if item.get("see_also"):
                note_sa = f"{item['jalur_index']} -> see also {item['see_also']}"
                if note_sa not in see_also_notes:
                    see_also_notes.append(note_sa)
            if item.get("omit_code"):
                omit_flags.append(item["jalur_index"])
                continue
            kode = item["kode"]
            if not kode or kode in seen_codes:
                continue
            detail = self.repo.lookup_code(kode)
            if not detail:
                continue
            if detail.get("children"):
                detail = self.repo.lookup_code(detail["children"][0]["kode"]) or detail
                kode = detail["kode"]
            if kode in seen_codes:
                continue
            seen_codes.add(kode)
            candidates.append({
                "kode": kode,
                "judul": detail["judul"],
                "skor": _tabular_adjust_score(item["skor"], detail),
                "jalur_index": item["jalur_index"],
                "includes_text": detail.get("includes_text", ""),
                "excludes_text": detail.get("excludes_text", ""),
                "catatan_code_also": detail.get("catatan", ""),
                "halaman_pdf": detail.get("halaman_pdf"),
            })

        # Step 2b: FTS index fallback across lead + modifiers
        terms = [t for t in [lead, *modifiers] if t]
        if terms and len(candidates) < 5:
            q_tokens = set(re.findall(r"[a-z0-9]+", norm_text.lower()))
            for hit in self.repo.search_index_fts(terms, limit=25):
                kode = _normalize_icd9_code(hit.get("kode_ref") or "")
                if not kode or kode in seen_codes:
                    continue
                detail = self.repo.lookup_code(kode)
                if not detail:
                    continue
                if detail.get("children"):
                    detail = self.repo.lookup_code(detail["children"][0]["kode"]) or detail
                    kode = detail["kode"]
                if kode in seen_codes:
                    continue
                seen_codes.add(kode)
                hay = f"{hit.get('main_term_text') or ''} {hit.get('teks') or ''} {detail['judul']}".lower()
                hay_tokens = set(re.findall(r"[a-z0-9]+", hay))
                overlap = len(q_tokens & hay_tokens)
                main_low = (hit.get("main_term_text") or "").lower()
                lead_bonus = 0.25 if (lead and main_low.startswith(lead.lower())) else 0.0
                skor = round(min(0.99, 0.35 + lead_bonus + 0.15 * overlap), 2)
                candidates.append({
                    "kode": kode,
                    "judul": detail["judul"],
                    "skor": skor,
                    "jalur_index": hit.get("teks") or "",
                    "includes_text": detail.get("includes_text", ""),
                    "excludes_text": detail.get("excludes_text", ""),
                    "catatan_code_also": detail.get("catatan", ""),
                    "halaman_pdf": detail.get("halaman_pdf"),
                })

        if norm_text:
            q_tokens = set(re.findall(r"[a-z0-9]+", norm_text.lower()))
            for t_hit in self.repo.search_tabular(norm_text, limit=10):
                kode = t_hit["kode"]
                if kode in seen_codes:
                    continue
                detail = self.repo.lookup_code(kode) or t_hit
                if detail.get("children"):
                    continue
                hay_tokens = set(re.findall(r"[a-z0-9]+", f"{detail['judul']} {detail.get('includes_text', '')}".lower()))
                overlap = len(q_tokens & hay_tokens)
                if overlap == 0 and candidates:
                    continue
                seen_codes.add(kode)
                skor = round(min(0.99, 0.35 + 0.18 * overlap), 2)
                candidates.append({
                    "kode": kode,
                    "judul": detail["judul"],
                    "skor": skor,
                    "jalur_index": "Tabular List",
                    "includes_text": detail.get("includes_text", ""),
                    "excludes_text": detail.get("excludes_text", ""),
                    "catatan_code_also": detail.get("catatan", ""),
                    "halaman_pdf": detail.get("halaman_pdf"),
                })

        candidates.sort(key=lambda c: (-c["skor"], c["kode"]))
        top = candidates[0] if candidates else None
        return {
            "teks_tindakan": teks,
            "kode_otomatis": top["kode"] if top else None,
            "judul_kode": top["judul"] if top else None,
            "status": "VALID" if top else "TIDAK_ADA_KANDIDAT",
            "omit_code_notes": omit_flags,
            "see_also_notes": see_also_notes,
            "ekstraksi": ekstrak,
            "alternatif": candidates[:10],
            "halaman_pdf": top.get("halaman_pdf") if top else None,
        }

    def validate_case(
        self,
        codes: List[str],
        is_pregnancy: bool = False,
    ) -> dict:
        """Step 3 & 4: Check Tabular specificity, Excludes, Code Also, and INA-CBG clinical context across a SEP."""
        clean_codes: List[str] = []
        for raw in codes:
            parts = re.findall(r"[0-9]{2}(?:\.[0-9]{1,2})?", str(raw or ""))
            if not parts:
                nc = _normalize_icd9_code(str(raw or ""))
                if nc and nc not in clean_codes:
                    clean_codes.append(nc)
                continue
            for p in parts:
                nc = _normalize_icd9_code(p)
                if nc and nc not in clean_codes:
                    clean_codes.append(nc)

        hasil: List[dict] = []
        konflik_excludes: List[dict] = []
        catatan_code_also: List[dict] = []
        seen_pairs = set()

        for src in clean_codes:
            hasil.append(self.validate_code(src))
            detail = self.lookup_code(src)
            if detail and detail.get("catatan") and "code also" in detail["catatan"].lower():
                catatan_code_also.append({"kode": src, "catatan": detail["catatan"]})
            for rule in self.repo.get_excludes_for(src):
                rng = _parse_code_range(rule["kode_atau_rentang_dikecualikan"])
                if not rng:
                    continue
                lo, hi = rng
                for other in clean_codes:
                    if other == src:
                        continue
                    other_rng = _parse_code_range(other)
                    if not other_rng:
                        continue
                    o_val = other_rng[0]
                    if lo <= o_val <= hi:
                        pk = tuple(sorted((src, other)))
                        if pk not in seen_pairs:
                            seen_pairs.add(pk)
                            konflik_excludes.append({
                                "kode_sumber": src,
                                "kode_konflik": other,
                                "teks_excludes": rule["teks_asli"],
                            })

        peringatan_ina_cbg: List[str] = []
        if is_pregnancy and "88.79" in clean_codes:
            peringatan_ina_cbg.append("Pasien hamil/obstetri: USG 88.79 harus disesuaikan ke 88.78 (gravid uterus).")

        has_invalid = any(not h.get("valid") for h in hasil)
        status_kasus = (
            "VALID"
            if not konflik_excludes and not peringatan_ina_cbg and not has_invalid
            else "PERLU_REVIEW"
        )
        return {
            "status_kasus": status_kasus,
            "kode_terkumpul": clean_codes,
            "konflik_excludes": konflik_excludes,
            "catatan_code_also": catatan_code_also,
            "peringatan_ina_cbg": peringatan_ina_cbg,
            "hasil": hasil,
        }

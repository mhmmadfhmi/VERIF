from datetime import datetime
import re
from typing import Any, Dict, List, Optional, Tuple

from app.services.icd_dictionary import suggest_from_icd_refs


# Kamus pemetaan istilah klinis Indonesia / singkatan RS ke ICD-10
ICD10_RULES: List[Tuple[List[str], str, str]] = [
    (["sopt", "sindrom obstruksi pasca tb", "sequele of tb", "sequelle of tb", "sequelae of tb", "sequela tb", "sequelle tb", "pasca tb", "post tb", "bekas tb"], "B90.9", "Sequelae of respiratory and unspecified tuberculosis"),
    (["susp tb", "suspek tb", "suspect tb", "observasi tb", "obs tb", "susp. tb"], "Z03.0", "Observation for suspected tuberculosis"),
    (["susp", "suspek", "suspect", "observasi", "obs"], "Z03.8", "Observation for other suspected diseases and conditions"),
    # Poli Gigi & Mulut (termasuk terjemahan setelah pemisahan elemen gigi FDI 2 digit)
    (["kme", "karies email", "karies enamel", "caries limited to enamel"], "K02.0", "Caries limited to enamel"),
    (["kmd", "karies dentin", "caries of dentine"], "K02.1", "Caries of dentine"),
    (["kmp", "karies pulpa", "pulpitis", "iritasi pulpa", "ip"], "K04.0", "Pulpitis"),
    (["nekrosis pulpa", "necrosis of pulp", "gangren pulpa", "np", "gp"], "K04.1", "Necrosis of pulp"),
    (["gangren radiks", "gangren radix", "sisa akar gigi", "sisa akar", "retained dental root", "gr"], "K08.3", "Retained dental root"),
    (["karies gigi", "dental caries", "caries of tooth", "kg"], "K02.9", "Dental caries, unspecified"),
    (["gigi impaksi", "impaksi gigi", "impaksi", "impacted tooth", "impacted teeth"], "K01.1", "Impacted teeth"),
    (["bph", "benign prostatic", "hiperplasia prostat"], "N40", "Benign prostatic hyperplasia"),
    (["gbe", "gangguan bicara ekspresif", "gangguan bahasa ekspresif", "gangguan berbahasa ekspresif", "gangguan berbahasa expresif", "gangguan bahasa expresif", "gangguan bicara expresif", "expressive language disorder"], "F80.1", "Expressive language disorder"),
    (["gbre", "gangguan bahasa reseptif", "gangguan berbahasa reseptif", "gangguan bicara dan bahasa reseptif"], "F80.2", "Receptive language disorder"),
    (["gangguan emosi", "emotional disorder", "childhood emotional disorder"], "F93.9", "Childhood emotional disorder, unspecified"),
    (["gdd", "global developmental delay", "global developmental delayed"], "F88", "Other disorders of psychological development"),
    (["ggn fine motor", "gangguan fine motor", "ganggaun fine motor", "fine motor delay", "fine motor impairment", "fine motor disorder", "gangguan motorik halus"], "F82", "Specific developmental disorder of motor function"),
    (["sensory processing disorder", "sensory integration disorder", "gangguan integrasi sensori", "spd"], "F88", "Other disorders of psychological development"),
    (["fraktur kompresi lumbal", "fr. kompresi lumbal", "fr kompresi lumbal", "fractur kompresi lumbal", "fracture compression lumbar"], "S32.00", "Fracture of lumbar vertebra, compression type"),
    (["fraktur kompresi thorakal", "fr. kompresi thorakal", "fr kompresi thorakal", "fraktur kompresi torakal"], "S22.00", "Fracture of thoracic vertebra, compression type"),
    (["ggn fungsi tangan", "gn fungsi tangan", "gangguan fungsi tangan"], "R29.8", "Other and unspecified symptoms and signs involving the nervous and musculoskeletal systems"),
    (["gg oromotor", "ggn oromotor", "gangguan oromotor", "feeding problem", "gangguan feeding"], "R63.3", "Feeding difficulties and mismanagement"),
    (["meibomian gland dysfunction", "disfungsi kelenjar meibom", "mgd"], "H02.8", "Other specified disorders of eyelid"),
    (["itb syndrome", "iliotibial band syndrome", "sindrom itb"], "M76.3", "Iliotibial band syndrome"),
    (["pes anserinus tendinitis", "pes anserines tenditis", "pes anserinus tendinopathy"], "M76.8", "Other enthesopathies of lower limb, excluding foot"),
    (["joint stiffness", "stiffness of joint", "kekakuan sendi"], "M25.6", "Stiffness of joint, not elsewhere classified"),
    (["trigger finger", "triger finger", "trigger fingger"], "M65.3", "Trigger finger"),
    (["hemiparesis", "hemiparese", "hemiplegia", "hemiplegi"], "G81.9", "Hemiplegia, unspecified"),
    (["myalgia", "mialgia"], "M79.1", "Myalgia"),
    (["cerumen obsturan", "serumen obsturan", "impacted cerumen", "impaksi serumen"], "H61.2", "Impacted cerumen"),
    (["grave disease", "graves disease", "penyakit graves"], "E05.0", "Thyrotoxicosis with diffuse goitre"),
    (["mikrocephal", "mikrosefal", "microcephaly"], "Q02", "Microcephaly"),
    (["purpura senilis", "senile purpura"], "D69.2", "Other nonthrombocytopenic purpura"),
    (["migrain type headache", "migraine type headache", "migrain", "migraine"], "G43.9", "Migraine, unspecified"),
    (["aortic regurgitation", "regurgitasi aorta"], "I35.1", "Aortic (valve) insufficiency"),
    (["down syndrome", "down's syndrome", "sindrom down", "trisomi 21", "trisomy 21"], "Q90.9", "Down's syndrome, unspecified"),
    (["ventricular septal defect", "vsd"], "Q21.0", "Ventricular septal defect"),
    (["pulmonary hypertension", "hipertensi pulmonal", "hipertensi paru"], "I27.0", "Primary pulmonary hypertension"),
    (["adhd", "attention deficit hyperactivity disorder", "attention-deficit hyperactivity disorder"], "F90.0", "Disturbance of activity and attention"),
    (["intellectual disability", "mental retardation", "retardasi mental", "disabilitas intelektual"], "F71.1", "Significant impairment of behaviour requiring attention or"),
    (["delayed speech", "speech delayed", "terlambat bicara", "gangguan bicara dan bahasa"], "F80.9", "Developmental disorder of speech and language, unspecified"),
    (["gangguan autisme atipikal", "autisme atipikal", "atypical autism"], "F84.1", "Atypical autism"),
    (["autism spectrum disorder", "autisme", "autism"], "F84.0", "Childhood autism"),
    (["omsk", "chronic suppurative otitis media", "otitis media supuratif"], "H66.3", "Other chronic suppurative otitis media"),
    (["chl bilateral", "conductive hearing loss, bilateral", "tuli konduktif bilateral"], "H90.0", "Conductive hearing loss, bilateral"),
    (["chl unilateral", "conductive hearing loss, unilateral"], "H90.1", "Conductive hearing loss, unilateral with unrestricted hearing on the contralateral side"),
    (["chl", "conductive hearing loss", "tuli konduktif"], "H90.2", "Conductive hearing loss, unspecified"),
    (["snhl bilateral", "sensorineural hearing loss, bilateral", "tuli sensorineural bilateral"], "H90.3", "Sensorineural hearing loss, bilateral"),
    (["snhl unilateral", "sensorineural hearing loss, unilateral"], "H90.4", "Sensorineural hearing loss, unilateral with unrestricted hearing on the contralateral side"),
    (["snhl", "sensorineural hearing loss", "tuli sensorineural"], "H90.5", "Sensorineural hearing loss, unspecified"),
    (["bppv", "benign paroxysmal positional vertigo", "benign paroxysmal vertigo"], "H81.1", "Benign paroxysmal vertigo"),
    (["hnp mielopati", "hnp with myelopathy"], "M51.0† G99.2*", "Lumbar and other intervertebral disc disorders with myelopathy (G99.2*)"),
    (["hnp radikulopati", "hnp with radiculopathy"], "M51.1† G55.1*", "Lumbar and other intervertebral disc disorders with radiculopathy (G55.1*)"),
    (["hnp", "hernia nucleus pulposus", "herniated disc"], "M51.2", "Other specified intervertebral disc displacement"),
    (["lbp", "low back pain", "nyeri punggung bawah"], "M54.5", "Low back pain"),
    (["stt", "soft tissue tumor", "tumor jaringan lunak"], "D21.9", "Connective and other soft tissue, unspecified"),
    (["dispepsia", "dyspepsia", "maagh", "nyeri ulu hati"], "K30", "Functional dyspepsia"),
    (["hhd", "hypertensive heart disease", "penyakit jantung hipertensi"], "I11.9", "Hypertensive heart disease"),
    (["oa genu", "osteoarthritis genu", "osteoartritis genu", "gonarthrosis", "oa lutut", "oa knee"], "M17.0", "Primary gonarthrosis, bilateral"),
    (["oa", "osteoarthritis", "osteoartritis", "osteoarthrosis"], "M19.9", "Arthrosis, unspecified"),
    (["sciatica", "ischialgia"], "M54.3", "Sciatica"),
    (["emfisema", "emphysema"], "J43.9", "Emphysema, unspecified"),
    (["chf", "adhf", "gagal jantung", "heart failure", "dekompensasi kordis"], "I50.0", "Congestive heart failure"),
    (["cad", "coronary artery", "penyakit jantung koroner", "angina"], "I25.1", "Atherosclerotic heart disease"),
    (["pad", "peripheral arterial disease", "peripheral artery disease", "peripheral vascular disease", "penyakit arteri perifer"], "I73.9", "Peripheral vascular disease, unspecified"),
    (["acos", "asthma copd overlap"], "J44.90", "Asthma COPD overlap syndrome (ACOS)"),
    (["ppok eksaserbasi", "copd eksaserbasi", "ppok akut", "acute exacerbation of copd", "ppok ae"], "J44.1", "Chronic obstructive pulmonary disease with acute exacerbation, unspecified"),
    (["ppok", "copd", "penyakit paru obstruktif"], "J44.9", "Chronic obstructive pulmonary disease, unspecified"),
    (["bronkiektasis eksaserbasi", "bronchiectasis with exacerbation", "be eksaserbasi"], "J47.1", "Bronchiectasis with exacerbation"),
    (["bronkiektasis stabil", "stable bronchiectasis", "be stabil"], "J47.0", "Stable bronchiectasis"),
    (["bronkiektasis", "bronchiectasis", "be"], "J47", "Bronchiectasis"),
    (["pneumonia", "bronkopneumonia"], "J18.9", "Pneumonia, unspecified"),
    (["bronkitis akut", "bronkhitis akut"], "J20.9", "Acute bronchitis, unspecified"),
    (["disentri", "dysentery"], "A09.9", "Other gastroenteritis and colitis of infectious and unspecified origin"),
    (["sepsis", "septicemia"], "A41.9", "Sepsis, unspecified"),
    (["hipertensi", "hypertension", "ht"], "I10", "Essential (primary) hypertension"),
    (["asfiksia", "asphyxia"], "R09.0", "Asphyxia"),
    (["tonsilitis kronis", "tonsillitis kronis", "tonsilitis kronik", "chronic tonsillitis", "tonsilektomi", "tonsillectomy", "te"], "J35.0", "Chronic tonsillitis"),
    (["faringitis", "pharyngitis"], "J02.9", "Acute pharyngitis, unspecified"),
    (
        [
            "dm neuropati",
            "neuropati diabetik",
            "polineuropati diabetik",
            "polineuropati dm",
            "polyneuropaty dm",
            "polyneuropathy dm",
            "dm polineuropati",
            "diabetic polineuropati",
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
    (["demam tifoid", "tifoid", "typhoid", "typhus abdominalis", "febris tifoid", "obs tifoid"], "A01.0", "Typhoid fever"),
    (["febris", "demam"], "R50.9", "Fever, unspecified"),
    (["tia", "transient ischaemic attack"], "G45.9", "Transient cerebral ischaemic attack, unspecified"),
    (["hiperkolesterolemia", "hypercholesterolemia", "hipercoleterolemia", "kolesterol tinggi"], "E78.0", "Pure hypercholesterolaemia"),
    (["dislipidemia"], "E78.5", "Hyperlipidaemia, unspecified"),
    (["hipertiroid", "tirotoksikosis"], "E05.9", "Thyrotoxicosis, unspecified"),
    (["dhf syok", "dhf dengan syok", "dhf shock", "dss", "dengue shock syndrome"], "A91.0", "Dengue hemorrhagic fever, with shock"),
    (["dhf tanpa syok", "dhf without shock", "dbd tanpa syok"], "A91.1", "Dengue hemorrhagic fever, without shock"),
    (["dhf", "dengue", "dbd", "demam berdarah"], "A91", "Dengue haemorrhagic fever"),
    (["apendisitis", "appendicitis", "usus buntu"], "K35.8", "Other and unspecified acute appendicitis"),
    (["ckd st 5", "ckd stage 5", "ckd grade 5", "ckd stadium 5", "esrd", "pgk stage 5", "pgk st 5"], "N18.5", "Chronic kidney disease, stage 5"),
    (["ckd", "gagal ginjal kronis", "chronic kidney"], "N18.9", "Chronic kidney disease"),
    (["aki", "gagal ginjal akut"], "N17.9", "Acute kidney failure"),
    (["ccs", "chronic coronary syndrome", "sindrom koroner kronis"], "I25.1", "Atherosclerotic heart disease"),
    (["hepatitis b", "hep b", "hbsag positif"], "B18.1", "Chronic viral hepatitis B without delta-agent"),
    (["hepatitis c", "hep c"], "B18.2", "Chronic viral hepatitis C"),
    (["afrvr", "af rvr", "atrial fibrillation", "fibrilasi atrium", "af normo", "af slow"], "I48", "Atrial fibrillation and flutter"),
    (["pvc", "vpc", "ves", "premature ventricular", "ventricular extrasystole"], "I49.3", "Ventricular premature depolarization"),
    (["ms mo", "ms mod", "ms moderate", "ms mild", "ms severe", "mitral stenosis", "stenosis mitral"], "I05.0", "Mitral stenosis"),
    (["efusi pleura", "pleural effusion", "effusi pleura"], "J90", "Pleural effusion, not elsewhere classified"),
    (["renal cyst", "kista ginjal", "kista renal"], "N28.1", "Cyst of kidney, acquired"),
    (["congestive hepatopathy", "hepatopati kongestif", "cardiac hepatopathy"], "K76.1", "Chronic passive congestion of liver"),
    (["rbbb", "crbbb", "right bundle branch block"], "I45.1", "Other and unspecified right bundle-branch block"),
    (["lbbb", "clbbb", "left bundle branch block"], "I44.7", "Left bundle-branch block, unspecified"),
    (["dcm", "dilated cardiomyopathy", "kardiomiopati dilatasi"], "I42.0", "Dilated cardiomyopathy"),
    (["post ich", "ich fase kronik", "post perdarahan intraserebral"], "I69.1", "Sequelae of intracerebral haemorrhage"),
    (["post ivh", "post sah", "post perdarahan subaraknoid"], "I69.2", "Sequelae of other nontraumatic intracranial haemorrhage"),
    (["post stroke", "sequele stroke", "sequelae stroke", "sequelle stroke", "sequelae of stroke", "stroke fase kronik", "post snh", "post stroke non hemoragik", "post stroke non-hemoragik"], "I69.3", "Sequelae of cerebral infarction"),
    (["disartria", "dysarthria"], "R47.1", "Dysarthria and anarthria"),
    (["cp spastik diplegik", "spastic diplegic", "cp diplegi"], "G80.1", "Spastic diplegic cerebral palsy"),
    (["omi", "old myocardial infarction", "infark miokard lama"], "I25.2", "Old myocardial infarction"),
    (["hipokalemia"], "E87.6", "Hypokalaemia"),
    (
        [
            "alo/edem paru",
            "alo edem paru",
            "alo/edema paru",
            "alo edema paru",
            "edem paru",
            "edema paru",
            "oedema paru",
            "pulmonary edema",
            "pulmonary oedema",
            "acute lung edema",
            "acute lung oedema",
            "alo",
        ],
        "J81",
        "Pulmonary oedema",
    ),
    (["ispa", "infeksi saluran pernapasan"], "J06.9", "Acute upper respiratory infection"),
    (["gastroenteritis", "diare", "gea"], "A09.9", "Gastroenteritis and colitis of unspecified origin"),
    (["snh", "stroke iskemik", "infark serebri", "cva infark", "cerebral infarction"], "I63.9", "Cerebral infarction, unspecified"),
    (["ich", "intracerebral haemorrhage", "intracerebral hemorrhage", "perdarahan intraserebral", "stroke hemoragik"], "I61.9", "Intracerebral haemorrhage, unspecified"),
    (["asma", "asthma"], "J45.9", "Asthma, unspecified"),
    (["tb milier", "miliary tuberculosis"], "A19.9", "Miliary tuberculosis, unspecified"),
    (["tb paru", "tuberkulosis", "tuberculosa", "tuberculosis", "tbc", "tb"], "A15.0", "Tuberculosis of lung"),
    (["isk", "infeksi saluran kemih"], "N39.0", "Urinary tract infection"),
    (["anemia"], "D64.9", "Anaemia, unspecified"),
    (["gastritis"], "K29.7", "Gastritis, unspecified"),
    (["vertigo"], "R42", "Dizziness and giddiness"),
    (["katarak"], "H26.9", "Cataract, unspecified"),
    (["gangguan mental organik", "organic mental disorder", "gmo"], "F06.9", "Unspecified mental disorder due to brain damage and dysfunction and to physical disease"),
    (["epilepsi", "epilepsy"], "G40.9", "Epilepsy, unspecified"),
    (["gangguan artikulasi", "ganggaun artikulasi", "ggn artikulasi"], "F80.0", "Specific speech articulation disorder"),
    (["tantrum"], "R45.8", "Other symptoms and signs involving emotional state"),
    (["skoliosis", "scoliosis"], "M41.9", "Scoliosis, unspecified"),
    (["osteoporosis"], "M81.9", "Osteoporosis, unspecified"),
    (["cervical radikulopati", "cervical radiculopathy", "radikulopati servikal", "radikulopati cervical"], "M54.12", "Radiculopathy, cervical region"),
    (["polineuropati", "polyneuropathy"], "G62.9", "Polyneuropathy, unspecified"),
    (["dermatitis alergi", "allergic dermatitis"], "L23.9", "Allergic contact dermatitis, unspecified cause"),
    (["dermatitis seboroik", "seborrhoeic dermatitis"], "L21.9", "Seborrhoeic dermatitis, unspecified"),
    (["dermatitis"], "L30.9", "Dermatitis, unspecified"),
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
    (["audiometri", "timpanometri", "tympanometry", "tympanogram", "impedance audiometry"], "95.41", "Audiometry"),
    (["oae", "otoacoustic", "tes pendengaran"], "95.47", "Hearing examination, not otherwise specified"),
    (["terapi wicara", "speech therapy", "meningkatkan komunikasi"], "93.75", "Other speech training and therapy"),
    (["electrical stimulation"], "93.22", "Ambulation and gait training / electrical stimulation"),
    (["swd", "superlizer", "mwd", "ultrasound diathermy", "diathermy"], "93.35", "Other heat therapy"),
    (["rehab medik", "kedokteran fisik", "fisioterapi", "massage", "traksi", "ergo cycle", "uji fungsi kardiorespirasi", "latihan fungsi", "latihan sensasi", "latihan motorik", "latihan fleksibilitas", "latihan aktivitas", "latihan koordinasi", "neurofasilitasi", "terapi perilaku", "assesment fungsi", "assesment sensibilitas", "assesment kekuatan otot", "assesment fleksibilitas"], "93.39", "Other physical therapy"),
    (["foto thorax", "rontgen thorax", "rontgen dada", "thorak ap"], "87.44", "Routine chest x-ray"),
    (["panoramic"], "87.12", "Other dental x-ray"),
    (["vertebrae lumbalis", "vertebrae"], "87.24", "Other lumbosacral x-ray"),
    (["x-ray cr/dr - genu", "foto genu", "rontgen genu"], "88.27", "Skeletal x-ray of thigh, knee, and lower leg"),
    (["x-ray cr/dr - humerus", "foto humerus", "rontgen humerus"], "88.21", "Skeletal x-ray of shoulder and upper arm"),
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
    (["pemeriksaan urin", "urinalisis", "urin rutin", "cek urin", "lab urin", "urine"], "91.39", "Microscopic examination of urine, other microscopic examination"),
    (["pemeriksaan bta", "bta", "sputum bta", "tes bta", "cek bta", "pewarnaan bta"], "90.49", "Microscopic examination of sputum / BTA, other microscopic examination"),
    (["pemeriksaan feces", "pemeriksaan feses", "feces", "feses", "tinja", "cek feses", "feses rutin"], "90.99", "Microscopic examination of lower gastrointestinal tract and stool, other microscopic examination"),
    (["pemeriksaan darah", "darah rutin", "darah lengkap", "cek darah", "lab darah", "t3", "t4", "tsh", "radioimmunoassay", "laboratorium", "kimia klinik", "hematologi", "immuno-serologi", "sampling", "- lab"], "90.59", "Microscopic examination of blood / clinical laboratory"),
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


def is_vital_signs_tindakan_text(text: str) -> bool:
    """Deteksi pengukuran vital sign rutin (non-prosedur ICD-9) agar tidak memicu kode keliru atau antrean AI berulang."""
    low = re.sub(r"\s+", " ", (text or "").strip().lower())
    if not low:
        return False
    return bool(
        re.search(
            r"\b(?:mengukur|pengukuran|pemeriksaan|cek|ukur)\s+vital\s*signs?\b"
            r"|^\s*vital\s*signs?(?:\s*\([^()]*\))?\s*$",
            low,
        )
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
        "IMPAKSI", "STEMI", "NSTEMI", "AFRVR", "GERD", "ISPA", "PPOK", "COPD", "OMSK", "GBRE", "ADHD", "BPPV", "ADHF", "BPH",
        "CHF", "CAD", "CKD", "HHD", "DHF", "SLE", "CVD", "AMI", "UAP", "SNH", "ICH", "STT",
        "RBBB", "LBBB", "CRBBB", "CLBBB",
        "LBP", "HNP", "CTS", "ISK", "GDD", "GBE", "ASD", "VSD", "KME", "KMD", "KMP",
        "DMT2", "DMT1", "T2DM", "T1DM", "SOPT", "GEA", "AKI", "TIA", "BBLR", "RDS", "DBD",
        "CML", "ITP", "AUB", "LPR", "AMS", "AMK", "BMK", "KMK", "OSA", "OHS", "ALO",
        "SPD", "CPSP", "CPPS", "MTPS", "MGD", "PAD", "CCS", "DCM", "OMI", "PVC", "VPC", "VES", "THD",
        "OA", "RA", "HF", "HT", "DM", "TB", "AF", "PH", "DS", "ID",
    ],
    key=len,
    reverse=True,
)
_SINGKATAN_DIAGNOSA_SET = set(SINGKATAN_DIAGNOSA)

# Anatomical / severity / phase qualifiers that belong to the preceding abbreviation
# (e.g. 'OAGenu' -> 'OA Genu', 'HNPLumbal' -> 'HNP Lumbal', not split into two diagnoses).
_GLUED_QUALIFIER_WORDS = {
    "genu", "lumbal", "lumbar", "cervical", "servikal", "thoracal", "torakal",
    "paru", "pulmo", "bilateral", "unilateral", "dextra", "dektra", "dekstra",
    "sinistra", "kanan", "kiri", "kronis", "kronik", "akut", "grade", "stage",
    "stadium", "type", "tipe", "berat", "ringan", "sedang", "stabil", "eksaserbasi",
    "terkontrol", "lama", "baru", "primer", "sekunder", "esensial", "mielopati",
    "radikulopati", "neuropati", "retinopati", "nefropati", "katarak", "angiopati",
    "hemiplegi", "spastik", "diskinetik", "diplegi", "tetraplegi", "paraplegi",
    "quadriplegi", "sekundum", "primum", "severe", "mild", "moderate",
}

_GLUED_ABBR_TITLE_RE = re.compile(r"^([A-Z][A-Z0-9]{1,11})([A-Z][a-z]{2,})(.*)$")
_GLUED_ABBR_LOWER_RE = re.compile(r"^([A-Z][A-Z0-9]{2,11})([a-z]{3,})(.*)$")

_ABBR_BOUNDARY_RE = re.compile(
    r"(?<=[a-z])(?=(?:OA|DM|HT|TB|LBP|CHF|ADHF|PPOK|CAD|CKD|HHD|DHF|OMSK|BPH|GERD|ISK|ISPA|ACS|CVD|HNP|CTS|SNH|ICH|STT|BPPV|GBRE|GBE|GDD|KME|KMD|KMP)(?![a-zA-Z]))"
    r"|(?<=[A-Z]{2})(?=(?:obs|susp|dd)\b)"
    r"|(?<=[a-z]{3})(?=[A-Z][a-z]{3,})"
    r"|(?<=[a-zA-Z0-9])(?=G[0-9]+\s*P|P[0-9]{4}\b)"
    r"|(?<=[a-z]{3})(?=[A-Z]{2,})"
    r"|(?<=[A-Z]{4})(?=GANGGUAN\s+[A-Z])"
    r"|(?<=[Ll]umbal)(?=muscle\s+weakness\b)"
    r"|(?<=hari)(?=post\s+(?:sctp|sc|op)\b)"
)

_DENTAL_ABBR_LABELS: Dict[str, str] = {
    "KME": "Karies Email",
    "KMD": "Karies Dentin",
    "KMP": "Karies Pulpa Pulpitis",
    "KG": "Karies Gigi",
    "NP": "Nekrosis Pulpa",
    "GP": "Nekrosis Pulpa",
    "GR": "Gangren Radiks Sisa Akar Gigi",
    "IP": "Iritasi Pulpa Pulpitis",
    "IMPAKSI": "Gigi Impaksi",
}

_DENTAL_FDI_TOKEN_RE = re.compile(
    r"\b(KME|KMD|KMP|KG|NP|GP|GR|IP|IMPAKSI)[\s\-_#]*(?:gigi|elemen)?[\s\-_#]*([1-4][1-8]|[5-8][1-5])\b",
    re.IGNORECASE,
)

_CLINICAL_ABBR_EXPANSIONS: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"\b(?:dmt2|t2dm)\b", re.I), "Diabetes Mellitus Type 2"),
    (re.compile(r"\b(?:dmt1|t1dm)\b", re.I), "Diabetes Mellitus Type 1"),
    (re.compile(r"\bht\b", re.I), "Hipertensi"),
    (re.compile(r"\bdm\b", re.I), "Diabetes Mellitus"),
    (re.compile(r"\bppok\b", re.I), "Penyakit Paru Obstruktif Kronik"),
    (re.compile(r"\bsopt\b", re.I), "Sindrom Obstruksi Pasca Tuberkulosis"),
    (re.compile(r"\bbe\b", re.I), "Bronkiektasis"),
    (re.compile(r"\bisk\b", re.I), "Infeksi Saluran Kemih"),
    (re.compile(r"\bgea\b", re.I), "Gastroenteritis Akut"),
    (re.compile(r"\bdhf\b", re.I), "Dengue Haemorrhagic Fever"),
    (re.compile(r"\bsnh\b", re.I), "Stroke Non Hemoragik Infark Serebri"),
    (re.compile(r"\bich\b", re.I), "Intracerebral Haemorrhage"),
    (re.compile(r"\bhnp\b", re.I), "Hernia Nucleus Pulposus"),
    (re.compile(r"\blbp\b", re.I), "Low Back Pain"),
    (re.compile(r"\bstt\b", re.I), "Soft Tissue Tumor"),
    (re.compile(r"\bbppv\b", re.I), "Benign Paroxysmal Positional Vertigo"),
    (re.compile(r"\bgdd\b", re.I), "Global Developmental Delay"),
    (re.compile(r"\bgbre\b", re.I), "Gangguan Bicara dan Bahasa Reseptif Ekspresif"),
    (re.compile(r"\bgbe\b", re.I), "Gangguan Bahasa Ekspresif"),
    (re.compile(r"\bispa\b", re.I), "Infeksi Saluran Pernapasan Akut"),
    (re.compile(r"\bvsd\b", re.I), "Ventricular Septal Defect"),
    (re.compile(r"\bph\b(?!\s*[0-9])", re.I), "Pulmonary Hypertension"),
    (re.compile(r"\badhd\b", re.I), "Attention Deficit Hyperactivity Disorder"),
    (re.compile(r"\b(?:chf|adhf)\b", re.I), "Congestive Heart Failure"),
    (re.compile(r"\balo\b", re.I), "Acute Lung Oedema Pulmonary Oedema"),
    (re.compile(r"\bedem(?:a)?\s+paru\b", re.I), "Pulmonary Oedema"),
    (re.compile(r"\bckd\b", re.I), "Chronic Kidney Disease"),
    (re.compile(r"\bcad\b", re.I), "Coronary Artery Disease"),
    (re.compile(r"\bpad\b", re.I), "Peripheral Arterial Disease"),
    (re.compile(r"\bccs\b", re.I), "Chronic Coronary Syndrome"),
    (re.compile(r"\bafrvr\b", re.I), "Atrial Fibrillation Rapid Ventricular Response"),
    (re.compile(r"\baf\b", re.I), "Atrial Fibrillation"),
    (re.compile(r"\b(?:pvc|vpc|ves)\b", re.I), "Ventricular Premature Depolarization"),
    (re.compile(r"\b(?:rbbb|crbbb)\b", re.I), "Right Bundle Branch Block"),
    (re.compile(r"\b(?:lbbb|clbbb)\b", re.I), "Left Bundle Branch Block"),
    (re.compile(r"\bdcm\b", re.I), "Dilated Cardiomyopathy"),
    (re.compile(r"\bomi\b", re.I), "Old Myocardial Infarction"),
    (re.compile(r"\baki\b", re.I), "Acute Kidney Injury"),
    (re.compile(r"\bhhd\b", re.I), "Hypertensive Heart Disease"),
    (re.compile(r"\bgerd\b", re.I), "Gastro-oesophageal Reflux Disease"),
    (re.compile(r"\bomsk\b", re.I), "Chronic Suppurative Otitis Media"),
    (re.compile(r"\bbph\b", re.I), "Benign Prostatic Hyperplasia"),
]


def split_dental_fdi_notation(text: str) -> Tuple[str, List[str]]:
    """Separate dental abbreviations from 2-digit FDI tooth numbers (e.g. 'KG26' -> ('Karies Gigi', ['26']))."""
    raw = (text or "").strip()
    if not raw:
        return "", []
    tooth_numbers: List[str] = []

    def _repl(m: re.Match) -> str:
        prefix = m.group(1).upper()
        fdi = m.group(2)
        if fdi not in tooth_numbers:
            tooth_numbers.append(fdi)
        return _DENTAL_ABBR_LABELS.get(prefix, prefix)

    cleaned = _DENTAL_FDI_TOKEN_RE.sub(_repl, raw)
    # Also capture standalone FDI tooth numbers in genuine dental diagnosis phrases (e.g. "Impaksi 38", "Gigi 48").
    # Exclude generic 2-letter abbreviations like 'kg' (kilogram in 'BB 36 kg') so vitals are never misread as FDI teeth.
    if re.search(r"\b(?:impaksi|impacted|karies|nekrosis|gangren|pulpitis|kme|kmd|kmp|gigi|molar|incisor|canine|premolar|odont)\b", cleaned, re.I):
        for m in re.finditer(r"\b([1-4][1-8]|[5-8][1-5])\b", cleaned):
            fdi = m.group(1)
            if fdi not in tooth_numbers:
                tooth_numbers.append(fdi)
    return re.sub(r"\s+", " ", cleaned).strip(), tooth_numbers


def resolve_dental_impaksi_code(diag_text: str, clinical_context: str = "") -> Optional[Tuple[str, str]]:
    """Map dental impaction + FDI tooth number or anatomy written in Diagnosa to IM K01.10-K01.18.

    Strictly follows doctor's written diagnosis only (never guesses tooth position from S/O/P
    and never forces IM K01.19 when no tooth anatomy is written — keeps WHO standard K01.1).
    """
    src_diag = (diag_text or "").strip()
    if not src_diag:
        return None
    cleaned, fdi_list = split_dental_fdi_notation(src_diag)
    low = cleaned.lower()
    if re.search(r"\b(?:cerumen|serumen|ear|telinga|feces|fecal|faecal)\b", low):
        return None
    if not re.search(r"\b(?:impaksi|impacted\s+t(?:ooth|eeth)|gigi\s+impaksi)\b", low):
        return None
    if re.search(r"\b(?:supernumerary|mesiodens|kelebihan)\b", low):
        return "K01.18", "Impacted teeth, Supernumerary tooth"

    if fdi_list:
        fdi = fdi_list[0]
        quad, tooth = fdi[0], fdi[1]
        is_max = quad in {"1", "2", "5", "6"}
        is_mand = quad in {"3", "4", "7", "8"}
        if tooth in {"1", "2"}:
            return ("K01.10", "Impacted teeth, Maxillary incisor") if is_max else ("K01.11", "Impacted teeth, Mandibular incisor")
        if tooth == "3":
            return ("K01.12", "Impacted teeth, Maxillary canine") if is_max else ("K01.13", "Impacted teeth, Mandibular canine")
        if tooth in {"4", "5"}:
            return ("K01.14", "Impacted teeth, Maxillary premolar") if is_max else ("K01.15", "Impacted teeth, Mandibular premolar")
        if tooth in {"6", "7", "8"} and (is_max or is_mand):
            return ("K01.16", "Impacted teeth, Maxillary molar") if is_max else ("K01.17", "Impacted teeth, Mandibular molar")

    is_max_txt = bool(re.search(r"\b(?:maxilla|maxillary|maksila|rahang\s*atas|upper)\b", low))
    is_mand_txt = bool(re.search(r"\b(?:mandibula|mandibular|rahang\s*bawah|lower)\b", low))
    if re.search(r"\b(?:molar|geraham|m[123])\b", low):
        if is_max_txt:
            return "K01.16", "Impacted teeth, Maxillary molar"
        if is_mand_txt:
            return "K01.17", "Impacted teeth, Mandibular molar"
    if re.search(r"\b(?:incisor|insisivus|seri)\b", low):
        if is_max_txt:
            return "K01.10", "Impacted teeth, Maxillary incisor"
        if is_mand_txt:
            return "K01.11", "Impacted teeth, Mandibular incisor"
    if re.search(r"\b(?:canine|caninus|taring)\b", low):
        if is_max_txt:
            return "K01.12", "Impacted teeth, Maxillary canine"
        if is_mand_txt:
            return "K01.13", "Impacted teeth, Mandibular canine"
    if re.search(r"\b(?:premolar)\b", low):
        if is_max_txt:
            return "K01.14", "Impacted teeth, Maxillary premolar"
        if is_mand_txt:
            return "K01.15", "Impacted teeth, Mandibular premolar"
    return None


def normalize_clinical_diagnosis_text(
    text: str,
    include_dental_expand: bool = True,
    is_rehab_or_pediatric: bool = False,
) -> str:
    """Normalize Indonesian hospital abbreviations and separate dental FDI numbers before code lookup."""
    norm, _ = split_dental_fdi_notation(text or "")
    if not norm:
        return ""
    if include_dental_expand:
        for abbr, label in _DENTAL_ABBR_LABELS.items():
            if abbr == "IMPAKSI":
                continue
            norm = re.sub(rf"\b{re.escape(abbr)}\b", label, norm, flags=re.IGNORECASE)
    for pat, repl in _CLINICAL_ABBR_EXPANSIONS:
        norm = pat.sub(repl, norm)

    # Expand context-sensitive standalone abbreviations segment by segment (DS, and in rehab/pediatric: ASD, ID)
    out_segs: List[str] = []
    for raw_seg in re.split(r"\s*;\s*", norm):
        seg = raw_seg.strip()
        if not seg:
            continue
        if re.fullmatch(r"(?:(?:obs(?:ervasi)?|susp(?:ek|ect)?|riwayat|rwy|rw)\.?\s+)?ds", seg, re.IGNORECASE):
            seg = re.sub(r"\bds\b", "Down Syndrome", seg, flags=re.IGNORECASE)
        if is_rehab_or_pediatric:
            if re.search(r"\basd\b", seg, re.IGNORECASE) and not re.search(
                r"\b(?:sekundum|secundum|primum|atrial|septal|jantung|cardiac|heart)\b", seg, re.IGNORECASE
            ):
                seg = re.sub(r"\basd\b", "Autism Spectrum Disorder", seg, flags=re.IGNORECASE)
            if re.fullmatch(r"(?:(?:obs(?:ervasi)?|susp(?:ek|ect)?|riwayat|rwy|rw)\.?\s+)?id", seg, re.IGNORECASE):
                seg = re.sub(r"\bid\b", "Intellectual Disability", seg, flags=re.IGNORECASE)
            if re.fullmatch(r"(?:(?:obs(?:ervasi)?|susp(?:ek|ect)?|riwayat|rwy|rw)\.?\s+)?spd", seg, re.IGNORECASE):
                seg = re.sub(r"\bspd\b", "Sensory Processing Disorder", seg, flags=re.IGNORECASE)
        out_segs.append(seg)
    norm = " ; ".join(out_segs) if out_segs else norm
    return re.sub(r"\s+", " ", norm).strip()


def _split_upper_abbreviations(token: str) -> List[str]:
    """Split merged uppercase medical abbreviations like 'LBPOA' -> ['LBP', 'OA'], 'GDDDS' -> ['GDD', 'DS'], 'DMT2HT' -> ['DMT2', 'HT']."""
    if not (token.isupper() and token.isalnum() and len(token) >= 4):
        return [token]
    if re.match(r"^[A-Z][0-9]{2}", token) or re.match(r"^(?:G[0-9]+P[0-9]+|P[0-9]{3,})", token):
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


def _expand_glued_segment(seg: str, _depth: int = 0) -> List[str]:
    """Split merged abbreviations anywhere in a segment (e.g. 'GDDDS', 'GBRE e.c ASDISPA atas', 'GDDUnderweight')."""
    seg = seg.strip(" ;,-")
    if not seg or _depth >= 6:
        return [seg] if seg else []
    words = seg.split()
    for idx_w, raw_w in enumerate(words):
        lead_p = ""
        trail_p = ""
        m_wrap = re.match(r"^([^A-Za-z0-9]*)(.*?)([^A-Za-z0-9]*)$", raw_w)
        core_w = m_wrap.group(2) if m_wrap else raw_w
        if m_wrap:
            lead_p, trail_p = m_wrap.group(1), m_wrap.group(3)
        if not core_w or len(core_w) < 4:
            continue

        prefix = " ".join(words[:idx_w]).strip()
        suffix = " ".join(words[idx_w + 1 :]).strip()

        # Case 1: Pure uppercase (alnum) merged abbreviations anywhere in the segment
        # e.g. 'GDDDS', 'LBPOA Genu', 'GBRE e.c ASDISPA atas perbaikan', 'DMT2HT'
        if core_w.isupper() and core_w.isalnum():
            split_parts = _split_upper_abbreviations(core_w)
            if len(split_parts) > 1:
                built: List[str] = []
                for idx_p, abbr in enumerate(split_parts):
                    piece = abbr
                    if idx_p == 0:
                        piece = f"{prefix} {lead_p}{piece}".strip()
                    if idx_p == len(split_parts) - 1:
                        piece = f"{piece}{trail_p} {suffix}".strip()
                    built.extend(_expand_glued_segment(piece, _depth + 1))
                return built

        # Case 2: Known uppercase abbreviation(s) glued directly to a TitleCase or lowercase word
        # e.g. 'GDDUnderweight' -> ['GDD', 'Underweight'], 'GBEgangguan atensi' -> ['GBE', 'gangguan atensi'],
        #      'Hemiparese Dektra ec SNHAfasia Motorik' -> ['Hemiparese Dektra ec SNH', 'Afasia Motorik'],
        #      'OAGenu' -> ['OA Genu'] (qualifier kept with space, not split into two diagnoses)
        for glued_rx in (_GLUED_ABBR_TITLE_RE, _GLUED_ABBR_LOWER_RE):
            m_glued = glued_rx.match(core_w)
            if not m_glued:
                continue
            abbr_head, tail_word, tail_rest = m_glued.group(1), m_glued.group(2), m_glued.group(3)
            abbr_parts: Optional[List[str]] = None
            if abbr_head in _SINGKATAN_DIAGNOSA_SET:
                abbr_parts = [abbr_head]
            else:
                decomposed = _split_upper_abbreviations(abbr_head)
                if len(decomposed) > 1:
                    abbr_parts = decomposed
            if not abbr_parts:
                continue
            # For 2-letter single abbreviations (e.g. OA, HT, DM, DS, ID), only split before TitleCase
            # (avoid double-Shift typos like 'IDiopatik' or 'PHaryngitis').
            is_single_2char = len(abbr_parts) == 1 and len(abbr_parts[0]) == 2
            if is_single_2char and not tail_word[0].isupper():
                continue
            tail_full = f"{tail_word}{tail_rest}{trail_p}".strip()
            if tail_word.lower() in _GLUED_QUALIFIER_WORDS:
                # Anatomical/severity modifier belongs to the last abbreviation -> join with space
                built = []
                for idx_p, abbr in enumerate(abbr_parts):
                    piece = abbr
                    if idx_p == 0:
                        piece = f"{prefix} {lead_p}{piece}".strip()
                    if idx_p == len(abbr_parts) - 1:
                        piece = f"{piece} {tail_full} {suffix}".strip()
                    built.extend(_expand_glued_segment(piece, _depth + 1))
                return built
            built = []
            for idx_p, abbr in enumerate(abbr_parts):
                piece = f"{prefix} {lead_p}{abbr}".strip() if idx_p == 0 else abbr
                built.extend(_expand_glued_segment(piece, _depth + 1))
            tail_seg = f"{tail_full} {suffix}".strip()
            if tail_seg:
                built.extend(_expand_glued_segment(tail_seg, _depth + 1))
            return built

    return [seg]


def is_numbering_noise_text(val: Any) -> bool:
    """True when text is pure numbering/punctuation noise (e.g. '(1.2)', '(9)', '1.', '-') with no clinical words."""
    s = str(val or "").strip()
    if not s or s in {"-", "--", "."}:
        return True
    if re.search(r"[A-Za-z]{2,}", s):
        return False
    if re.search(r"\b[A-TV-Z][0-9]{2}\b", s.upper()):
        return False
    return True


_NEURO_EC_DEFICIT_RE = re.compile(
    r"\b(?:hemipares[ie]\w*|hemipleg\w*|monopares[ie]\w*|monopleg\w*|parapares[ie]\w*|parapleg\w*|"
    r"tetrapares[ie]\w*|tetrapleg\w*|quadripares[ie]\w*|quadripleg\w*|disartr\w*|dysartr\w*|"
    r"afasi\w*|aphasi\w*|disfagi\w*|dysphagi\w*|gdd|global\s+developmental\s+delay|parese|paresis)\b",
    re.IGNORECASE,
)
_NEURO_EC_CAUSE_RE = re.compile(
    r"\b(?:ich|ivh|sah|snh|stroke|sequel\w*|infark|infarction|cp|cerebral\s+palsy|spastik)\b",
    re.IGNORECASE,
)
_NEURO_EC_SEP_RE = re.compile(r"\s+(?:e\.?\s*c\.?)\s+", re.IGNORECASE)


def split_neuro_ec_pair(text: str) -> Optional[Tuple[str, str]]:
    """Split neurological deficit + etiology written with 'e.c.' (e.g. 'Hemiparese sinistra e.c ICH') so both get coded."""
    s = str(text or "").strip()
    if not s or ";" in s or not _NEURO_EC_SEP_RE.search(s):
        return None
    parts = _NEURO_EC_SEP_RE.split(s, maxsplit=1)
    if len(parts) != 2:
        return None
    left, right = parts[0].strip(" ;,-"), parts[1].strip(" ;,-")
    if not left or not right:
        return None
    if _NEURO_EC_DEFICIT_RE.search(left) and _NEURO_EC_CAUSE_RE.search(right):
        return left, right
    return None


def split_merged_diagnosa(val: Any) -> str:
    """Clean 'Diagnosa :' prefixes and split merged diagnoses such as 'GDDDS', 'LBPOA Genu', 'GDDUnderweight', or 'SciaticaOA genu'."""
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
        # Normalize eye-laterality shorthand ('oDS', 'oD', 'oS') before boundary splitting so 'oDS' is never split as 'o ; DS'
        cleaned = re.sub(r"\bo(DS|D|S)\b", lambda m: "O" + m.group(1), cleaned)
        # Split comma-separated explicit ICD-10 diagnosis lists (e.g. "I50.0 (Gagal Jantung), I10, E87.6 (Hipokalemia)")
        cleaned = re.sub(
            r"(?<=\))\s*,\s*(?=[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?\b)"
            r"|(?<=\b[A-TV-Z][0-9]{2}\.[0-9A-Z])\s*,\s*(?=[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?\b)"
            r"|(?<=\b[A-TV-Z][0-9]{2})\s*,\s*(?=[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?\b)",
            " ; ",
            cleaned,
        )
        # Insert separator between lowercase/digit end and uppercase diagnosis/obstetric code
        cleaned = _ABBR_BOUNDARY_RE.sub(" ; ", cleaned)
        # Split specific clinically unambiguous glued words & space-separated pairs observed in hospital records
        cleaned = re.sub(r"(?i)\b(hyperthyroid(?:ism)?)(grave(?:s)?)\b", r"\1 ; \2", cleaned)
        cleaned = re.sub(r"(?i)\b(motor(?:ik)?)(lbp)\b", r"\1 ; \2", cleaned)
        cleaned = re.sub(r"(?i)(delay(?:ed)?)(autism\b)", r"\1 ; \2", cleaned)
        cleaned = re.sub(
            r"(?i)(bilateral|dextra|dektra|dekstra|sinistra)"
            r"(joint\s+stiffness\b|polineuropati\b|polyneuropathy\b|neuropati\b|neuropathy\b"
            r"|radikulopati\b|skoliosis\b|scoliosis\b|spondylosis\b|spondylolistesis\b"
            r"|osteoporosis\b|dispepsia\b|dyspepsia\b|hipertensi\b|gangguan\b|ggn\b"
            r"|myalgia\b|cervicalgia\b|shoulder\s+pain\b|knee\s+pain\b|muscle\s+(?:spasm|weakness)\b)",
            r"\1 ; \2",
            cleaned,
        )
        cleaned = re.sub(
            r"(?i)(radikulopati|radiculopathy)(gn\s+fungsi\b|ggn\s+fungsi\b|gangguan\s+fungsi\b)",
            r"\1 ; \2",
            cleaned,
        )
        cleaned = re.sub(
            r"(?<=\bDx)(?=(?:Myogenic|Shoulder|Knee|Hip|Ankle|Wrist|Elbow|Muscle|Joint|Cervical|Lumbar|Lumbal|"
            r"Thoracal|Spondyl|Skolios|Scolios|Osteo|Stroke|Hemipar|Polineur|Neuropat|Trigger|Frozen|Rotator|"
            r"Tendin|Bursit|Myalgia|Gangguan)\b)",
            " ; ",
            cleaned,
        )
        cleaned = re.sub(
            r"(?i)(pneumonia|bronkitis|asma(?:\s+persisten(?:\s+(?:ringan|sedang|berat))?)?|dermatitis|"
            r"epilepsi|hipertensi|dispepsia|skoliosis|spondylosis|spondylolistesis|radikulopati|"
            r"osteoporosis|gastritis|faringitis|rhinitis|sinusitis|tonsilitis|vertigo|cephalgia|"
            r"migrain|myalgia|cervicalgia|anemia|obesitas|stunting|tantrum|oromotor)"
            r"(obs\b|susp\b|gangguan\s+[a-z]|ggn\s+[a-z]|dispepsia\b|dyspepsia\b|feeding\s+problem\b|"
            r"skoliosis\b|scoliosis\b|osteoporosis\b|polineuropati\b|epilepsi\b)",
            r"\1 ; \2",
            cleaned,
        )
        cleaned = re.sub(
            r"(?<=\bSNH)(?=EPILEPSI\b)|(?<=\bICH)(?=EPILEPSI\b)|(?<=\bHT)(?=EPILEPSI\b)|(?<=\bDM)(?=EPILEPSI\b)",
            " ; ",
            cleaned,
        )
        cleaned = re.sub(
            r"(?<=[0-9])(?=(?:Osteoporosis|Skoliosis|Scoliosis|Spondylosis|Spondylolistesis|"
            r"Hipertensi|Dispepsia|Dyspepsia|Underweight|Stunting|Anemia|Epilepsi|Obesitas|"
            r"Pneumonia|Dermatitis|Hemipares|Stroke|Myalgia|Gastritis|Vertigo|Cephalgia)\b)",
            " ; ",
            cleaned,
        )
        cleaned = re.sub(
            r"(?i)\b(lbp)\s+(osteoporosis|skoliosis|scoliosis|dispepsia|dyspepsia|hipertensi|hypertension|"
            r"dm|ht|hhd|chf|cad|ppok|gerd|gastritis|vertigo|cephalgia|epilepsi|anemia|obesitas|"
            r"myalgia|cervicalgia|shoulder\s+pain|knee\s+pain|frozen\s+shoulder|trigger\s+finger|cts|oa\s+genu)\b",
            r"\1 ; \2",
            cleaned,
        )
        cleaned = re.sub(
            r"(?i)\b(hypertension|hipertensi)\s+(lbp|dm|hhd|chf|cad|ppok|dispepsia|dyspepsia|epilepsi|"
            r"stroke|snh|ich|vertigo|cephalgia|oa\s+genu|hnp|skoliosis|spondylosis|osteoporosis)\b",
            r"\1 ; \2",
            cleaned,
        )
        cleaned = re.sub(
            r"(?i)\b(epilepsi|epilepsy)\s+(gangguan\s+mental\s+organik|gdd|gbe|gbre|asd|adhd|cerebral\s+palsy|hipertensi|ht|dm|dispepsia)\b",
            r"\1 ; \2",
            cleaned,
        )
        cleaned = re.sub(
            r"(?i)\b(migrain(?:e)?(?:\s+type)?\s+headache)\s+(hypercholesterolemia|hiperkolesterolemia|hypertension|hipertensi|dispepsia|dm|ht)\b",
            r"\1 ; \2",
            cleaned,
        )
        cleaned = re.sub(
            r"(?i)\b(tantrum)\s+(obs\.?\s+adhd|susp\.?\s+adhd|adhd|asd|gbe|gbre|gdd)\b",
            r"\1 ; \2",
            cleaned,
        )
        cleaned = re.sub(
            r"(?i)\b(spondylosis|skoliosis|scoliosis)\s+(susp\.?\s+hnp|obs\.?\s+hnp)\b",
            r"\1 ; \2",
            cleaned,
        )
        cleaned = re.sub(
            r"(?i)\b(cervicalgia)\s+(shoulder\s+pain|lbp|myalgia|hnp|cts|oa\s+genu|polineuropati)\b",
            r"\1 ; \2",
            cleaned,
        )
        cleaned = re.sub(
            r"(?i)\b(tongue\s+tie)\s+(gg\.?\s+oromotor|ggn\.?\s+oromotor|gangguan\s+oromotor|feeding\s+problem)\b",
            r"\1 ; \2",
            cleaned,
        )
        cleaned = re.sub(
            r"(?i)\b(humerus|femur|radius|ulna|tibia|fibula|clavicula|patella)\s+(muscle\s+spasm(?:e)?|joint\s+stiffness|myalgia|lbp)\b",
            r"\1 ; \2",
            cleaned,
        )
        cleaned = re.sub(
            r"(?i)\b(ich|snh|stroke(?:\s+infark)?)\s+(shoulder\s+pain|lbp|oa\s+genu|hipertensi|ht|dm|epilepsi|dispepsia|frozen\s+shoulder|insomnia)\b",
            r"\1 ; \2",
            cleaned,
        )
        cleaned = re.sub(
            r"(?i)(dektra|dextra|dekstra|sinistra|bilateral)\s*-\s*(polineuropati|polyneuropathy|neuropati|lbp|oa\s+genu|dm|ht|hipertensi|dispepsia)\b",
            r"\1 ; \2",
            cleaned,
        )
        cleaned = re.sub(
            r"(?i)\b(fr\.?\s*kompresi[^;]*?\b(?:l[1-5](?:[\s,\-]+(?:dan\s+)?[1-5])*|lumbal|thorakal|vl\s*[0-9]+|vt\s*[0-9]+))\s+(osteoporosis)\b",
            r"\1 ; \2",
            cleaned,
        )
        raw_segs: List[str] = []
        for seg in re.split(r"\s*;\s*|\s+\+\s*", cleaned):
            seg = seg.strip(" ;,-")
            if not seg:
                continue
            raw_segs.extend(_expand_glued_segment(seg))

        _ORPHAN_LATERALITY_ONLY = {
            "dx", "sin", "dektra", "dextra", "dekstra", "sinistra", "bilateral", "ad", "as", "ads", "od", "os", "ods",
        }
        for seg in raw_segs:
            if is_numbering_noise_text(seg):
                continue
            seg_norm = re.sub(r"\s+", " ", seg.strip().lower())
            if not seg_norm or seg_norm in seen_lower:
                continue
            if len(raw_segs) >= 2 and seg_norm in _ORPHAN_LATERALITY_ONLY:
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
    koding_manual: bool = False,
) -> List[Dict[str, Any]]:
    """Apply rehab-specific shorthand rules that override stale AI translations.

    Rehab Medik: GBE = Gangguan Bahasa Ekspresif (F80.1), ASD = Autism Spectrum
    Disorder (F84.0), never atrial septal defect (Q21.1), and ID = Intellectual
    Disability (F71.1).
    """
    if not is_rehab or not diagnosa_rows:
        return diagnosa_rows
    raw = split_merged_diagnosa(raw_diag_text or "").lower()
    if not raw:
        return diagnosa_rows

    has_gbe = bool(re.search(r"\bgbe\b", raw))
    has_gbre = bool(re.search(r"\bgbre\b", raw))
    has_gastro = bool(re.search(r"gastro|diare|diarrh|colitis", raw))
    has_asd = bool(re.search(r"\basd|autis", raw))
    has_id = bool(
        re.search(
            r"\bid\b|intellectual\s+disability|mental\s+retardation|retardasi\s+mental|disabilitas\s+intelektual",
            raw,
        )
    )
    has_cardiac_asd = bool(
        re.search(r"defek\s*septum|septum\s*atrium|atrial\s*septal|jantung|cardiac|q21", raw)
    )
    # True ONLY when susp/obs explicitly modifies ASD/autism in the SAME segment
    # (e.g. 'susp ASD', 'obs ASD', 'GBRE susp ASD'), never when obs/susp belongs to
    # another diagnosis in the same visit (e.g. 'ASD ; obs Febris' or 'ASD ; obs ADHD').
    asd_susp = bool(
        re.search(
            r"(?:^|[;\n])\s*(?:[^\n;]{0,25}\b)?(?:susp(?:ek|ect)?\.?|obs(?:ervasi)?\.?)\s*(?:[^\n;]{0,15}\s+)?(?:asd|autis)",
            raw,
        )
        or re.search(r"(?:susp(?:ek|ect)?\.?|obs(?:ervasi)?\.?)\s*(?:asd|autis)", raw)
    ) and has_asd

    for row in diagnosa_rows:
        txt = str(row.get("diagnosa") or "").lower()
        code = str(row.get("icd10") or "").strip().upper()
        row_is_susp = bool(re.match(r"^\s*(?:susp(?:ek|ect)?\.?|obs(?:ervasi)?\.?)\b", txt))

        # GBE is a language disorder shorthand in this hospital, not gastroenteritis.
        if has_gbe and not has_gastro:
            if code.startswith(("A09", "A08", "K52")) or "gastroenteritis" in txt:
                row["icd10"] = "F80.1"
                row["deskripsi_icd10"] = "Expressive language disorder"
                if "gastroenteritis" in txt or re.search(r"\bgbe\b", txt):
                    row["diagnosa"] = "GBE"
                row["sumber"] = "kaidah_rehab"

        # GBRE is Receptive-Expressive Language Disorder (F80.2), never F80.1 or gastroenteritis.
        if has_gbre and re.search(r"\bgbre\b", txt) and not re.search(r"\bgbe\b", txt):
            if code in {"", "F80.1"} or code.startswith(("A09", "A08", "K52")):
                row["icd10"] = "F80.2"
                row["deskripsi_icd10"] = "Receptive language disorder"
                row["sumber"] = "kaidah_rehab"

        # In Rehab Medik, ASD = Autism Spectrum Disorder, not atrial septal defect.
        if has_asd and not has_cardiac_asd:
            is_cardiac_row = bool(
                re.search(r"septum|atrial|jantung|cardiac", txt)
            ) or code.startswith("Q21")
            is_asd_row = bool(re.search(r"\basd\b|autis", txt)) or is_cardiac_row
            if is_asd_row:
                is_suspected_asd = row_is_susp or (asd_susp and not re.search(r"\bautis", txt))
                is_atypical_autism = bool(re.search(r"\b(?:atipikal|atypical)\b", txt))
                if is_suspected_asd:
                    target = "Z03.8"
                    target_desc = "Observation for other suspected diseases and conditions"
                elif is_atypical_autism:
                    target = "F84.1"
                    target_desc = "Atypical autism"
                else:
                    target = "F84.0"
                    target_desc = "Childhood autism"
                row["icd10"] = target
                row["deskripsi_icd10"] = target_desc
                if is_cardiac_row:
                    row["diagnosa"] = "ASD"
                row["sumber"] = "kaidah_rehab"

        # In Rehab Medik, ID = Intellectual Disability (F71.1).
        if has_id:
            is_id_row = bool(
                re.fullmatch(
                    r"\s*(?:id|intellectual\s+disability|mental\s+retardation|retardasi\s+mental|disabilitas\s+intelektual)\s*",
                    txt,
                )
                or (re.search(r"\bid\b", txt) and not re.search(r"\basd\b|\bgbe\b|\bgdd\b|\badhd\b|\bgbre\b", txt))
            )
            if is_id_row and (not re.match(r"^F7[0-9]", code) or code in {"F79", "F79.9"}):
                row["icd10"] = "F71.1"
                row["deskripsi_icd10"] = "Significant impairment of behaviour requiring attention or"
                row["sumber"] = "kaidah_rehab"

    # Restore dropped "ID" diagnosis when stale AI override omitted it from Rehab diagnosis list,
    # or when unsplit single-sheet "ASD ; ID" has not yet been split into separate rows.
    if has_id and not koding_manual:
        split_expanded: List[Dict[str, Any]] = []
        for row in diagnosa_rows:
            d_raw = str(row.get("diagnosa") or "").strip()
            if ";" in d_raw and re.search(r"\bid\b", d_raw.lower()):
                segs = [s.strip() for s in re.split(r"\s*;\s*|\n+", d_raw) if s.strip()]
                if len(segs) > 1:
                    for seg in segs:
                        seg_l = seg.lower()
                        if re.fullmatch(
                            r"id|intellectual\s+disability|mental\s+retardation|retardasi\s+mental|disabilitas\s+intelektual",
                            seg_l,
                        ):
                            split_expanded.append({
                                "poli": row.get("poli") or "-",
                                "diagnosa": seg,
                                "icd10": "F71.1",
                                "deskripsi_icd10": "Significant impairment of behaviour requiring attention or",
                                "sumber": "kaidah_rehab",
                            })
                        elif has_asd and not has_cardiac_asd and re.search(r"\basd\b|autis", seg_l):
                            target = "Z03.8" if re.match(r"^\s*(?:susp|obs)", seg_l) else "F84.0"
                            split_expanded.append({
                                "poli": row.get("poli") or "-",
                                "diagnosa": seg,
                                "icd10": target,
                                "deskripsi_icd10": (
                                    "Observation for other suspected diseases and conditions"
                                    if target == "Z03.8"
                                    else "Childhood autism"
                                ),
                                "sumber": "kaidah_rehab",
                            })
                        else:
                            hits = suggest_icd10_for_text(seg)
                            split_expanded.append({
                                "poli": row.get("poli") or "-",
                                "diagnosa": seg,
                                "icd10": hits[0]["kode"] if hits else "",
                                "deskripsi_icd10": hits[0]["deskripsi"] if hits else "",
                                "sumber": hits[0]["sumber"] if hits else (row.get("sumber") or "kaidah_rehab"),
                            })
                    continue
            split_expanded.append(row)
        diagnosa_rows = split_expanded

        already_has_id = any(
            bool(
                re.search(
                    r"\bid\b|intellectual\s+disability|mental\s+retardation|retardasi\s+mental|disabilitas\s+intelektual",
                    str(r.get("diagnosa") or "").lower(),
                )
                or str(r.get("icd10") or "").strip().upper().startswith("F7")
            )
            for r in diagnosa_rows
        )
        if not already_has_id:
            default_poli = next(
                (str(r.get("poli") or "").strip() for r in diagnosa_rows if str(r.get("poli") or "").strip()),
                "-",
            )
            diagnosa_rows.append({
                "poli": default_poli,
                "diagnosa": "ID",
                "icd10": "F71.1",
                "deskripsi_icd10": "Significant impairment of behaviour requiring attention or",
                "sumber": "kaidah_rehab",
            })

    # Remove duplicate rows produced when stale AI split one shorthand into two rows
    # within the SAME poli (e.g. "ASD" -> "Defek septum atrium (ASD)" + "AUTISM SPECTRUM DISORDER"),
    # while preserving rows across distinct polis on Konsul 2-poli SEPs.
    deduped: List[Dict[str, Any]] = []
    seen_rehab_codes = set()
    for row in diagnosa_rows:
        code = str(row.get("icd10") or "").strip().upper()
        p_norm = re.sub(
            r"^(?:poli(?:klinik)?|instalasi)\s+",
            "",
            str(row.get("poli") or "").strip().lower(),
        ).strip()
        rk = (p_norm, code)
        if row.get("sumber") == "kaidah_rehab" and rk in seen_rehab_codes:
            continue
        if row.get("sumber") == "kaidah_rehab":
            seen_rehab_codes.add(rk)
        deduped.append(row)
    return deduped


def _normalize_tindakan_match_text(value: str) -> str:
    base = re.sub(r"\s*\([^()]*\)\s*", " ", value or "")
    return re.sub(r"[^a-z0-9]+", " ", base.lower()).strip()


def _is_cerumen_irrigation_proc(text: str) -> bool:
    """True when procedure text is ear cerumen extraction/irrigation (96.52), excluding foreign body removal."""
    low = (text or "").lower()
    if not low or re.search(r"\b(?:benda\s+asing|foreign\s+body)\b", low):
        return False
    return bool(
        re.search(
            r"\b(?:ekstraksi|irigasi|extraction|irrigation|syringing|toilet)\b.*\b(?:serumen|cerumen|ear\s*wax)\b"
            r"|\b(?:serumen|cerumen)\b.*\b(?:ekstraksi|irigasi|extraction|irrigation)\b"
            r"|\birigasi\s+telinga\b",
            low,
        )
    )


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
    """Description for a typed ICD-9 code (local rules first, then official icd9.db Tabular List)."""
    clean = (code or "").strip()
    if not clean:
        return ""
    built = _ICD9_RULE_DESCRIPTIONS.get(clean, "")
    if built:
        return built
    try:
        from app.services.icd9 import get_icd9_service

        detail = get_icd9_service().lookup_code(clean)
        if detail and detail.get("judul"):
            return str(detail["judul"])
    except Exception:
        pass
    return ""


def _is_non_rehab_specialty_procedure(tindakan_text: str) -> bool:
    """Return True when a procedure row explicitly belongs to a non-Rehab specialty (Mata/THT/Gigi/Imaging)."""
    low = (tindakan_text or "").lower()
    if not low:
        return False
    if "(rehab medik)" in low or "(kfr)" in low or "(fisioterapi)" in low:
        return False
    if any(
        tag in low
        for tag in (
            "(mata)",
            "(tht)",
            "(gigi)",
            "(obgyn)",
            "(radiologi)",
            "(laboratorium)",
            "(jantung)",
            "(bedah)",
        )
    ):
        return True
    return bool(
        re.search(
            r"\b(?:epilasi|slit\s*lamp|tonometr[iy]|refraksi|funduskopi|ekstraksi\s+serumen|"
            r"irigasi\s+serumen|audiometr[iy]|t[iy]mpanometr[iy]|spirometr[iy]|ekg|ecg|"
            r"ekokardiografi|echocardiograph|usg|ultrasonografi|rontgen|x[\-\s]?ray|ct[\-\s]?scan|msct|mri)\b",
            low,
        )
    )


def _score_explicit_icd9_match(tindakan_text: str, code: str) -> int:
    """Score clinical compatibility between a Rehab procedure row and a doctor-written ICD-9 code.

    Returns a negative value (-100) for clinically incompatible pairs (e.g. assigning Diathermy 93.34
    or Behavior therapy 94.33 onto an Assessment row or an Ophthalmology procedure).
    """
    low = (tindakan_text or "").lower()
    c = (code or "").strip().upper()
    if not low or not c:
        return -100

    is_rehab_code = c == "94.33" or c.startswith(("93.0", "93.1", "93.2", "93.3", "93.7", "93.8"))
    if is_rehab_code and _is_non_rehab_specialty_procedure(low):
        return -100

    is_cardio_ergo = any(k in low for k in ("ergo cycle", "ergocycle", "kardiorespirasi", "cardiorespirat"))
    is_assess = (
        any(k in low for k in ("assesment", "assessment", "asesmen", "evaluasi", "uji fungsi"))
        and not is_cardio_ergo
    )
    is_therapy = any(
        k in low
        for k in (
            "latihan", "terapi", "tatalaksana", "tata laksana", "training",
            "diathermy", "stimul", "massage", "traksi", "swd", "mwd", "irr",
            "superlizer", "infrared", "tens", "okupasi", "sensasi integrasi", "sensori integrasi",
            "ergo cycle", "ergocycle",
        )
    )
    is_assess_code = c in {"89.01", "89.03", "89.05"} or c.startswith("93.0")
    is_therapy_code = c == "94.33" or c.startswith(("93.1", "93.2", "93.3", "93.7", "93.8"))

    # Hard guard: never assign a Rehab therapy code (94.33 / 93.34 / 93.39 / 93.75 / 93.83)
    # onto a pure Assessment/Evaluation row!
    if is_assess and not is_therapy and is_therapy_code:
        return -100

    score = 0
    if is_cardio_ergo and c in {"93.36", "89.41", "89.44"}:
        score += 12
    desc_low = _icd9_description_from_code(c).lower()
    if is_assess_code:
        if is_assess:
            score += 10
        elif is_therapy:
            score -= 4
    if is_therapy_code:
        if is_therapy:
            score += 3
        elif is_assess:
            score -= 10
    if is_assess and ("interview" in desc_low or "evaluation" in desc_low or "examination" in desc_low):
        score += 3

    if "ultrasound" in low and c == "93.34":
        score += 12
    elif "ultrasound" in low and c == "93.35":
        score += 8

    if any(k in low for k in ("swd", "mwd", "diathermy")):
        if c == "93.34":
            score += 11
        elif c == "93.35":
            score += 11
    if any(k in low for k in ("irr", "superlizer", "infrared")):
        if c == "93.35":
            score += 12
        elif c == "93.34":
            score += 9

    if ("stimul" in low or "tens" in low) and c in {"93.39", "93.38"}:
        score += 12
    if "traksi" in low and c.startswith("93.2"):
        score += 12
    if any(k in low for k in ("terapi perilaku", "perilaku", "meniru")) and c == "94.33":
        score += 12
    if any(k in low for k in ("memori", "kognisi")) and is_therapy and c == "94.33":
        score += 8
    if any(k in low for k in ("okupasi", "sensasi integrasi", "sensori integrasi", "motorik halus", "adl")) and c == "93.83":
        score += 12
    if any(k in low for k in ("wicara", "bahasa", "bicara", "menelan")) and not is_assess and c.startswith("93.7"):
        score += 12
    if "massage" in low and c == "93.39":
        score += 8
    return score


def _pick_best_explicit_icd9_for_row(
    tindakan_text: str,
    pool: List[str],
    fallback_idx: int,
    used_codes: Optional[set] = None,
) -> str:
    """Select the best clinically compatible doctor-written ICD-9 code for a procedure row."""
    if not pool:
        return ""
    best_code = ""
    best_score = -100
    for code in pool:
        sc = _score_explicit_icd9_match(tindakan_text, code)
        if sc <= -100:
            continue
        if used_codes and code not in used_codes:
            sc += 2
        if sc > best_score:
            best_score = sc
            best_code = code
    if best_code and best_score > 0:
        return best_code
    if len(pool) == 1 and _score_explicit_icd9_match(tindakan_text, pool[0]) > -100:
        return pool[0]
    if _is_non_rehab_specialty_procedure(tindakan_text):
        return ""
    return ""


def _tindakan_key(val: str) -> str:
    """Normalize a procedure name by removing trailing parenthetical doctor/poli notes."""
    if not val:
        return ""
    base = val
    # Remove one or more trailing "( ... )" groups (doctor names, unit notes)
    base = re.sub(r"\s*\([^()]*\)\s*$", "", base).strip()
    base = re.sub(r"\s*\([^()]*\)\s*$", "", base).strip()
    return re.sub(r"\s+", " ", base).lower()


_DORSOPATHY_SITE_RULES: List[Tuple[str, str, str]] = [
    (r"\b(?:multiple\s+sites?|multilevel)\b", "0", "Multiple sites in spine"),
    (r"\b(?:occipito[-\s]*atlanto|atlanto[-\s]*axial|c1[-\s]*c2)\b", "1", "Occipito-atlanto-axial region"),
    (r"\b(?:cervicothorac(?:ic)?|servikotorak(?:al)?)\b", "3", "Cervicothoracic region"),
    (r"\b(?:cervical|servikal)\b", "2", "Cervical region"),
    (r"\b(?:thoracolumb(?:ar)?|torakolumb(?:al)?)\b", "5", "Thoracolumbar region"),
    (r"\b(?:thoracic|torakal|dorsal)\b", "4", "Thoracic region"),
    (r"\b(?:lumbosacral|lumbosakral|l5[-\s]*s1)\b", "7", "Lumbosacral region"),
    (r"\b(?:lumbar|lumbal)\b", "6", "Lumbar region"),
    (r"\b(?:sacrococcygeal|sacral|sakral|sacrum|sakrum|coccyx|koksigeal)\b", "8", "Sacral and sacrococcygeal region"),
]


def apply_dorsopathy_site_code(code: str, diag_text: str) -> Optional[Tuple[str, str]]:
    """Apply WHO ICD-10 'See site code before M40' (5th digit 0-8) for M40-M49, M53-M54."""
    norm = re.sub(r"[†*+]", "", (code or "").strip().upper())
    if not re.fullmatch(r"M(?:4[0-9]|5[34])\.[0-9]", norm):
        return None
    low = (diag_text or "").lower()
    if not low:
        return None
    # Low back pain (M54.5) is anatomically lumbar/lumbosacral/sacral only (never cervical/thoracic from another poli).
    allowed_digits = {"6", "7", "8"} if norm == "M54.5" else None
    for pat, digit, label in _DORSOPATHY_SITE_RULES:
        if allowed_digits is not None and digit not in allowed_digits:
            continue
        if re.search(pat, low):
            return f"{norm}{digit}", label
    return None


def _resolve_tb_im_subcode(combined_low: str, cur_code: str) -> Optional[Tuple[str, str]]:
    """Apply Pemicu A/B for TB using clinical + lab/SITB evidence (TCM/BTA/relaps)."""
    if not (
        cur_code.startswith(("A15", "A16"))
        or re.search(r"\b(?:tb\s*paru|tuberkulosis|tuberculosis|mtb)\b", combined_low)
    ):
        return None
    if re.search(r"\b(?:laten|latent)\b", combined_low):
        return "A16.80", "Latent baccili tuberculosis infection"
    is_prev_treated = bool(
        re.search(
            r"\b(?:relaps|relapse|kambuh|gagal\s*oat|putus\s*berobat|drop\s*out|previously\s*treated|retreatment|kat(?:egori)?\s*2)\b",
            combined_low,
        )
    )
    has_tcm = bool(re.search(r"\b(?:tcm|genexpert|xpert|biomolekul|molecular|mtb\s*detected|pcr\s*tb)\b", combined_low))
    has_bta_pos = bool(re.search(r"\b(?:bta\s*(?:\+|positif|pos)|sputum\s*(?:positif|\+)|sps\s*\+)\b", combined_low))
    has_bta_neg = bool(re.search(r"\b(?:bta\s*(?:-|negatif|neg)|klinis)\b", combined_low))
    if is_prev_treated and has_tcm:
        return "A15.12", "Tuberculosis of lung, with previously treated confirmed by biomoleculer examination"
    if is_prev_treated and has_bta_pos:
        return "A15.00", "Tuberculosis of lung, with previously treated confirmation sputum microscopy with or without culture"
    if has_tcm:
        return "A15.11", "Tuberculosis of lung, confirmed by biomoleculer examination"
    if is_prev_treated and (has_bta_neg or cur_code.startswith("A16")):
        return "A16.20", "Tuberculosis of lung, with previously treated without confirmation bacteriology or histologically"
    if is_prev_treated:
        return "A15.00", "Tuberculosis of lung, with previously treated confirmation sputum microscopy with or without culture"
    return None


def _resolve_h90_im_subcode(combined_low: str, cur_code: str) -> Optional[Tuple[str, str]]:
    """Map H90.0/1/3/4/6/7 + severity (ringan/mild, sedang/berat/mod-sev, sangat berat/profound) to 5-char IM subcode."""
    parent_map = {
        "H90.0": {
            "mild": ("H90.01", "Conductive hearing loss, bilateral, mild"),
            "modsev": ("H90.00", "Conductive hearing loss, bilateral, moderate-severe"),
        },
        "H90.1": {
            "mild": ("H90.10", "Conduct hearing loss, unilateral with unrestricted hearing on the contralateral side, mild"),
            "modsev": ("H90.11", "Conduct hearing loss, unilateral with unrestricted hearing on the contralateral side, mod-sev"),
        },
        "H90.3": {
            "mild": ("H90.30", "Sensorineural hearing loss, bilateral, mild"),
            "modsev": ("H90.31", "Sensorineural hearing loss, bilateral, mod-sev"),
            "profound": ("H90.32", "Sensorineural hearing loss, bilateral, profound"),
        },
        "H90.4": {
            "mild": ("H90.40", "Sensorineural hear loss unilat unrestricted hearing contralateral side, mild"),
            "modsev": ("H90.41", "Sensorineural hear loss unilat unrestricted hearing contralateral side, mod- sev"),
            "profound": ("H90.42", "Sensorineural hear loss unilat unrestricted hearing contralateral side, profound"),
        },
        "H90.6": {
            "mild": ("H90.60", "Mixed conductive and sensorineural hearing loss, bilateral, mild"),
            "modsev": ("H90.61", "Mixed conductive and sensorineural hearing loss, bilateral, mod-sev"),
            "profound": ("H90.62", "Mixed conductive and sensorineural hearing loss, bilateral, profound"),
        },
        "H90.7": {
            "mild": ("H90.70", "Mix conductive and sensorineural hearing loss, unilateral unrestricted hearing on the contralateral side, mild"),
            "modsev": ("H90.71", "Mix conductive and sensorineural hearing loss, unilateral unrestricted hearing on the contralateral side, mod-sev"),
            "profound": ("H90.72", "Mix conductive and sensorineural hearing loss, unilateral unrestricted hearing on the contralateral side, profound"),
        },
    }
    base4 = cur_code[:5] if len(cur_code) >= 5 else cur_code
    table = parent_map.get(base4)
    if not table:
        return None
    if re.search(r"\b(?:profound|sangat\s+berat|tuli\s+total)\b", combined_low) and "profound" in table:
        return table["profound"]
    if re.search(r"\b(?:mod[\s\-]*sev|moderate[\s\-]*severe|moderate|severe|sedang[\s\-]*berat|sedang|berat)\b", combined_low):
        return table["modsev"]
    if re.search(r"\b(?:mild|ringan)\b", combined_low):
        return table["mild"]
    return None


def _resolve_stt_region_code(combined_low: str) -> Optional[Tuple[str, str]]:
    """Map Soft Tissue Tumor (STT) to D21.0-D21.6 if anatomical site is explicit, else D21.9."""
    if re.search(r"\b(?:kepala|wajah|face|head|leher|neck|colli|scalp|pipi|mandibula|maxilla)\b", combined_low):
        return "D21.0", "Connective and other soft tissue of head, face and neck"
    if re.search(r"\b(?:bahu|shoulder|lengan|arm|tangan|hand|wrist|jari|finger|brachii|antebrachii|manus|elbow|siku|axilla)\b", combined_low):
        return "D21.1", "Connective and other soft tissue of upper limb, including shoulder"
    if re.search(r"\b(?:paha|femur|femoral|betis|cruris|kaki|foot|pedis|tungkai|lutut|genu|knee|gluteus|bokong|hip|lower\s*limb|ankle)\b", combined_low):
        return "D21.2", "Connective and other soft tissue of lower limb, including hip"
    if re.search(r"\b(?:dada|thorax|thorak|chest|pektoral|scapula|punggung\s*atas)\b", combined_low):
        return "D21.3", "Connective and other soft tissue of thorax"
    if re.search(r"\b(?:perut|abdomen|abdominal|umbilik)\b", combined_low):
        return "D21.4", "Connective and other soft tissue of abdomen"
    if re.search(r"\b(?:pelvis|panggul|inguinal|perineum)\b", combined_low):
        return "D21.5", "Connective and other soft tissue of pelvis"
    return None


def _has_positive_hnp_radiculopathy(diag_text: str, clinical_context: str = "") -> bool:
    """True only when doctor explicitly writes radiculopathy/sciatica/ischialgia (non-negated) in Diagnosa."""
    diag_norm = normalize_clinical_diagnosis_text(
        (diag_text or "").strip(),
        include_dental_expand=True,
    ).lower()
    # Strip negated findings like "radiculopathy (-)", "tanpa radikulopati"
    diag_norm = re.sub(
        r"\b(?:radikulopati|radiculopathy|sciatica|ischialgia)\s*(?:\(\s*-\s*\)|-(?=\s|$|,|;|\|))",
        " ",
        diag_norm,
    )
    diag_norm = re.sub(
        r"\b(?:tanpa|tidak|bukan|non|no|without|negatif)\s+(?:ada\s+)?(?:radikulopati|radiculopathy|sciatica|ischialgia)\b",
        " ",
        diag_norm,
    )
    return bool(
        re.search(
            r"\b(?:radikulopati|radiculopathy|sciatica|ischialgia)\b",
            diag_norm,
        )
    )


_ECHO_HINT_RE = re.compile(
    r"\b(?:echo|ekokardiografi|echocardiograph\w*|lvef|ejection\s+fraction|tapse|rwma|"
    r"adhf|chf|hf|cardiomegali|kardiomegali|disfungsi\s+diastolik|dd\s*gr|"
    r"(?:mr|tr|ar|ms)\s+(?:mild|mod|sev))\b|\bef\s*[:=]?\s*(?:>\s*)?\d{1,2}(?:[.,]\d+)?\s*%",
    re.IGNORECASE,
)
_ECHO_EF_GT50_RE = re.compile(
    r"\b(?:lvef|ejection\s+fraction|ef)\b\s*[:=]?\s*>\s*50(?:\s*%)?\b",
    re.IGNORECASE,
)
_ECHO_EF_NUM_RE = re.compile(
    r"\b(?:lvef|ejection\s+fraction|ef)\b\s*(?:ev\s*)?[:=]?\s*(\d{1,2}(?:[.,]\d+)?)\s*(?:-\s*\d{1,2}(?:[.,]\d+)?)?\s*%?",
    re.IGNORECASE,
)
_HF_CHF_ADHF_RE = re.compile(
    r"\b(?:adhf|chf|hf|hfpef|hfref|hfmref|heart\s+failure|congestive\s+heart\s+failure|"
    r"acute\s+decompensated\s+heart\s+failure|gagal\s+jantung|dekompensasi\s+kordis|decompensatio\s+cordis)\b",
    re.IGNORECASE,
)


def _parse_echo_ef_from_text(text: str, require_echo_hint: bool = False) -> Optional[float]:
    s = str(text or "").strip()
    if not s:
        return None
    if require_echo_hint and not _ECHO_HINT_RE.search(s):
        return None
    last_val: Optional[float] = None
    for m in _ECHO_EF_NUM_RE.finditer(s):
        try:
            v = float(m.group(1).replace(",", "."))
        except ValueError:
            continue
        if 5.0 <= v <= 99.0:
            last_val = v
    if last_val is not None:
        return last_val
    if _ECHO_EF_GT50_RE.search(s):
        return 51.0
    return None


def extract_echo_ef_value(
    meta: Optional[Dict[str, Any]] = None,
    clinical_context: str = "",
) -> Optional[float]:
    """Extract Echo Ejection Fraction (EF/LVEF %) from Echo column, Hasil Penunjang, or Obyektif (O)."""
    if isinstance(meta, dict):
        penunjang = meta.get("penunjang_info")
        if isinstance(penunjang, dict):
            ef_col = _parse_echo_ef_from_text(str(penunjang.get("echo") or ""), require_echo_hint=False)
            if ef_col is not None:
                return ef_col
            ringkasan = str(penunjang.get("ringkasan_hasil") or "")
            if ringkasan:
                m_echo_line = re.search(r"\[echo\][^\n|\[]*", ringkasan, re.IGNORECASE)
                if m_echo_line:
                    ef_ring = _parse_echo_ef_from_text(m_echo_line.group(0), require_echo_hint=False)
                    if ef_ring is not None:
                        return ef_ring
    ctx = clinical_context or (extract_supporting_clinical_text(meta) if isinstance(meta, dict) else "")
    if ctx:
        m_echo_tag = re.search(r"\[echo\][^\n|\[]*", ctx, re.IGNORECASE)
        if m_echo_tag:
            ef_tag = _parse_echo_ef_from_text(m_echo_tag.group(0), require_echo_hint=False)
            if ef_tag is not None:
                return ef_tag
        return _parse_echo_ef_from_text(ctx, require_echo_hint=True)
    return None


def is_hf_chf_adhf_diagnosa(diag_text: str) -> bool:
    """True when a single diagnosis item represents HF, CHF, or ADHF (never DHF or bare HHD)."""
    s = str(diag_text or "").strip()
    if not s or ";" in s:
        return False
    return bool(_HF_CHF_ADHF_RE.search(s))


_PPOK_DIAG_RE = re.compile(
    r"\b(?:ppok|copd|penyakit\s+paru\s+obstruktif\s+kronik|chronic\s+obstructive\s+pulmonary(?:\s+disease)?)\b",
    re.IGNORECASE,
)
_SPIRO_EVIDENCE_RE = re.compile(
    r"\b(?:spirometri|spirometry|fev1|vep1|fvc|kvp|89\.37)\b",
    re.IGNORECASE,
)
_SPIRO_NEGATION_RE = re.compile(
    r"\b(?:tidak\s+ada|belum\s+ada|blm\s+ada|tanpa|no|negatif|neg|tidak\s+dilakukan|belum\s+dilakukan)\s+(?:hasil\s+)?(?:spirometri|spirometry)\b",
    re.IGNORECASE,
)


def is_ppok_diagnosa(diag_text: str) -> bool:
    """True when a diagnosis item represents PPOK / COPD."""
    s = str(diag_text or "").strip()
    if not s:
        return False
    return bool(_PPOK_DIAG_RE.search(s))


_SPIRO_MONTH_MAP: Dict[str, int] = {
    "jan": 1, "januari": 1, "january": 1,
    "feb": 2, "februari": 2, "february": 2, "peb": 2,
    "mar": 3, "mrt": 3, "maret": 3, "march": 3,
    "apr": 4, "april": 4,
    "mei": 5, "may": 5,
    "jun": 6, "juni": 6, "june": 6,
    "jul": 7, "juli": 7, "july": 7,
    "agu": 8, "agust": 8, "agustus": 8, "ags": 8, "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "okt": 10, "oktober": 10, "oct": 10, "october": 10,
    "nov": 11, "nop": 11, "november": 11,
    "des": 12, "desember": 12, "dec": 12, "december": 12,
}


def _parse_ym_from_spiro_text(txt: str, ref_year: int, ref_month: int) -> List[Tuple[int, int]]:
    """Extract all (year, month) dates from spirometri text."""
    s = str(txt or "").strip()
    if not s:
        return []
    out: List[Tuple[int, int]] = []
    # 1. Numeric dd/mm/yyyy or dd/mm/yy or yyyy-mm-dd
    for m in re.finditer(r"\b(\d{4})[-/](\d{1,2})(?:[-/]\d{1,2})?\b", s):
        y, mo = int(m.group(1)), int(m.group(2))
        if 1990 <= y <= 2099 and 1 <= mo <= 12:
            out.append((y, mo))
    for m in re.finditer(r"\b(\d{1,2})[-/](\d{1,2})[-/](\d{2,4})\b", s):
        mo, y_raw = int(m.group(2)), int(m.group(3))
        y = (2000 + y_raw) if y_raw < 100 else y_raw
        if 1990 <= y <= 2099 and 1 <= mo <= 12:
            out.append((y, mo))
    # 2. Month name + optional 2/4-digit year (e.g. 'BLN JULI 24', '29 jan', 'okt 26', 'april 2026')
    month_pat = "|".join(sorted(_SPIRO_MONTH_MAP.keys(), key=len, reverse=True))
    for m in re.finditer(
        rf"\b({month_pat})\b(?:\s*[-/,]?\s*(\d{{2,4}}))?",
        s,
        re.IGNORECASE,
    ):
        mo = _SPIRO_MONTH_MAP.get(m.group(1).lower())
        if not mo:
            continue
        yr_tok = m.group(2)
        if yr_tok:
            yv = int(yr_tok)
            if yv <= 31 and not (20 <= yv <= 39):
                # Likely a day number without year (e.g. 'jan 29')
                y = ref_year if mo <= ref_month else (ref_year - 1)
            else:
                y = (2000 + yv) if yv < 100 else yv
        else:
            y = ref_year if mo <= ref_month else (ref_year - 1)
        if 1990 <= y <= 2099:
            out.append((y, mo))
    return out


def _is_spiro_within_6_months(spiro_text: str, sep_date_iso: str = "") -> bool:
    """Return True if spiro has no parseable date OR latest performed spiro <= sep_ym is < 6 months old (by month)."""
    s = str(spiro_text or "").strip()
    if not s or _SPIRO_NEGATION_RE.search(s):
        return False
    m_sep = re.match(r"^(\d{4})-(\d{2})", str(sep_date_iso or "").strip())
    if not m_sep:
        return True
    sep_y, sep_m = int(m_sep.group(1)), int(m_sep.group(2))
    dates = _parse_ym_from_spiro_text(s, ref_year=sep_y, ref_month=sep_m)
    if not dates:
        return True
    past_or_current = [(y, m) for (y, m) in dates if (y * 12 + m) <= (sep_y * 12 + sep_m)]
    if not past_or_current:
        return False
    latest_y, latest_m = max(past_or_current, key=lambda ym: ym[0] * 12 + ym[1])
    diff_months = (sep_y - latest_y) * 12 + (sep_m - latest_m)
    return 0 <= diff_months < 6


def _extract_spiro_header_snippet(text: str) -> str:
    """Extract clean Spirometri date/month snippet (e.g. 'BLN JULI 24 - JAN 25 - juli 25 - mrt 26') from clinical text."""
    s = str(text or "").strip()
    if not s:
        return ""
    m = re.search(
        r"\b(?:spirometri|spirometry|spiro)\b\s*[:\-]?\s*([^\r\n|;]+)",
        s,
        re.IGNORECASE,
    )
    if not m:
        return ""
    tail = m.group(1).strip()
    # Stop before VC/FVC/FEV1/Kes/Tanda Vital metrics so only the date/month sequence remains
    tail = re.split(r"(?:\b|(?<=\d))(?:vc|fvc|fev1|vep1|kvp|svc|kes|kesan|tanda\s+vital)\b\s*[:\-]?", tail, maxsplit=1, flags=re.IGNORECASE)[0].strip(" :;-")
    return tail[:120] if tail else ""


def _resolve_sep_date_iso(meta: Optional[Dict[str, Any]] = None, sep_date_iso: str = "") -> str:
    if sep_date_iso and re.match(r"^\d{4}-\d{2}", sep_date_iso):
        return sep_date_iso
    if isinstance(meta, dict):
        for k in ("tgl_sep", "tanggal_sep", "tgl_sep_pdf", "periode"):
            iso = _to_iso_date(str(meta.get(k) or ""))
            if iso:
                return iso
    return ""


def _text_has_spiro(txt: str) -> bool:
    s = str(txt or "").strip()
    if not s:
        return False
    cleaned = _SPIRO_NEGATION_RE.sub(" ", s)
    return bool(_SPIRO_EVIDENCE_RE.search(cleaned))


def has_spirometri_evidence(
    meta: Optional[Dict[str, Any]] = None,
    clinical_context: str = "",
    diag_text: str = "",
    tindakan_rows: Optional[List[Dict[str, Any]]] = None,
    sep_date_iso: str = "",
) -> bool:
    """Check whether patient has valid Spirometri evidence within < 6 calendar months of Tgl SEP."""
    eff_sep_iso = _resolve_sep_date_iso(meta=meta, sep_date_iso=sep_date_iso)
    # 1. Spirometry procedure performed on this visit -> always valid (0 months)
    for tr in tindakan_rows or []:
        if isinstance(tr, dict):
            if _text_has_spiro(str(tr.get("tindakan") or "")) or "89.37" in str(tr.get("icd9") or ""):
                return True
    if isinstance(meta, dict):
        if _text_has_spiro(str(meta.get("tindakan_pdf") or "")):
            return True
        for rit in meta.get("rincian_items") or []:
            if isinstance(rit, dict) and _text_has_spiro(str(rit.get("nama_item") or "")):
                return True
        for pm in ([meta.get("pengkajian_medis")] + list(meta.get("pengkajian_medis_list") or [])):
            if isinstance(pm, dict) and _text_has_spiro(str(pm.get("tindakan") or "")):
                return True

    # 2. Check penunjang_info.spirometri or extracted spiro snippet against < 6 months rule
    disp = extract_spiro_display(meta=meta, clinical_context=clinical_context, tindakan_rows=tindakan_rows)
    if disp:
        return _is_spiro_within_6_months(disp, sep_date_iso=eff_sep_iso)
    if _text_has_spiro(diag_text):
        return _is_spiro_within_6_months(diag_text, sep_date_iso=eff_sep_iso)
    return False


_IGNORED_PENUNJANG_VALS = {
    "",
    "-",
    "--",
    "0",
    "none",
    "null",
    "nan",
    "n/a",
    "na",
    "tidak",
    "tidak ada",
    "belum",
    "belum ada",
    "kosong",
    "tidak terlampir",
    "tidak ditemukan",
}

_SITB_TEXT_RE = re.compile(
    r"\b(?:(?:no\.?|nomor|nomer)\s*[;:]?\s*(?:reg(?:ister)?\.?\s*)?)?(?:sitb|stib)\s*[:;=]?\s*;?\s*([A-Z0-9][A-Z0-9./-]{5,})",
    re.IGNORECASE,
)
_TONO_TIO_PAIR_RE = re.compile(
    r"\btio\s*od\s*[:=]?\s*(\d{1,3}(?:[.,]\d+)?)\s*(?:mmhg)?[\s,;/-]*(?:tio\s*)?os\s*[:=]?\s*(\d{1,3}(?:[.,]\d+)?)",
    re.IGNORECASE,
)
_TONO_TIO_SINGLE_RE = re.compile(
    r"(?<!target\s)\btio\s*(?:ods|od|os)?\s*(?:[:=]\s*|\s+)(\d{1,3}(?:[.,]\d+)?(?:\s*/\s*\d{1,3}(?:[.,]\d+)?)?)",
    re.IGNORECASE,
)
_TONO_WORD_RE = re.compile(
    r"\btono(?:metr[iy])?(?:\s+(?:nct|ods|od|os))*\s*(?:[:=]\s*|\s+|(?=\d))(\d{1,3}(?:[.,]\d+)?(?:\s*/\s*\d{1,3}(?:[.,]\d+)?)?)",
    re.IGNORECASE,
)
_ROUTINE_EYE_EXAM_RE = re.compile(
    r"\b(?:refraksi|refraction|slit\s*lamp|limited\s+eye\s+exam|comprehensive\s+eye\s+exam|"
    r"eye\s+examination|pemeriksaan\s+mata)\b",
    re.IGNORECASE,
)
_TONO_PROC_RE = re.compile(r"\b(?:tonometr[iy]|tio)\b", re.IGNORECASE)
_ACTIVE_TB_DIAG_RE = re.compile(
    r"\b(?:tb\s*paru|tuberkulosis|tuberculosa|tuberculosis|pleuritis\s*tb|spondilitis\s*tb|"
    r"limfadenitis\s*tb|meningitis\s*tb|tb\s*milier|tb\s*kulit|soft\s*tissue\s*tb|tbc)\b",
    re.IGNORECASE,
)


def _clean_sitb_str(raw_val: Any) -> str:
    txt = str(raw_val or "").strip()
    if not txt:
        return ""
    low = re.sub(r"\s+", " ", txt.lower()).strip()
    if low in _IGNORED_PENUNJANG_VALS:
        return ""
    if any(neg in low for neg in ("tidak ada", "belum ada", "tidak terlampir", "tanpa sitb")):
        return ""
    return txt


def extract_sitb_from_meta(meta: Optional[Dict[str, Any]] = None) -> str:
    """Resolve patient SITB number from matched_no_sitb, no_sitb, penunjang_info.sitb, or SOAP text."""
    if not isinstance(meta, dict):
        return ""
    penunjang = meta.get("penunjang_info") if isinstance(meta.get("penunjang_info"), dict) else {}
    for cand in (meta.get("matched_no_sitb"), meta.get("no_sitb"), penunjang.get("sitb")):
        cleaned = _clean_sitb_str(cand)
        if cleaned:
            return cleaned

    text_sources: List[str] = []
    if penunjang.get("ringkasan_hasil"):
        text_sources.append(str(penunjang.get("ringkasan_hasil")))
    for key in ("subyektif_s", "rencana_terapi_p", "instruksi_i"):
        if meta.get(key):
            text_sources.append(str(meta.get(key)))
    pm_single = meta.get("pengkajian_medis")
    if isinstance(pm_single, dict):
        for key in ("subyektif_s", "rencana_terapi_p", "instruksi_i"):
            if pm_single.get(key):
                text_sources.append(str(pm_single.get(key)))
    for pm in meta.get("pengkajian_medis_list") or []:
        if isinstance(pm, dict):
            for key in ("subyektif_s", "rencana_terapi_p", "instruksi_i"):
                if pm.get(key):
                    text_sources.append(str(pm.get(key)))
    for txt in text_sources:
        m = _SITB_TEXT_RE.search(txt)
        if m:
            cleaned = _clean_sitb_str(m.group(1))
            if cleaned and re.search(r"\d", cleaned):
                return cleaned
    return ""


def extract_echo_display(meta: Optional[Dict[str, Any]] = None) -> str:
    """Return clean Echo result string for Excel export when present."""
    if not isinstance(meta, dict):
        return ""
    penunjang = meta.get("penunjang_info") if isinstance(meta.get("penunjang_info"), dict) else {}
    direct = str(penunjang.get("echo") or "").strip()
    if direct and direct.lower() not in {"-", "--", "none", "null", "nan", "n/a", "na"}:
        return direct
    ringkasan = str(penunjang.get("ringkasan_hasil") or "")
    if ringkasan:
        m_echo = re.search(r"\[echo\]\s*([^\n|\[]+)", ringkasan, re.IGNORECASE)
        if m_echo:
            val = m_echo.group(1).strip()
            if val and val.lower() not in {"-", "--", "none", "null", "nan", "n/a", "na"}:
                return val
    return ""


def extract_spiro_display(
    meta: Optional[Dict[str, Any]] = None,
    clinical_context: str = "",
    tindakan_rows: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """Return clean Spirometri result string for Excel export when present."""
    if isinstance(meta, dict):
        penunjang = meta.get("penunjang_info") if isinstance(meta.get("penunjang_info"), dict) else {}
        direct = str(penunjang.get("spirometri") or "").strip()
        if direct and direct.lower() not in {"-", "--", "none", "null", "nan", "n/a", "na"}:
            return direct
        ringkasan = str(penunjang.get("ringkasan_hasil") or "")
        if ringkasan:
            m_spiro = re.search(r"\[spirometri\]\s*([^\n|\[]+)", ringkasan, re.IGNORECASE)
            if m_spiro:
                val = m_spiro.group(1).strip()
                if val and val.lower() not in {"-", "--", "none", "null", "nan", "n/a", "na"}:
                    return val
    for tr in tindakan_rows or []:
        if isinstance(tr, dict):
            t_name = str(tr.get("tindakan") or "").strip()
            if t_name and (re.search(r"\b(?:spirometri|spirometry)\b", t_name, re.I) or "89.37" in str(tr.get("icd9") or "")):
                return t_name
    ctx = clinical_context or (extract_supporting_clinical_text(meta) if isinstance(meta, dict) else "")
    if ctx:
        for seg in re.split(r"[\r\n|]+", ctx):
            seg_s = seg.strip()
            if seg_s and re.search(r"\b(?:spirometri|spirometry|spiro)\b", seg_s, re.I):
                if not _SPIRO_NEGATION_RE.search(seg_s):
                    snip = _extract_spiro_header_snippet(seg_s)
                    if snip:
                        return snip
    return ""


def _parse_tono_numbers(raw_val: str) -> List[float]:
    """Parse intraocular pressure numbers in valid physiological range (1..90 mmHg)."""
    s = str(raw_val or "").strip()
    if not s:
        return []
    nums: List[float] = []
    for tok in re.findall(r"\d+(?:[.,]\d+)?", s):
        try:
            v = float(tok.replace(",", "."))
        except ValueError:
            continue
        if 1.0 <= v <= 90.0:
            nums.append(v)
    return nums


def _extract_tonometri_from_text(text: str) -> Tuple[str, Optional[float]]:
    s = str(text or "").strip()
    if not s:
        return "", None
    m_pair = _TONO_TIO_PAIR_RE.search(s)
    if m_pair:
        disp = f"{m_pair.group(1).strip()}/{m_pair.group(2).strip()}"
        nums = _parse_tono_numbers(disp)
        return disp, (max(nums) if nums else None)
    for pat in (_TONO_WORD_RE, _TONO_TIO_SINGLE_RE):
        m = pat.search(s)
        if m:
            disp = re.sub(r"\s+", "", m.group(1).strip())
            nums = _parse_tono_numbers(disp)
            return disp, (max(nums) if nums else None)
    return "", None


def extract_tonometri_info(
    meta: Optional[Dict[str, Any]] = None,
    clinical_context: str = "",
) -> Tuple[str, Optional[float]]:
    """Extract (display_value, max_valid_iop) from Tonometri column or Obyektif (O)."""
    if isinstance(meta, dict):
        penunjang = meta.get("penunjang_info") if isinstance(meta.get("penunjang_info"), dict) else {}
        direct = str(penunjang.get("tonometri") or meta.get("tonometri") or "").strip()
        if direct and direct.lower() not in {"-", "--", "none", "null", "nan", "n/a", "na"}:
            nums = _parse_tono_numbers(direct)
            return direct, (max(nums) if nums else None)

        o_sources: List[str] = []
        if meta.get("obyektif_o"):
            o_sources.append(str(meta.get("obyektif_o")))
        pm_single = meta.get("pengkajian_medis")
        if isinstance(pm_single, dict) and pm_single.get("obyektif_o"):
            o_sources.append(str(pm_single.get("obyektif_o")))
        for pm in meta.get("pengkajian_medis_list") or []:
            if isinstance(pm, dict) and pm.get("obyektif_o"):
                o_sources.append(str(pm.get("obyektif_o")))
        if penunjang.get("ringkasan_hasil"):
            o_sources.append(str(penunjang.get("ringkasan_hasil")))
        for src in o_sources:
            disp, max_v = _extract_tonometri_from_text(src)
            if disp:
                return disp, max_v

    if clinical_context:
        return _extract_tonometri_from_text(clinical_context)
    return "", None


def apply_tonometri_gt20_icd9_rule(
    tindakan_rows: List[Dict[str, Any]],
    default_poli: str = "-",
) -> List[Dict[str, Any]]:
    """When Tonometri > 20 (even one eye, e.g. 21/15), enforce ICD-9 95.01 ; 89.11 while keeping surgeries intact."""
    eye_poli = default_poli or "-"
    for r in tindakan_rows:
        p = str(r.get("poli") or "").strip()
        if p and any(kw in p.lower() for kw in ("mata", "eye", "oftal")):
            eye_poli = p
            break

    updated: List[Dict[str, Any]] = []
    has_9501 = False
    has_8911 = False
    for row in tindakan_rows:
        tr = dict(row)
        if tr.get("sumber") == "manual":
            c_m = str(tr.get("icd9") or "").strip()
            if c_m == "95.01":
                has_9501 = True
            elif c_m == "89.11":
                has_8911 = True
            updated.append(tr)
            continue

        t_low = str(tr.get("tindakan") or "").lower()
        c_cur = str(tr.get("icd9") or "").strip()
        is_special_eye_diag = bool(re.search(r"\b(?:oct|optical\s+computed\s+tomography|biometri)\b", t_low))
        if _TONO_PROC_RE.search(t_low) or c_cur == "89.11":
            tr["icd9"] = "89.11"
            tr["deskripsi_icd9"] = "Tonometry"
            tr["icd9_replaced_by_db"] = False
            tr["icd9_ai_awal"] = ""
            has_8911 = True
        elif (c_cur in {"95.01", "95.02", "95.09"} and not is_special_eye_diag) or (
            _ROUTINE_EYE_EXAM_RE.search(t_low) and not is_special_eye_diag
        ):
            tr["icd9"] = "95.01"
            tr["deskripsi_icd9"] = "Limited eye examination"
            tr["icd9_replaced_by_db"] = False
            tr["icd9_ai_awal"] = ""
            has_9501 = True
        updated.append(tr)

    if not has_9501:
        updated.append({
            "poli": eye_poli,
            "tindakan": "Limited eye examination",
            "icd9": "95.01",
            "deskripsi_icd9": "Limited eye examination",
            "sumber": "aturan_tonometri",
        })
    if not has_8911:
        updated.append({
            "poli": eye_poli,
            "tindakan": "Pemeriksaan Tonometri (Mata)",
            "icd9": "89.11",
            "deskripsi_icd9": "Tonometry",
            "sumber": "aturan_tonometri",
        })

    # Place 95.01 directly before 89.11 so exported ICD-9 renders cleanly as "95.01 ; 89.11".
    rows_9501 = [r for r in updated if str(r.get("icd9") or "").strip() == "95.01"]
    rows_8911 = [r for r in updated if str(r.get("icd9") or "").strip() == "89.11"]
    rows_other = [r for r in updated if str(r.get("icd9") or "").strip() not in {"95.01", "89.11"}]
    return rows_9501 + rows_8911 + rows_other


def apply_tb_sitb_rule(
    diagnosa_rows: List[Dict[str, Any]],
    no_sitb: str,
    icd10_index: Optional[Dict[str, Any]] = None,
) -> bool:
    """Enforce TB SITB rule: with SITB keep/restore A15-A19; without SITB downgrade A15-A19 to Z03.0."""
    clean_sitb = _clean_sitb_str(no_sitb)
    exact_map = (icd10_index or {}).get("exact") or {}
    changed = False
    for dr in diagnosa_rows:
        if not isinstance(dr, dict) or dr.get("sumber") == "manual":
            continue
        raw_code = str(dr.get("icd10") or "").strip().upper()
        parts = [p.strip() for p in raw_code.split(",") if p.strip()]
        toks = re.findall(r"[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?", raw_code)
        cur_tok = toks[0] if toks else ""
        has_any_active_tb = any(re.match(r"^A1[5-9](?:\.|$)", t) for t in toks)
        is_single_code = len(parts) <= 1
        is_active_tb = bool(cur_tok and re.match(r"^A1[5-9](?:\.|$)", cur_tok)) if is_single_code else has_any_active_tb
        saved_tb = str(dr.get("tb_kode_asal") or "").strip().upper()
        saved_toks = re.findall(r"[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?", saved_tb)
        saved_first = saved_toks[0] if saved_toks else ""
        was_downgraded_tb = bool(
            ("Z03.0" in toks)
            and any(re.match(r"^A1[5-9](?:\.|$)", t) for t in saved_toks)
        )

        diag_s = str(dr.get("diagnosa") or "").strip()
        diag_l = re.sub(r"\s+", " ", diag_s.lower())
        is_confirmed_tb_z030 = bool(
            clean_sitb
            and is_single_code
            and cur_tok == "Z03.0"
            and not was_downgraded_tb
            and _ACTIVE_TB_DIAG_RE.search(diag_l)
            and not re.match(r"^\s*(?:susp(?:ek|ect)?\.?|obs(?:ervasi)?\.?)\b", diag_l)
            and not re.search(r"\b(?:sopt|sequell?(?:a|ae|e)?|bekas\s+tb|pasca\s+tb|post\s+tb|riwayat\s+tb)\b", diag_l)
        )

        if not (is_active_tb or was_downgraded_tb or is_confirmed_tb_z030):
            continue

        if clean_sitb:
            dr["no_sitb"] = clean_sitb
            dr["tb_sitb_status"] = "TERDAFTAR_SITB"
            if was_downgraded_tb:
                ref_tb = exact_map.get(saved_first) if exact_map else None
                dr["icd10"] = saved_tb
                if ref_tb and ref_tb.get("deskripsi") and "," not in saved_tb:
                    dr["deskripsi_icd10"] = ref_tb["deskripsi"]
                dr["icd10_db_is_im"] = False
                dr["icd10_replaced_by_db"] = bool(dr.get("icd10_ai_awal") and dr.get("icd10_ai_awal") != saved_tb)
                changed = True
            elif is_confirmed_tb_z030:
                sugg_tb = suggest_icd10_for_text(diag_s, use_ref_fallback=False)
                tb_hit = next(
                    (s for s in sugg_tb if re.match(r"^A1[5-9](?:\.|$)", str(s.get("kode") or "").upper())),
                    None,
                )
                target_tb = (
                    str(tb_hit["kode"]).strip().upper()
                    if tb_hit
                    else ("A16.2" if "klinis" in diag_l else "A15.0")
                )
                ref_tb = exact_map.get(target_tb) if exact_map else None
                dr["icd10"] = target_tb
                dr["deskripsi_icd10"] = (
                    (ref_tb or {}).get("deskripsi")
                    or (tb_hit or {}).get("deskripsi")
                    or "Tuberculosis of lung"
                )
                dr["icd10_db_is_im"] = False
                changed = True
        else:
            dr["no_sitb"] = ""
            dr["tb_sitb_status"] = "TANPA_SITB"
            if is_active_tb:
                if not saved_tb:
                    dr["tb_kode_asal"] = raw_code or cur_tok
                if not dr.get("icd10_ai_awal"):
                    dr["icd10_ai_awal"] = raw_code or cur_tok
                if is_single_code:
                    ref_z03 = exact_map.get("Z03.0") if exact_map else None
                    z03_desc = (ref_z03 or {}).get("deskripsi") or "Observation for suspected tuberculosis"
                    dr["icd10"] = "Z03.0"
                    dr["deskripsi_icd10"] = z03_desc
                    dr["icd10_valid_db"] = True
                    dr["icd10_db_status"] = "exact"
                    dr["icd10_db_kode"] = "Z03.0"
                    dr["icd10_db_deskripsi"] = z03_desc
                    dr["icd10_db_is_im"] = False
                    dr["icd10_replaced_by_db"] = True
                else:
                    new_parts: List[str] = []
                    for p in parts:
                        p_toks = re.findall(r"[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?", p)
                        if any(re.match(r"^A1[5-9](?:\.|$)", pt) for pt in p_toks):
                            if "Z03.0" not in new_parts:
                                new_parts.append("Z03.0")
                        elif p not in new_parts:
                            new_parts.append(p)
                    dr["icd10"] = ", ".join(new_parts)
                    dr["icd10_replaced_by_db"] = True
                changed = True
    return changed


def apply_clinical_im_decision_rules(
    code_str: str,
    diag_text: str,
    clinical_context: str = "",
    ref_index: Optional[Dict[str, Any]] = None,
    is_pediatric_or_rehab: bool = False,
) -> Optional[Tuple[str, str, bool]]:
    """
    Apply strict WHO Standard vs ICD-10 IM rules (Pemicu A-D & Standard fallback)
    using primary Diagnosa text + supporting clinical evidence (S/O/Penunjang/P).
    Returns (new_code, new_desc, is_im) or None if unchanged.
    """
    raw = re.sub(r"[†+*]+$", "", (code_str or "").strip().upper())
    if not diag_text and not raw:
        return None
    diag_low = normalize_clinical_diagnosis_text(diag_text or "", include_dental_expand=True).lower()
    if is_hf_chf_adhf_diagnosa(diag_text or ""):
        ef_val = extract_echo_ef_value(clinical_context=clinical_context)
        if ef_val is not None and ef_val > 50.0:
            if raw != "Z03.5":
                return "Z03.5", "Observation for other suspected cardiovascular diseases", False
            return None
    is_hnp_diag = bool(re.search(r"\b(?:hnp|hernia\s+nucleus\s+pulposus|herniated\s+disc)\b", diag_low))
    if (
        raw in {"M51.1", "M51.1† G55.1*", "M51.1† G55.1", "M51.1, G55.1"}
        and is_hnp_diag
        and not _has_positive_hnp_radiculopathy(diag_text or "")
    ):
        return "M51.2", "Other specified intervertebral disc displacement", False
    if raw == "R51" and not re.search(r"\bfacial\s+pain\b", diag_low):
        return "R51.0", "Headache, unspecified", True
    if "," in raw or "†" in (code_str or "") or "*" in (code_str or "") or "+" in (code_str or ""):
        return None

    # Strictly inspect ONLY the doctor's written diagnosis text (diag_low) for sites, depth, severity, and IM triggers.
    # Never search S/O/P clinical_context to invent anatomical sites or IM codes not written by the doctor!
    diag_only_low = diag_low

    # Dental Impaksi IM (K01.10-K01.18) ONLY when explicit tooth/FDI is written in Diagnosa; otherwise keep WHO K01.1
    if (
        raw.startswith("K01.1")
        or (
            re.search(r"\b(?:impaksi|impacted\s+t(?:ooth|eeth)|gigi\s+impaksi)\b", diag_only_low)
            and not re.search(r"\b(?:cerumen|serumen|ear|telinga|feces|fecal|faecal)\b", diag_only_low)
        )
    ):
        imp_hit = resolve_dental_impaksi_code(diag_text or "")
        if imp_hit and imp_hit[0] != raw:
            return imp_hit[0], imp_hit[1], True

    # Dental caries depth ONLY when explicitly written in Diagnosa
    if raw in {"K02", "K02.9"}:
        if re.search(r"\b(?:email|enamel|kme)\b", diag_only_low):
            return "K02.0", "Caries limited to enamel", False
        if re.search(r"\b(?:dentin|dentine|kmd)\b", diag_only_low):
            return "K02.1", "Caries of dentine", False
        if re.search(r"\b(?:sementum|cementum)\b", diag_only_low):
            return "K02.2", "Caries of cementum", False

    # DHF IM split ONLY when shock / without shock is explicitly written in Diagnosa; otherwise keep WHO standard A91
    if raw in {"A91", "A91.9"} or re.search(r"\b(?:dhf|dengue\s+h(?:a)?emorrhagic|dbd)\b", diag_only_low):
        if re.search(r"\b(?:tanpa|without|tidak|bukan|non)\s*[-]?\s*(?:syok|shock)\b", diag_only_low):
            if raw != "A91.1":
                return "A91.1", "Dengue hemorrhagic fever, without shock", True
            return None
        if re.search(r"\b(?:syok|shock|dss|renjatan)\b", diag_only_low):
            if raw != "A91.0":
                return "A91.0", "Dengue hemorrhagic fever, with shock", True
            return None
        return None

    # Bronkiektasis / BE: IM J47.0/J47.1 ONLY when eksaserbasi/stabil is written in Diagnosa; else WHO standard J47
    _neg_eks_pat = r"(?<!tanpa )(?<!tidak )(?<!without )(?<!bukan )"
    if raw in {"J47", "J47.0", "J47.1"}:
        if re.search(rf"{_neg_eks_pat}\b(?:eksaserbasi|exacerbation|akut|acute)\b", diag_only_low):
            if raw != "J47.1":
                return "J47.1", "Bronchiectasis with exacerbation", True
        elif re.search(r"\b(?:stabil|stable|terkontrol)\b", diag_only_low):
            if raw != "J47.0":
                return "J47.0", "Stable bronchiectasis", True

    # PPOK / COPD: ACOS (J44.90 IM), acute exacerbation (J44.1), acute lower resp infection (J44.0) ONLY from Diagnosa
    if raw in {"J44", "J44.9"}:
        if re.search(r"\b(?:acos|asthma[\s-]+copd\s+overlap|overlap\s+asma)\b", diag_only_low):
            return "J44.90", "Asthma COPD overlap syndrome (ACOS)", True
        if re.search(rf"{_neg_eks_pat}\b(?:eksaserbasi|exacerbation|akut|ae)\b", diag_only_low):
            return "J44.1", "Chronic obstructive pulmonary disease with acute exacerbation, unspecified", False
        if re.search(r"\b(?:pneumonia|infeksi\s+saluran\s+napas\s+bawah|lower\s+respiratory\s+infection)\b", diag_only_low):
            return "J44.0", "Chronic obstructive pulmonary disease with acute lower respiratory infection", False

    # TB (A15-A19) uses WHO ICD-10 Standard codes (selectable in INA-CBGs), not IM subcodes.
    if raw.startswith(("A15", "A16", "A17", "A18", "A19")):
        if len(raw) >= 6 and raw[3] == "." and _lookup_bundled_im_code(raw):
            return raw[:5], "", False
        return None

    # HNP myelopathy / radiculopathy (M51.0† G99.2* / M51.1† G55.1*): only when explicit in Diagnosa
    if raw in {"M51", "M51.0", "M51.1", "M51.2", "M51.9"}:
        if re.search(r"\b(?:mielopati|myelopathy)\b", diag_only_low):
            return "M51.0† G99.2*", "Lumbar and other intervertebral disc disorders with myelopathy", False
        if _has_positive_hnp_radiculopathy(diag_text or ""):
            return "M51.1† G55.1*", "Lumbar and other intervertebral disc disorders with radiculopathy", False

    # H90.* hearing loss IM splits ONLY when severity (mild/ringan/sedang/berat/profound) is written in Diagnosa
    h90_base = raw
    if h90_base == "H90.2":
        if re.search(r"\bbilateral\b", diag_only_low):
            h90_base = "H90.0"
        elif re.search(r"\bunilateral\b", diag_only_low):
            h90_base = "H90.1"
    elif h90_base == "H90.5":
        if re.search(r"\bbilateral\b", diag_only_low):
            h90_base = "H90.3"
        elif re.search(r"\bunilateral\b", diag_only_low):
            h90_base = "H90.4"
    h90_hit = _resolve_h90_im_subcode(diag_only_low, h90_base)
    if h90_hit and h90_hit[0] != raw:
        return h90_hit[0], h90_hit[1], True
    if h90_base != raw:
        h90_titles = {
            "H90.0": "Conductive hearing loss, bilateral",
            "H90.1": "Conductive hearing loss, unilateral with unrestricted hearing on the contralateral side",
            "H90.3": "Sensorineural hearing loss, bilateral",
            "H90.4": "Sensorineural hearing loss, unilateral with unrestricted hearing on the contralateral side",
        }
        return h90_base, h90_titles.get(h90_base, ""), False

    # STT (D21.9) site resolution ONLY when anatomical site is explicitly written in Diagnosa (never from S/O/P)
    if raw == "D21.9":
        stt_site = _resolve_stt_region_code(diag_only_low)
        if stt_site:
            return stt_site[0], stt_site[1], False

    # Pediatric / Tumbuh Kembang ASD (Autism Spectrum Disorder -> F84.0 unless cardiac/VSD/echo)
    if is_pediatric_or_rehab and re.search(r"\basd\b", diag_only_low) and not re.search(
        r"\b(?:vsd|ph|pfo|echo|ekokardiografi|atrial\s+septal|defek\s+septum|jantung|kardiolog)\b",
        diag_only_low,
    ):
        if raw != "F84.0" and not re.match(r"^Z03", raw):
            return "F84.0", "Childhood autism (Autism Spectrum Disorder)", False

    # Pediatric / Rehab Medik ID = Intellectual Disability (F71.1)
    if is_pediatric_or_rehab and (
        re.fullmatch(r"id", diag_only_low.strip())
        or re.search(
            r"\b(?:intellectual\s+disability|mental\s+retardation|retardasi\s+mental|disabilitas\s+intelektual)\b",
            diag_only_low,
        )
    ):
        if not re.match(r"^F7[0-9](?:\.[0-9])?$", raw) or raw in {"F79", "F79.9"}:
            return "F71.1", "Significant impairment of behaviour requiring attention or", False

    # Compression fracture of lumbar / thoracic vertebra (IM S32.00 / S22.00) ONLY when 'kompresi' is written in Diagnosa
    if raw in {"S32", "S32.0", "S32.09"} and re.search(r"\b(?:kompresi|compressi(?:on)?)\b", diag_only_low):
        return "S32.00", "Fracture of lumbar vertebra, compression type", True
    if raw in {"S22", "S22.0", "S22.09"} and re.search(r"\b(?:kompresi|compressi(?:on)?)\b", diag_only_low):
        return "S22.00", "Fracture of thoracic vertebra, compression type", True

    return None


def is_nonorganic_or_drug_insomnia(text: str) -> bool:
    """Return True when Insomnia is explicitly nonorganic/primary/psychogenic or drug/medication-induced (F51.0)."""
    low = re.sub(r"\s+", " ", (text or "").strip().lower())
    if not low or not re.search(r"\b(?:insomnia|hyposomnia|sleeplessness)\b", low):
        return False
    return bool(
        re.search(
            r"\b(?:non[\s-]*organi[ck]|primer|primary|psikogenik|psychogenic|emosional|emotional)\b"
            r"|\b(?:obat[\s-]*obatan|e\.?\s*c\.?\s*obat|akibat\s+obat|karena\s+obat|disebabkan\s+obat|"
            r"efek\s+(?:samping\s+)?obat|eso\s+obat|drug[\s-]*induced|medication[\s-]*induced|"
            r"due\s+to\s+(?:drug|drugs|medication|medicine|substance))\b",
            low,
        )
    )


def _suggest_icd10_single_segment(
    src: str,
    ref_by_code: Dict[str, str],
    extra_refs: Optional[List[Dict[str, Any]]] = None,
    clinical_context: str = "",
) -> List[Dict[str, str]]:
    """Suggest ICD-10 codes for a single diagnosis segment."""
    seg = (src or "").strip()
    if not seg or seg == "-":
        return []
    found: List[Dict[str, str]] = []
    seen_codes = set()

    # Separate dental abbreviations from 2-digit FDI tooth numbers first so 'KG26'/'GR36'
    # are never misread as ICD-10 codes and tooth anatomy can refine K01.1*.
    seg_dental_clean, fdi_teeth = split_dental_fdi_notation(seg)
    seg_for_lookup = normalize_clinical_diagnosis_text(seg, include_dental_expand=True) or seg_dental_clean or seg

    # 1. Explicit ICD-10 code already written in text (including dagger † / + and asterisk *)
    explicit_tokens: List[str] = []
    for m in re.finditer(r"\b([A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?(?:[†+*])?)(?![A-Z0-9])", seg_dental_clean.upper()):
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
        # Guard against unverified clinical shorthand (e.g. H12/H15 = hari ke-12/15 post-op/obgyn)
        # when written as bare 3-char code.
        if re.fullmatch(r"H[0-9]{2}", base_tok) and re.search(
            rf"\b(?:post|pod|pasca|hari|rawat|ranap)\b[^\n;]*\b{re.escape(base_tok)}\b",
            seg_dental_clean,
            re.IGNORECASE,
        ):
            continue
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

    # Strip non-obstetric leading "riwayat" or "post op" so e.g. "riwayat asfiksia" matches "asfiksia" (R09.0)
    # and "Post op TE" matches "TE" (J35.0), not personal history / postsurgical state (Z87.x / Z98.x).
    seg_low = seg_dental_clean.lower()
    if re.match(r"^\s*(?:riwayat|riw\.?|rwy\.?|rw\.?)\s+(.+)$", seg_low) and not re.search(
        r"\b(?:abortus|iufd|sc|sectio|caesar|kehamilan|partus|melahirkan|hamil|mola|ket)\b",
        seg_low,
    ):
        stripped_seg = re.sub(r"^\s*(?:riwayat|riw\.?|rwy\.?|rw\.?)\s+", "", seg_dental_clean, flags=re.IGNORECASE).strip()
        if stripped_seg and stripped_seg != "-":
            seg_dental_clean = stripped_seg
            seg_for_lookup = normalize_clinical_diagnosis_text(seg_dental_clean, include_dental_expand=True) or seg_dental_clean
    elif re.match(r"^\s*(?:kontrol\s+)?post[\s-]*(?:op(?:erasi)?|tindakan)\s+(.+)$", seg_low):
        stripped_seg = re.sub(
            r"^\s*(?:kontrol\s+)?post[\s-]*(?:op(?:erasi)?|tindakan)\s+", "", seg_dental_clean, flags=re.IGNORECASE
        ).strip()
        if stripped_seg and stripped_seg != "-":
            seg_dental_clean = stripped_seg
            seg_for_lookup = normalize_clinical_diagnosis_text(seg_dental_clean, include_dental_expand=True) or seg_dental_clean

    # 2. Dictionary clinical term matching (local Indonesian rules)
    low = seg_dental_clean.lower()
    is_leading_susp = bool(re.match(r"^\s*(?:susp(?:ek|ect)?\.?|obs(?:ervasi)?\.?)\b", low))
    is_hnp_suspected = is_leading_susp or bool(
        re.search(
            r"\b(?:susp(?:ek|ect)?\.?|obs(?:ervasi)?\.?)\s+(?:[^\s;,()]+\s+){0,2}(?:hnp|hernia)\b",
            low,
        )
    )

    # Prioritize etiologic HNP + radiculopathy/myelopathy even when words are non-contiguous
    # (e.g. "LBP radikulopati e.c HNP Lumbal" -> M51.1† G55.1*, "LBP e.c. HNP LUMBAL" -> M51.2),
    # but NEVER override confirmed LBP when HNP is merely suspected ("Low back pain e.c. suspek HNP").
    if not is_hnp_suspected and re.search(r"\b(?:hnp|hernia\s+nucleus\s+pulposus|herniated\s+disc)\b", low):
        if re.search(r"\b(?:mielopati|myelopathy)\b", low):
            hnp_code, hnp_desc = (
                "M51.0† G99.2*",
                "Lumbar and other intervertebral disc disorders with myelopathy (G99.2*)",
            )
        elif _has_positive_hnp_radiculopathy(low):
            hnp_code, hnp_desc = (
                "M51.1† G55.1*",
                "Lumbar and other intervertebral disc disorders with radiculopathy (G55.1*)",
            )
        else:
            hnp_code, hnp_desc = (
                "M51.2",
                "Other specified intervertebral disc displacement",
            )
        if hnp_code not in seen_codes:
            seen_codes.add(hnp_code)
            found.append({
                "kode": hnp_code,
                "deskripsi": ref_by_code.get(hnp_code.split("†")[0], hnp_desc),
                "sumber": "kamus_ai",
                "is_im": bool(_lookup_bundled_im_code(hnp_code.split("†")[0])),
            })

    # Insomnia rule (WHO Vol.3 default G47.0; F51.0 only when explicitly nonorganic/primary/psychogenic or drug-induced)
    if not is_leading_susp and re.search(r"\binsomnia\b", low):
        if is_nonorganic_or_drug_insomnia(low):
            ins_code, ins_desc = "F51.0", "Nonorganic insomnia"
        else:
            ins_code, ins_desc = "G47.0", "Disorders of initiating and maintaining sleep [insomnias]"
        if ins_code not in seen_codes:
            seen_codes.add(ins_code)
            found.append({
                "kode": ins_code,
                "deskripsi": ref_by_code.get(ins_code, ins_desc),
                "sumber": "kamus_ai",
                "is_im": bool(_lookup_bundled_im_code(ins_code)),
            })

    for keywords, code, desc in ICD10_RULES:
        if code in {"Z03.0", "Z03.8"} and not is_leading_susp:
            continue
        if code.startswith("M51") and is_hnp_suspected:
            continue
        if any(re.search(rf"\b{re.escape(kw)}\b", low) if len(kw) <= 4 else kw in low for kw in keywords):
            # Avoid appending generic standalone fallbacks when a more specific dagger/asterisk combination already matched
            if code == "E11.9" and any(c.startswith(("E10", "E11", "E12", "E13", "E14")) for c in seen_codes):
                continue
            if code == "A15.0" and any(c.startswith(("A17", "A18", "A19", "B90", "Z03.0")) for c in seen_codes):
                continue
            if code == "Z03.8" and "Z03.0" in seen_codes:
                continue
            if code == "H26.9" and any("H28" in c for c in seen_codes):
                continue
            if code == "G62.9" and any("G63" in c or c.startswith(("E10.4", "E11.4", "E14.4")) for c in seen_codes):
                continue
            if code in {"N18.9", "D64.9"} and any("†" in c or "*" in c for c in seen_codes):
                continue
            if code == "M19.9" and any(c.startswith("M17") for c in seen_codes):
                continue
            if code == "M54.5" and any(c.startswith("M51") for c in seen_codes):
                continue
            if code.startswith("M51") and any(c.startswith("M51") for c in seen_codes):
                continue
            if code == "M25.6" and re.search(r"\b(?:tmj|temporomandibular|tm\s+joint)\b", low):
                continue
            if code == "M79.1" and re.search(r"\b(?:epidemic|bornholm)\b", low):
                continue
            if code == "K02.9" and re.search(r"\d+\s*kg\b", low):
                continue
            if code not in seen_codes:
                seen_codes.add(code)
                found.append({
                    "kode": code,
                    "deskripsi": ref_by_code.get(code, desc),
                    "sumber": "kamus_ai",
                    "is_im": bool(_lookup_bundled_im_code(code)),
                })
                if is_leading_susp and code in {"Z03.0", "Z03.8"}:
                    break

    # 2a. Context-safe standalone hospital abbreviations ('DS' = Down Syndrome, 'PH' = Pulmonary Hypertension)
    if low.strip() == "ds" and "Q90.9" not in seen_codes:
        seen_codes.add("Q90.9")
        found.append({
            "kode": "Q90.9",
            "deskripsi": ref_by_code.get("Q90.9", "Down's syndrome, unspecified"),
            "sumber": "kamus_ai",
            "is_im": bool(_lookup_bundled_im_code("Q90.9")),
        })
    if (
        re.search(r"\bph\b(?!\s*[0-9])", low)
        and not re.match(r"^\s*(?:susp(?:ek|ect)?\.?|obs(?:ervasi)?\.?)\b", low)
        and "I27.0" not in seen_codes
    ):
        seen_codes.add("I27.0")
        found.append({
            "kode": "I27.0",
            "deskripsi": ref_by_code.get("I27.0", "Primary pulmonary hypertension"),
            "sumber": "kamus_ai",
            "is_im": bool(_lookup_bundled_im_code("I27.0")),
        })

    # 3. Fallback to imported PDF/CSV/JSON ICD-10 dictionary when no match yet for this segment
    if not found and extra_refs:
        for ref_hit in suggest_from_icd_refs(seg_for_lookup, extra_refs, limit=1):
            if ref_hit["kode"] not in seen_codes:
                seen_codes.add(ref_hit["kode"])
                found.append(ref_hit)

    # 4. Fallback to bundled WHO ICD-10 2010 Vol.3 -> Vol.1 engine (high-confidence exact/valid match only)
    if not found and not extra_refs and len(seg_for_lookup) >= 3:
        try:
            from app.services.icd10 import get_icd10_service

            who_res = get_icd10_service().suggest_code(seg_for_lookup)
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
                    "is_im": bool(who_res.get("is_im") or _lookup_bundled_im_code(kode_who)),
                })
        except Exception:
            pass

    # 5. Apply strict diagnosis-only IM rules & WHO dorsopathy site code (ONLY when site/IM trigger is written in seg)
    im_idx = build_icd10_ref_index(extra_refs) if extra_refs else None
    for item in found:
        im_rule_hit = apply_clinical_im_decision_rules(
            item.get("kode") or "",
            seg,
            clinical_context="",
            ref_index=im_idx,
        )
        if im_rule_hit:
            item["kode"] = im_rule_hit[0]
            if im_rule_hit[1]:
                item["deskripsi"] = im_rule_hit[1]
            item["is_im"] = bool(im_rule_hit[2] or _lookup_bundled_im_code(im_rule_hit[0]))
        site_hit = apply_dorsopathy_site_code(item.get("kode") or "", seg)
        if site_hit:
            item["kode"] = site_hit[0]
            if item.get("deskripsi") and site_hit[1] not in item["deskripsi"]:
                item["deskripsi"] = f"{item['deskripsi']} ({site_hit[1]})"

    return found


def suggest_icd10_for_text(
    text: str,
    extra_refs: Optional[List[Dict[str, Any]]] = None,
    use_ref_fallback: bool = True,
    clinical_context: str = "",
) -> List[Dict[str, str]]:
    """Extract explicit ICD-10 codes or suggest matching ICD-10 codes per diagnosis segment."""
    if not text or not text.strip():
        return []
    ref_by_code = build_icd10_ref_index(extra_refs)["by_code"] if extra_refs else {}
    pre_split = split_merged_diagnosa(text) or text
    segments = [s.strip() for s in re.split(r"\s*;\s*|\n+", pre_split.strip()) if s.strip()]
    if not segments:
        return []

    combined: List[Dict[str, str]] = []
    seen_codes = set()
    for seg in segments:
        for hit in _suggest_icd10_single_segment(
            seg,
            ref_by_code,
            extra_refs=extra_refs if use_ref_fallback else None,
            clinical_context=clinical_context,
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

    # 4. Fallback to bundled ICD-9-CM PDF SQLite engine (high-confidence match only)
    if not found and not extra_refs and len(src) >= 3:
        try:
            from app.services.icd9 import get_icd9_service

            res9 = get_icd9_service().suggest_code(src)
            alts = res9.get("alternatif") or []
            top_skor = float(alts[0].get("skor") or 0.0) if alts else 0.0
            conf = float((res9.get("ekstraksi") or {}).get("confidence") or 0.0)
            kode9 = (res9.get("kode_otomatis") or "").strip()
            ekst = res9.get("ekstraksi") or {}
            mods9 = ekst.get("modifiers") or []
            if (
                kode9
                and res9.get("status") == "VALID"
                and conf >= 0.8
                and top_skor >= 0.55
                and not (len(mods9) >= 2 and top_skor < 0.65)
                and kode9 not in seen_codes
            ):
                seen_codes.add(kode9)
                found.append({
                    "kode": kode9,
                    "deskripsi": res9.get("judul_kode") or "",
                    "sumber": "kamus_icd9_pdf",
                })
        except Exception:
            pass

    return found


def extract_supporting_clinical_text(meta: Dict[str, Any]) -> str:
    """Collect supporting clinical context (S, O, Hasil Penunjang, P/I); ignores ICD 10 Dokter & Diagnosa Awal SEP."""
    parts: List[str] = []
    ignored = {"-", "kosong", "tidak ada", "tidak terlampir"}

    def _push(v: Any) -> None:
        s = str(v or "").strip()
        if s and s.lower() not in ignored:
            parts.append(s)

    for key in ("subyektif_s", "obyektif_o", "rencana_terapi_p", "instruksi_i", "no_sitb"):
        _push(meta.get(key))
    pm_single = meta.get("pengkajian_medis")
    if isinstance(pm_single, dict):
        for key in ("subyektif_s", "obyektif_o", "rencana_terapi_p", "instruksi_i"):
            _push(pm_single.get(key))
    for pm in meta.get("pengkajian_medis_list") or []:
        if not isinstance(pm, dict):
            continue
        for key in ("subyektif_s", "obyektif_o", "rencana_terapi_p", "instruksi_i"):
            _push(pm.get(key))
    penunjang = meta.get("penunjang_info")
    if isinstance(penunjang, dict):
        echo_val = str(penunjang.get("echo") or "").strip()
        if echo_val and echo_val.lower() not in ignored:
            parts.append(echo_val if "[echo]" in echo_val.lower() else f"[Echo] {echo_val}")
        tono_val = str(penunjang.get("tonometri") or "").strip()
        if tono_val and tono_val.lower() not in ignored:
            parts.append(tono_val if "[tonometri]" in tono_val.lower() else f"[Tonometri] {tono_val}")
        for key in ("ringkasan_hasil", "jenis", "spirometri", "sitb", "laporan_operasi"):
            _push(penunjang.get(key))
    return re.sub(r"\s+", " ", " ".join(parts)).strip()


def _extract_clinical_so_text(meta: Dict[str, Any]) -> str:
    """Collect Subyektif (S), Obyektif (O), Penunjang, and P/I text from pengkajian_medis and meta."""
    return extract_supporting_clinical_text(meta).lower()


def _apply_oa_genu_and_site_rules(
    diagnosa_rows: List[Dict[str, Any]],
    meta: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """Enforce OA Genu -> M17.0 ONLY when site is explicitly written in Diagnosa.

    Never search S/O/P (Keluhan & Anamnesis) to guess an unstated joint site — bare 'OA'
    without site stays M19.9 (Arthrosis, unspecified) so the doctor's diagnosis is never altered.
    """
    if not diagnosa_rows:
        return diagnosa_rows

    site_re = re.compile(
        r"\b(?:genu|lutut|knee|hip|panggul|koksa|bahu|shoulder|tangan|jari|wrist|manus|"
        r"lumbal|cervical|vertebra|spine|pinggang|punggung|ankle|pergelangan|siku|elbow)\b"
    )
    updated: List[Dict[str, Any]] = []
    for row in diagnosa_rows:
        r = dict(row)
        if r.get("sumber") == "manual":
            updated.append(r)
            continue
        diag_l = (r.get("diagnosa") or "").lower()
        # Never overwrite an unsplit multi-diagnosis row (e.g. "GDD ; OA ; LBP") with a single OA code
        if ";" in diag_l:
            updated.append(r)
            continue
        if any(
            kw in diag_l
            for kw in ("oa genu", "osteoarthritis genu", "osteoartritis genu", "gonarthrosis", "oa lutut", "oa knee")
        ):
            r["icd10"] = "M17.0"
            r["deskripsi_icd10"] = "Primary gonarthrosis, bilateral"
            r["sumber"] = "Aturan OA Genu (M17.0)"
        elif re.search(r"\b(?:oa|osteoarthritis|osteoartritis)\b", diag_l) and not site_re.search(diag_l):
            r["icd10"] = "M19.9"
            r["deskripsi_icd10"] = "Arthrosis, unspecified"
            r["sumber"] = "Aturan OA (Lokasi Tidak Spesifik)"
        updated.append(r)
    return updated


def _apply_susp_and_riwayat_rules(
    diagnosa_rows: List[Dict[str, Any]],
    age_ctx: Dict[str, Any],
    meta: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """Enforce susp/obs -> Z03.0/Z03.8 and strip non-obstetric 'riwayat' prefix when history code Z85-Z87 was assigned."""
    if not diagnosa_rows or meta.get("koding_manual"):
        return diagnosa_rows

    combined_codes = {
        str(g.get("kode_gabungan") or "").strip().upper()
        for g in ((meta.get("koding_override") or {}).get("kaidah_kasus_icd10") or {}).get("kode_gabungan_diterapkan") or []
        if isinstance(g, dict)
    }
    expanded_rows: List[Dict[str, Any]] = []
    for row in diagnosa_rows:
        diag_raw = str(row.get("diagnosa") or "").strip()
        orig_code = str(row.get("icd10") or "").strip()
        orig_desc = str(row.get("deskripsi_icd10") or "").strip()
        has_dual_marker = any(m in orig_code for m in ("†", "*", "+"))
        code_count = len(re.findall(r"[A-TV-Z][0-9]{2}", orig_code.upper()))
        abbr_parts: List[str] = []
        if (
            row.get("sumber") == "ai"
            and not has_dual_marker
            and code_count <= 1
            and not row.get("icd10_replaced_by_db")
            and orig_code.upper() not in combined_codes
        ):
            split_cand = split_merged_diagnosa(diag_raw)
            if ";" in split_cand:
                abbr_parts = [p.strip() for p in split_cand.split(";") if p.strip()]
            elif diag_raw.isupper() and diag_raw.isalnum() and len(diag_raw) >= 4:
                abbr_parts = _split_upper_abbreviations(diag_raw)
        if len(abbr_parts) > 1:
            row_rehab_flag = is_rehab_context_text(row.get("poli"))
            for part in abbr_parts:
                part_row = dict(row)
                part_row["diagnosa"] = part
                hits = suggest_icd10_for_text(part)
                if not hits:
                    part_norm = normalize_clinical_diagnosis_text(
                        part,
                        include_dental_expand=True,
                        is_rehab_or_pediatric=row_rehab_flag,
                    )
                    if part_norm and part_norm.lower() != part.lower():
                        hits = suggest_icd10_for_text(part_norm)
                if hits:
                    part_row["icd10"] = hits[0]["kode"]
                    part_row["deskripsi_icd10"] = hits[0].get("deskripsi") or ""
                    part_row["sumber"] = "aturan_split_singkatan"
                elif part.upper() == "DS" and (not orig_code or orig_code.upper().startswith("Q90")):
                    part_row["icd10"] = "Q90.9"
                    part_row["deskripsi_icd10"] = orig_desc or "Down's syndrome, unspecified"
                    part_row["sumber"] = "aturan_split_singkatan"
                else:
                    # Never clone the first segment's code onto an unresolved second segment
                    # (which would cause dedup to silently drop the second diagnosis).
                    part_row["icd10"] = ""
                    part_row["deskripsi_icd10"] = ""
                    part_row["sumber"] = "aturan_split_singkatan"
                expanded_rows.append(part_row)
            continue
        expanded_rows.append(row)

    updated: List[Dict[str, Any]] = []
    for row in expanded_rows:
        r = dict(row)
        if r.get("sumber") == "manual":
            updated.append(r)
            continue
        diag_txt = str(r.get("diagnosa") or "").strip()
        diag_l = re.sub(r"\s+", " ", diag_txt.lower())
        cur_code = re.sub(r"[†*+]", "", str(r.get("icd10") or "").strip().upper())

        # 1. Any diagnosis starting with susp / suspek / suspect / obs / observasi -> Z03.0 (TB) or Z03.8 (other)
        if re.match(r"^\s*(?:susp(?:ek|ect)?\.?|obs(?:ervasi)?\.?)\b", diag_l):
            if re.search(r"\b(?:tb|tbc|tuberkulosis|tuberculosis|mtb)\b", diag_l):
                if cur_code != "Z03.0":
                    r["icd10"] = "Z03.0"
                    r["deskripsi_icd10"] = "Observation for suspected tuberculosis"
                    r["sumber"] = "aturan_susp"
            elif cur_code != "Z03.8":
                r["icd10"] = "Z03.8"
                r["deskripsi_icd10"] = "Observation for other suspected diseases and conditions"
                r["sumber"] = "aturan_susp"
            updated.append(r)
            continue

        # 2. Non-obstetric "riwayat <kondisi>" coded as Z85/Z86/Z87 -> look up <kondisi> directly (e.g. riwayat asfiksia -> R09.0)
        m_riw = re.match(r"^\s*(?:riwayat|riw\.?|rwy\.?|rw\.?)\s+(.+)$", diag_l)
        if m_riw and not re.search(
            r"\b(?:abortus|iufd|sc|sectio|caesar|kehamilan|partus|melahirkan|hamil|mola|ket|ca|kanker|tumor|carcinoma|karsinoma|malignan)\b",
            diag_l,
        ):
            if not cur_code or cur_code.startswith(("Z85", "Z86", "Z87")):
                cond_txt = m_riw.group(1).strip()
                hits = suggest_icd10_for_text(cond_txt)
                if hits:
                    target_code = hits[0]["kode"]
                    target_desc = hits[0].get("deskripsi") or ""
                    age_ov = resolve_age_specific_icd10_override(target_code, cond_txt, age_ctx)
                    if age_ov:
                        target_code, target_desc = age_ov
                    r["icd10"] = target_code
                    r["deskripsi_icd10"] = target_desc
                    r["sumber"] = "aturan_riwayat"

        # 3. "Post op <kondisi>" coded as Z98/Z48/Z09 -> look up <kondisi> directly (e.g. Post op TE -> J35.0)
        m_post = re.match(r"^\s*(?:kontrol\s+)?post[\s-]*(?:op(?:erasi)?|tindakan)\s+(.+)$", diag_l)
        if m_post and (not cur_code or cur_code.startswith(("Z98", "Z48", "Z09"))):
            cond_txt = m_post.group(1).strip()
            hits = suggest_icd10_for_text(cond_txt)
            if hits:
                target_code = hits[0]["kode"]
                target_desc = hits[0].get("deskripsi") or ""
                age_ov = resolve_age_specific_icd10_override(target_code, cond_txt, age_ctx)
                if age_ov:
                    target_code, target_desc = age_ov
                r["icd10"] = target_code
                r["deskripsi_icd10"] = target_desc
                r["sumber"] = "aturan_post_op"

        # 4. WHO "See site code before M40" (5th digit 0-8 for M40-M49, M53-M54, e.g. Spondylolisthesis lumbal -> M43.16)
        site_hit = apply_dorsopathy_site_code(str(r.get("icd10") or ""), diag_txt)
        if site_hit:
            r["icd10"] = site_hit[0]
            cur_desc = str(r.get("deskripsi_icd10") or "").strip()
            if cur_desc and site_hit[1].lower() not in cur_desc.lower():
                r["deskripsi_icd10"] = f"{cur_desc} ({site_hit[1]})"
        # 5. Age-specific WHO ICD-10 rule (e.g. >28d patient must not retain P00-P96 perinatal codes)
        age_ov_row = resolve_age_specific_icd10_override(str(r.get("icd10") or ""), diag_txt, age_ctx)
        if age_ov_row:
            r["icd10"] = age_ov_row[0]
            r["deskripsi_icd10"] = age_ov_row[1]
            r["sumber"] = "aturan_umur"
        updated.append(r)
    return updated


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

    ignore_sep_as_final = meta.get("source_type") == "excel_gabungan"
    clinical_context_text = extract_supporting_clinical_text(meta)

    def _append_diag_segments(poli_name: str, diag_text: str, fallback_text: str = "") -> None:
        segments = [
            s.strip()
            for s in re.split(r"\s*;\s*|\n+", diag_text or "")
            if s.strip() and not is_numbering_noise_text(s)
        ]
        if not segments:
            segments = ["-"]
        for seg_txt in segments:
            sugg = [] if has_diag_override else suggest_icd10_for_text(
                seg_txt,
                extra_refs=icd10_refs,
                use_ref_fallback=include_db_saran,
                clinical_context=clinical_context_text,
            )
            if not has_diag_override and not sugg and not ignore_sep_as_final and fallback_text and len(segments) == 1 and seg_txt == "-":
                sugg = suggest_icd10_for_text(
                    fallback_text,
                    extra_refs=icd10_refs,
                    use_ref_fallback=include_db_saran,
                    clinical_context=clinical_context_text,
                )
            kode_icd10 = ", ".join(dict.fromkeys(s["kode"] for s in sugg)) if sugg else ""
            diagnosa_rows.append({
                "poli": poli_name,
                "diagnosa": seg_txt,
                "icd10": kode_icd10,
                "deskripsi_icd10": sugg[0]["deskripsi"] if sugg else "",
            })

    # Build diagnosis rows (up to 2 sheets when consultation / 2 pengkajian sheets exist)
    if len(pm_list) >= 2:
        seen_sheet_diag_blobs = set()
        for idx, sheet in enumerate(pm_list[:2]):
            poli = _clean_poli(sheet.get("poli") or meta.get("poli_pdf") or f"Poliklinik {idx + 1}")
            diag_txt = _clean_diagnosa(sheet.get("diagnosis_a") or "")
            if not ignore_sep_as_final and not diag_txt and idx == 1 and meta.get("diagnosa_sep_pdf"):
                diag_txt = _clean_diagnosa(meta.get("diagnosa_sep_pdf", ""))
            norm_sheet_blob = re.sub(r"\s+", " ", diag_txt.strip().lower()) if diag_txt else ""
            if idx >= 1 and ignore_sep_as_final and diagnosa_rows and (
                not diag_txt or (norm_sheet_blob and norm_sheet_blob in seen_sheet_diag_blobs)
            ):
                tugas_tind = (sheet.get("tindakan") or "").strip()
                for t_item in _split_tindakan_items(tugas_tind):
                    _add_tindakan(poli, t_item)
                continue
            if not diag_txt:
                diag_txt = _clean_diagnosa(
                    meta.get("diagnosa_pengkajian_pdf") or ("-" if ignore_sep_as_final else meta.get("diagnosa_sep_pdf")) or "-"
                )
                norm_sheet_blob = re.sub(r"\s+", " ", diag_txt.strip().lower()) if diag_txt else ""
            if norm_sheet_blob and norm_sheet_blob != "-":
                seen_sheet_diag_blobs.add(norm_sheet_blob)
            fallback_sep = "" if ignore_sep_as_final else (meta.get("diagnosa_sep_pdf", "") if idx == 1 else "")
            _append_diag_segments(poli, diag_txt, fallback_text=fallback_sep)
            tugas_tind = (sheet.get("tindakan") or "").strip()
            for t_item in _split_tindakan_items(tugas_tind):
                _add_tindakan(poli, t_item)
    else:
        poli_1 = _clean_poli(pm_single.get("poli") or meta.get("poli_pdf") or konsul.get("poli_asal") or "-")
        diag_1 = _clean_diagnosa(
            pm_single.get("diagnosis_a")
            or meta.get("diagnosa_pengkajian_pdf")
            or ("-" if ignore_sep_as_final else meta.get("diagnosa_sep_pdf"))
            or "-"
        )
        sugg_1 = [] if has_diag_override else suggest_icd10_for_text(
            diag_1,
            extra_refs=icd10_refs,
            use_ref_fallback=include_db_saran,
            clinical_context=clinical_context_text,
        )
        if not has_diag_override and not sugg_1 and not ignore_sep_as_final and meta.get("diagnosa_sep_pdf"):
            sugg_1 = suggest_icd10_for_text(
                meta.get("diagnosa_sep_pdf", ""),
                extra_refs=icd10_refs,
                use_ref_fallback=include_db_saran,
                clinical_context=clinical_context_text,
            )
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
            diag_2 = _clean_diagnosa(
                konsul.get("hasil_konsul")
                or (diag_1 if ignore_sep_as_final else (meta.get("diagnosa_sep_pdf") or diag_1))
            )
            if (poli_2.lower(), diag_2.lower()) not in seen_diag_pairs:
                _append_diag_segments(poli_2, diag_2)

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

    diagnosa_bawaan: List[Dict[str, str]] = []
    _bawaan_by_poli: Dict[str, List[str]] = {}
    _bawaan_poli_label: Dict[str, str] = {}
    for dr in diagnosa_rows:
        diag_val = str(dr.get("diagnosa") or "").strip()
        if not diag_val or diag_val == "-":
            continue
        p_label = str(dr.get("poli") or "-").strip() or "-"
        p_key = p_label.lower()
        if p_key not in _bawaan_by_poli:
            _bawaan_by_poli[p_key] = []
            _bawaan_poli_label[p_key] = p_label
        if not any(existing.lower() == diag_val.lower() for existing in _bawaan_by_poli[p_key]):
            _bawaan_by_poli[p_key].append(diag_val)
    for p_key, diag_items in _bawaan_by_poli.items():
        diagnosa_bawaan.append({
            "poli": _bawaan_poli_label[p_key],
            "diagnosa": " ; ".join(diag_items),
        })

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
            if not is_numbering_noise_text(dr.get("diagnosa", ""))
        ]
        if not diagnosa_rows:
            diagnosa_rows = [{"poli": meta.get("poli_pdf") or "-", "diagnosa": "-", "icd10": "", "deskripsi_icd10": ""}]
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
                    for fld in (
                        "icd9_valid_db",
                        "icd9_db_status",
                        "icd9_db_kode",
                        "icd9_db_deskripsi",
                        "icd9_db_is_im",
                        "icd9_db_saran",
                        "icd9_db_saran_deskripsi",
                        "icd9_replaced_by_db",
                        "icd9_ai_awal",
                    ):
                        if fld in match:
                            merged[fld] = match[fld]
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

            # Global greedy best-match assignment: pair each doctor-written Rehab ICD-9 code
            # with the clinically most compatible Rehab procedure row (never slap Diathermy 93.34
            # or Behavior therapy 94.33 onto an Assessment row or a Mata/THT/Gigi procedure).
            candidate_pairs: List[Tuple[int, int, str]] = []
            for r_idx, row in enumerate(tindakan_rows):
                t_txt = row.get("tindakan") or ""
                for code in non_consult_codes:
                    sc = _score_explicit_icd9_match(t_txt, code)
                    if sc > 0:
                        candidate_pairs.append((sc, r_idx, code))
            candidate_pairs.sort(key=lambda x: (-x[0], x[1]))

            assigned_by_row: Dict[int, str] = {}
            used_explicit_codes: set = set()
            for sc, r_idx, code in candidate_pairs:
                if r_idx in assigned_by_row or code in used_explicit_codes:
                    continue
                assigned_by_row[r_idx] = code
                used_explicit_codes.add(code)

            # Second pass: if a Rehab doctor code still wasn't paired with score > 0, allow neutral
            # non-conflicting Rehab rows (score == 0), still strictly blocking incompatible rows (-100).
            remaining_codes = [c for c in non_consult_codes if c not in used_explicit_codes]
            for code in remaining_codes:
                for r_idx, row in enumerate(tindakan_rows):
                    if r_idx in assigned_by_row:
                        continue
                    t_txt = row.get("tindakan") or ""
                    if _score_explicit_icd9_match(t_txt, code) >= 0:
                        assigned_by_row[r_idx] = code
                        used_explicit_codes.add(code)
                        break

            kept_tindakan_rows: List[Dict[str, Any]] = []
            for r_idx, row in enumerate(tindakan_rows):
                t_txt = row.get("tindakan") or ""
                if r_idx in assigned_by_row:
                    code = assigned_by_row[r_idx]
                    row["icd9"] = code
                    row["deskripsi_icd9"] = (
                        _icd9_description_from_code(code) or row.get("deskripsi_icd9") or ""
                    )
                    row["sumber"] = "teks_dokter"
                    kept_tindakan_rows.append(row)
                elif _is_non_rehab_specialty_procedure(t_txt):
                    # Preserve non-Rehab specialty procedure ONLY if it already has a valid non-Rehab code
                    cur_c9 = str(row.get("icd9") or "").strip().upper()
                    if cur_c9 and not (cur_c9 == "94.33" or cur_c9.startswith("93.")):
                        kept_tindakan_rows.append(row)
                elif not assigned_by_row and not non_consult_codes:
                    kept_tindakan_rows.append(row)
            tindakan_rows = kept_tindakan_rows

            for code in explicit_codes:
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
        koding_manual=bool(meta.get("koding_manual")),
    )
    diagnosa_rows = _apply_oa_genu_and_site_rules(diagnosa_rows, meta)
    diagnosa_rows = _apply_susp_and_riwayat_rules(diagnosa_rows, age_ctx, meta)
    no_sitb = extract_sitb_from_meta(meta)
    if not no_sitb:
        for dr in diagnosa_rows:
            if dr.get("no_sitb"):
                no_sitb = _clean_sitb_str(dr["no_sitb"])
                if no_sitb:
                    break
    tonometri_raw, tonometri_max = extract_tonometri_info(meta=meta, clinical_context=clinical_context_text)
    tonometri_gt20 = bool(tonometri_max is not None and tonometri_max > 20.0)
    echo_raw = extract_echo_display(meta)
    spiro_raw = extract_spiro_display(meta=meta, clinical_context=clinical_context_text, tindakan_rows=tindakan_rows)

    if not meta.get("koding_manual"):
        im_idx_row = build_icd10_ref_index(icd10_refs) if icd10_refs else None
        is_ped_or_rehab = bool(is_rehab_poli or age_ctx.get("is_child_under15") or age_ctx.get("is_neonate"))
        echo_ef_val = extract_echo_ef_value(meta=meta, clinical_context=clinical_context_text)
        sep_iso_spiro = _extract_mr_date_hint(mr_check)
        has_spiro = has_spirometri_evidence(
            meta=meta,
            clinical_context=clinical_context_text,
            tindakan_rows=tindakan_rows,
            sep_date_iso=sep_iso_spiro,
        )
        for dr in diagnosa_rows:
            if dr.get("sumber") == "manual" or "," in str(dr.get("icd10") or ""):
                continue
            cur_c = str(dr.get("icd10") or "").strip().upper()
            diag_s = str(dr.get("diagnosa") or "")
            if echo_ef_val is not None and echo_ef_val > 50.0 and is_hf_chf_adhf_diagnosa(diag_s):
                dr["icd10"] = "Z03.5"
                dr["deskripsi_icd10"] = "Observation for other suspected cardiovascular diseases"
                dr["icd10_db_is_im"] = False
                continue
            if not has_spiro and is_ppok_diagnosa(diag_s):
                dr["icd10"] = "Z03.8"
                dr["deskripsi_icd10"] = "Observation for other suspected diseases and conditions"
                dr["icd10_db_is_im"] = False
                continue
            # Restore M51.2 for HNP when doctor did not explicitly state radiculopathy/sciatica/ischialgia in Diagnosa.
            if (
                cur_c in {"M51.1", "M51.1† G55.1*", "M51.1† G55.1"}
                and re.search(r"\b(?:hnp|hernia\s+nucleus\s+pulposus|herniated\s+disc)\b", diag_s, re.IGNORECASE)
                and not _has_positive_hnp_radiculopathy(diag_s)
            ):
                dr["icd10"] = "M51.2"
                dr["deskripsi_icd10"] = "Other specified intervertebral disc displacement"
                dr["icd10_replaced_by_db"] = False
                dr["icd10_ai_awal"] = ""
                continue
            im_up = apply_clinical_im_decision_rules(
                cur_c,
                diag_s,
                clinical_context=clinical_context_text,
                ref_index=im_idx_row,
                is_pediatric_or_rehab=is_ped_or_rehab,
            )
            if im_up:
                dr["icd10"] = im_up[0]
                if im_up[1]:
                    dr["deskripsi_icd10"] = im_up[1]
                dr["icd10_db_is_im"] = bool(im_up[2] or _lookup_bundled_im_code(im_up[0]))
        apply_tb_sitb_rule(diagnosa_rows, no_sitb, icd10_index=im_idx_row)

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
            row_copy["icd10_db_is_im"] = bool(val["is_im"])
            row_copy["icd10_db_saran"] = val["saran_kode"]
            row_copy["icd10_db_saran_deskripsi"] = val["saran_deskripsi"]
            row_copy["icd10_replaced_by_db"] = bool(dr.get("icd10_replaced_by_db"))
            row_copy["icd10_ai_awal"] = dr.get("icd10_ai_awal") or ""
            if not (row_copy.get("deskripsi_icd10") or "").strip() and val["db_deskripsi"]:
                row_copy["deskripsi_icd10"] = val["db_deskripsi"]
            enriched_diags.append(row_copy)
        diagnosa_rows = enriched_diags

    else:
        for dr in diagnosa_rows:
            c_raw = str(dr.get("icd10") or "").strip().upper()
            if c_raw:
                toks_c = re.findall(r"[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?", c_raw)
                if any(_lookup_bundled_im_code(t) for t in toks_c):
                    dr["icd10_db_is_im"] = True
                    if dr.get("icd10_valid_db") is None:
                        dr["icd10_valid_db"] = True
                        dr["icd10_db_status"] = "exact"

    if not meta.get("koding_manual") and tonometri_gt20:
        default_eye_poli = next(
            (
                str(d.get("poli") or "").strip()
                for d in diagnosa_rows
                if str(d.get("poli") or "").strip() and any(kw in str(d.get("poli") or "").lower() for kw in ("mata", "eye", "oftal"))
            ),
            (diagnosa_rows[0].get("poli") if diagnosa_rows else "") or meta.get("poli_pdf") or "-",
        )
        tindakan_rows = apply_tonometri_gt20_icd9_rule(tindakan_rows, default_poli=default_eye_poli)

    if tindakan_rows:
        if not meta.get("koding_manual"):
            for tr in tindakan_rows:
                if tr.get("sumber") == "manual":
                    continue
                t_low = str(tr.get("tindakan") or "").lower()
                c_cur = str(tr.get("icd9") or "").strip()
                if re.search(r"\bt[iy]mpanometr[iy]|tympanogram\b", t_low) and c_cur in {"", "95.45"}:
                    tr["icd9"] = "95.41"
                    tr["deskripsi_icd9"] = "Audiometry"
                elif _is_cerumen_irrigation_proc(t_low) and c_cur not in {"96.52", "98.11"}:
                    tr["icd9"] = "96.52"
                    tr["deskripsi_icd9"] = "Irrigation of ear"
                    tr["icd9_replaced_by_db"] = False
                    tr["icd9_ai_awal"] = ""
        tindakan_rows, _, _ = validate_doctor_icd9_rows(
            tindakan_rows,
            icd9_refs=icd9_refs,
            is_pregnancy=is_pregnancy_context(mr_check, diagnosa_rows),
            fill_missing=False,
        )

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
            p_norm = re.sub(
                r"^(?:poli(?:klinik)?|instalasi)\s+",
                "",
                str(row.get("poli") or "").strip().lower(),
            ).strip()
            if code_field == "icd10":
                # Never silently drop a distinct diagnosis typed by the doctor just because
                # two different diagnoses share the same ICD-10 code (e.g. GDD + SPD -> F88).
                # Only deduplicate exact repeated (poli, diagnosa, code) rows.
                d_norm = re.sub(r"\s+", " ", str(row.get("diagnosa") or "").strip().lower())
                k: Any = (p_norm, d_norm, norm_c) if is_konsul_sep else (d_norm, norm_c)
            elif is_konsul_sep:
                k = (p_norm, norm_c)
            else:
                k = norm_c
            if k in seen_keys:
                continue
            seen_keys.add(k)
            out.append(row)
        return out

    diagnosa_rows = _dedup_by_code(diagnosa_rows, "icd10")
    tindakan_rows = _dedup_by_code(tindakan_rows, "icd9")
    if not no_sitb:
        for dr in diagnosa_rows:
            if dr.get("no_sitb"):
                no_sitb = _clean_sitb_str(dr["no_sitb"])
                if no_sitb:
                    break
    tb_tanpa_sitb = (not bool(no_sitb)) and any(
        dr.get("tb_sitb_status") == "TANPA_SITB"
        or (str(dr.get("icd10") or "").strip().upper() == "Z03.0" and dr.get("tb_kode_asal"))
        for dr in diagnosa_rows
    )

    uji_fungsi_raw = str(penunjang.get("uji_fungsi") or "").strip()
    if not uji_fungsi_raw:
        ringkasan_penunjang = str(penunjang.get("ringkasan_hasil") or "")
        m_uf = re.search(
            r"\[Uji Fungsi[^\]]*?(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
            ringkasan_penunjang,
            re.IGNORECASE,
        )
        if m_uf:
            uji_fungsi_raw = m_uf.group(1).strip()
    uji_fungsi_iso = _to_iso_date(uji_fungsi_raw)
    sep_iso = _extract_mr_date_hint(mr_check)
    uji_fungsi_sama_sep = bool(
        uji_fungsi_iso and sep_iso and uji_fungsi_iso == sep_iso
    )
    if not uji_fungsi_iso:
        notes_blob = " ".join(
            [
                str(getattr(mr_check, "catatan", "") or ""),
                " ".join(str(x) for x in (meta.get("anti_pending_notes") or [])),
            ]
        ).lower()
        m_note_uf = re.search(
            r"hasil uji fungsi kfr bertanggal\s+(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
            notes_blob,
        )
        if m_note_uf:
            uji_fungsi_raw = m_note_uf.group(1).strip()
            uji_fungsi_iso = _to_iso_date(uji_fungsi_raw)
            uji_fungsi_sama_sep = bool(uji_fungsi_iso and sep_iso and uji_fungsi_iso == sep_iso)
        elif (
            not uji_fungsi_sama_sep
            and "hasil uji fungsi kfr terlampir" in notes_blob
            and "berbeda dengan tgl sep" not in notes_blob
        ):
            uji_fungsi_sama_sep = True
    uji_fungsi_tanggal = uji_fungsi_iso or uji_fungsi_raw or (sep_iso if uji_fungsi_sama_sep else "")

    return {
        "id": mr_check.id,
        "periode": mr_check.periode,
        "no_sep": mr_check.no_sep,
        "no_rm": str(getattr(mr_check, "no_rm", "") or meta.get("no_rm") or "").strip(),
        "is_konsul": len(poliklinik_list) > 1 or bool(konsul.get("ada")),
        "poliklinik": poliklinik_list or [(diagnosa_rows[0].get("poli") or "-") if diagnosa_rows else "-"],
        "diagnosa_bawaan": diagnosa_bawaan,
        "tindakan_bawaan": tindakan_bawaan,
        "diagnosa_sep": _clean_diagnosa(meta.get("diagnosa_sep_pdf") or ""),
        "diagnosa_rows": diagnosa_rows,
        "tindakan_rows": tindakan_rows,
        "no_sitb": no_sitb,
        "tb_tanpa_sitb": tb_tanpa_sitb,
        "tonometri": tonometri_raw,
        "tonometri_gt20": tonometri_gt20,
        "echo": echo_raw,
        "spiro": spiro_raw,
        "koding_manual": bool(meta.get("koding_manual")),
        "uji_fungsi_sama_sep": uji_fungsi_sama_sep,
        "uji_fungsi_tanggal": uji_fungsi_tanggal,
        "umur_tahun": age_ctx.get("umur_tahun"),
        "umur_hari": age_ctx.get("umur_hari"),
        "kategori_umur": age_ctx.get("kategori_umur") or "",
        "kaidah_kasus_icd10": override.get("kaidah_kasus_icd10") or None,
        "kaidah_kasus_icd9": override.get("kaidah_kasus_icd9") or None,
        "excel_exported_at": str(meta.get("excel_exported_at") or ""),
        "is_unexported": not bool(meta.get("excel_exported_at")),
        "is_reviewed": bool(meta.get("reviewed_at")),
        "reviewed_at": str(meta.get("reviewed_at") or ""),
        "reviewed_by": str(meta.get("reviewed_by") or ""),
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
    im_exact: Dict[str, Dict[str, Any]] = {}
    im_unspecified_by_parent: Dict[str, Dict[str, Any]] = {}
    for ref in icd10_refs:
        raw_kode = str(ref.get("kode") or "").strip()
        kode = raw_kode.upper()
        if not kode:
            continue
        desc = str(ref.get("deskripsi") or "").strip()
        is_im_flag = bool(ref.get("is_im"))
        if raw_kode not in by_code:
            by_code[raw_kode] = desc
        item = {
            "kode": kode,
            "deskripsi": desc,
            "is_im": is_im_flag,
        }
        # Prefer IM entry when duplicate code exists; never drop standard entries
        if kode not in exact or (is_im_flag and not exact[kode].get("is_im")):
            exact[kode] = item
        nodot = kode.replace(".", "")
        if nodot and (nodot not in undotted or (is_im_flag and not undotted[nodot].get("is_im"))):
            undotted[nodot] = item
        if is_im_flag:
            im_exact[kode] = item
            if "unspecified" in desc.lower():
                if "." in kode:
                    cat3 = kode.split(".", 1)[0]
                    if len(kode) > 5:
                        sub4 = kode[:5]
                        im_unspecified_by_parent.setdefault(sub4, item)
                    elif kode.endswith(".9"):
                        im_unspecified_by_parent.setdefault(cat3, item)

    built = {
        "exact": exact,
        "undotted": undotted,
        "by_code": by_code,
        "im_exact": im_exact,
        "im_unspecified_by_parent": im_unspecified_by_parent,
    }
    if len(_ICD10_INDEX_CACHE) >= 16:
        _ICD10_INDEX_CACHE.clear()
    _ICD10_INDEX_CACHE[cache_key] = built
    return built


def _get_bundled_im_unspecified_map() -> Dict[str, Dict[str, Any]]:
    try:
        from app.services.icd10 import get_icd10_service

        return get_icd10_service().repo.get_im_unspecified_map()
    except Exception:
        return {}


def apply_icd10_im_unspecified_rule(
    code_str: str,
    diag_text: str = "",
    ref_index: Optional[Dict[str, Any]] = None,
) -> Optional[Tuple[str, str]]:
    """If ICD-10 IM defines an unspecified expansion for a matched standard parent (e.g. A91 -> A91.9, B37.0 -> B37.09), return it."""
    raw = re.sub(r"[†+*]+$", "", (code_str or "").strip().upper())
    if not raw or "†" in code_str or "*" in code_str or "+" in code_str:
        return None
    if raw.startswith(("A15", "A16", "A17", "A18", "A19")):
        return None
    idx = ref_index or {}
    im_exact = idx.get("im_exact") or {}
    if raw in im_exact:
        return None

    unspec_map = dict(idx.get("im_unspecified_by_parent") or {})
    # Merge bundled IM unspecified rules unless caller supplied a tiny custom test fixture (< 50 codes)
    exact_map = idx.get("exact") or {}
    if not exact_map or len(exact_map) >= 50:
        for pk, item in _get_bundled_im_unspecified_map().items():
            unspec_map.setdefault(pk, item)

    hit = unspec_map.get(raw)
    if hit and hit.get("kode") and hit["kode"] != raw:
        return hit["kode"], str(hit.get("judul") or hit.get("deskripsi") or "").strip()
    return None


def _lookup_bundled_im_code(tok: str) -> Optional[Dict[str, Any]]:
    base = re.sub(r"[†+*]+$", "", (tok or "").strip().upper())
    if not base:
        return None
    try:
        from app.services.icd10 import get_icd10_service

        det = get_icd10_service().lookup_code(base)
        if det and det.get("is_im"):
            return {"kode": det["kode"], "deskripsi": det["judul"], "is_im": True}
    except Exception:
        pass
    return None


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

    poli_low = " ".join(
        [
            str(meta.get("poli_pdf") or ""),
            str((meta.get("pengkajian_medis") or {}).get("poli") or ""),
            *(str(dr.get("poli") or "") for dr in (diagnosa_rows or [])),
        ]
    ).lower()
    # Pediatric / Perinatology / NICU visits are never maternal obstetric pregnancies.
    if re.search(r"\b(?:poli\s+anak|sp\.?\s*a|perinatologi|nicu|picu)\b", poli_low):
        return False

    # Newborn / neonate patients (Chapter XVI P00-P96, Z38.x, 'BY.' patient name, or newborn diagnoses
    # like 'BAYI CUKUP BULAN / KECIL MASA KEHAMILAN; BAYI LAHIR SC') must never be treated as pregnant mothers.
    patient_name = str(getattr(mr_check, "nama_pasien", "") or meta.get("nama_pasien") or "")
    combined_low = " ".join(t for t in texts if t).lower()
    has_maternal_parity = bool(re.search(r"\bg\s*[0-9]+\s*p\s*[0-9]+", combined_low))
    if not has_maternal_parity:
        if re.search(r"(?:^|\b)by\.?\s|,\s*by\.?\s*$", patient_name, re.IGNORECASE):
            return False
        if any(
            re.search(r"\b(?:P[0-9]{2}|Z38)\b", str(dr.get("icd10") or "").strip().upper())
            for dr in (diagnosa_rows or [])
        ):
            return False
        if re.search(
            r"\b(?:bayi\s+(?:baru\s+lahir|cukup\s+bulan|kurang\s+bulan|berat\s+lahir|lahir\s+sc|lahir\s+spontan)|bblr|neonat\w*|newborn)\b",
            combined_low,
        ):
            return False

    if any(_PREG_TEXT_RE.search(t) for t in texts if t):
        return True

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

    # Check if explicit > 1 month / > 1 year or child marker (", AN") excludes neonatal window
    diag_only_blob = " ".join(str(dr.get("diagnosa") or "") for dr in diag_list).lower()
    diag_a_raw = " ".join(
        [str(pm_single.get("diagnosis_a") or "")]
        + [str(s.get("diagnosis_a") or "") for s in pm_list if isinstance(s, dict)]
    ).lower()
    has_older_than_neonate = (
        (umur_hari is not None and umur_hari >= 28)
        or (umur_tahun is not None and umur_tahun >= 1)
        or bool(re.search(r",\s*an\.?\s*$", nama_low))
    )
    is_neonate = False
    if umur_hari is not None and 0 <= umur_hari < 28 and (umur_tahun is None or umur_tahun == 0):
        is_neonate = True
    elif not has_older_than_neonate:
        # Match neonatal context from poli / patient name / diagnosis text (never S/O birth history "perinatal:")
        if re.search(
            r"\b(?:neonat(?:us|al)?|newborn|perinatologi|nicu|bbl|bblr)\b|<\s*28\s*hari",
            f"{poli_blob} {diag_only_blob} {diag_a_raw} {nama_low}",
        ):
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
        # Patient is > 28 days old -> Chapter XVI perinatal codes (P00-P96) must not be used.
        if re.match(r"^P[0-9]{2}", cur):
            if cur.startswith("P07"):
                return ("R62.8", "Other lack of expected normal physiological development")
            if cur.startswith("P21"):
                return ("R09.0", "Asphyxia")
            if cur.startswith("P22"):
                return ("R06.0", "Dyspnoea")
            if cur.startswith("P23"):
                return ("J18.9", "Pneumonia, unspecified")
            if cur.startswith("P36"):
                return ("A41.9", "Sepsis, unspecified")
            if cur == "P39.1":
                return ("H10.9", "Conjunctivitis, unspecified")
            if cur.startswith("P59"):
                return ("R17", "Unspecified jaundice")
            if cur == "P70.4":
                return ("E16.2", "Hypoglycaemia, unspecified")
            if cur == "P78.3":
                return ("A09.9", "Other gastroenteritis and colitis of infectious and unspecified origin")
            if cur.startswith("P81"):
                return ("R50.9", "Fever, unspecified")
            if cur == "P90":
                return ("R56.8", "Other and unspecified convulsions")
            if cur.startswith("P92"):
                return ("R11", "Nausea and vomiting")
            return ("Z09.8", "Follow-up examination after other treatment for other conditions")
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
        if not res and (not exact or len(exact) >= 50):
            im_det = _lookup_bundled_im_code(tok)
            if im_det:
                res = (im_det, "exact")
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
    clinical_context: str = "",
    is_pediatric_or_rehab: bool = False,
) -> Dict[str, Any]:
    """Validate an AI ICD-10 code against IcdReference + Chapter XV + IM Pemicu A-D rules and replace/standardize it."""
    raw_code = (code_str or "").strip().upper()
    ai_desc_clean = (ai_desc or "").strip()
    if not icd10_refs:
        im_hit_bare = apply_clinical_im_decision_rules(
            raw_code,
            diag_text,
            clinical_context=clinical_context,
            is_pediatric_or_rehab=is_pediatric_or_rehab,
        )
        eff_code = im_hit_bare[0].upper() if im_hit_bare else raw_code
        eff_desc = (im_hit_bare[1] if im_hit_bare and im_hit_bare[1] else ai_desc_clean)
        bundled_det: Optional[Dict[str, Any]] = None
        if eff_code:
            base_eff = re.sub(r"[†+*]+$", "", eff_code.split()[0].strip().upper())
            try:
                from app.services.icd10 import get_icd10_service

                v_b = get_icd10_service().validate_code(base_eff)
                if v_b and v_b.get("status") == "VALID":
                    bundled_det = {
                        "kode": v_b.get("kode") or base_eff,
                        "deskripsi": v_b.get("judul") or "",
                        "is_im": bool(v_b.get("is_im")),
                    }
            except Exception:
                bundled_det = _lookup_bundled_im_code(eff_code)
        replaced_im = bool(raw_code and eff_code != raw_code)
        return {
            "kode": eff_code,
            "deskripsi": (bundled_det["deskripsi"] if bundled_det and bundled_det.get("deskripsi") else eff_desc),
            "ai_awal": raw_code if replaced_im else "",
            "replaced": replaced_im,
            "valid": True if bundled_det else None,
            "status": "exact" if bundled_det else None,
            "db_kode": bundled_det["kode"] if bundled_det else "",
            "db_deskripsi": bundled_det["deskripsi"] if bundled_det else "",
            "is_im": bool(bundled_det and bundled_det.get("is_im")),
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
    else:
        im_hit = apply_clinical_im_decision_rules(
            working_code,
            diag_text,
            clinical_context=clinical_context,
            ref_index=idx,
            is_pediatric_or_rehab=is_pediatric_or_rehab,
        )
        if im_hit:
            working_code = im_hit[0].upper()

    tokens = re.findall(r"[A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,2})?(?:[†*])?", working_code)
    if tokens and working_code:
        # Translate any US ICD-10-CM codes to WHO ICD-10 2010 before DB lookup
        mapped_tokens: List[str] = []
        for tok in tokens:
            if _lookup_single_icd10_token(tok, exact, undotted) or (len(exact) >= 50 and _lookup_bundled_im_code(tok)):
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
            if not res and len(exact) >= 50:
                im_det = _lookup_bundled_im_code(tok)
                if im_det:
                    res = (im_det, "exact")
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
                        re.sub(r"[†*]+$", "", c) for c in canon_tokens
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


def reconcile_icd9_with_db(
    code_str: str,
    proc_text: str,
    ai_desc: str,
    icd9_refs: Optional[List[Dict[str, Any]]] = None,
    is_pregnancy: bool = False,
) -> Dict[str, Any]:
    """Validate an AI ICD-9-CM code against icd9.db (Tabular) and fallback to lead-term lookup."""
    raw_code = (code_str or "").strip().upper()
    ai_desc_clean = (ai_desc or "").strip()
    proc_clean = (proc_text or "").strip()

    working_code = raw_code
    if is_pregnancy and "usg" in proc_clean.lower() and working_code == "88.79":
        working_code = "88.78"
    if re.search(r"\bt[iy]mpanometr[iy]|tympanogram\b", proc_clean.lower()) and working_code in {"", "95.45"}:
        working_code = "95.41"
    elif _is_cerumen_irrigation_proc(proc_clean) and working_code not in {"96.52", "98.11"}:
        working_code = "96.52"

    try:
        from app.services.icd9 import get_icd9_service

        svc9 = get_icd9_service()
    except Exception:
        svc9 = None

    ref_map: Dict[str, Dict[str, Any]] = {}
    for ref in icd9_refs or []:
        rk = str(ref.get("kode") or "").strip().upper()
        if rk and rk not in ref_map:
            ref_map[rk] = ref

    if svc9 is None and not ref_map:
        return {
            "kode": working_code,
            "deskripsi": ai_desc_clean,
            "ai_awal": raw_code if (raw_code and working_code != raw_code) else "",
            "replaced": bool(raw_code and working_code != raw_code),
            "valid": None,
            "status": None,
            "db_kode": "",
            "db_deskripsi": "",
            "is_im": False,
            "saran_kode": "",
            "saran_deskripsi": "",
        }

    tokens = re.findall(r"\b[0-9]{2}(?:\.[0-9]{1,2})?\b", working_code)
    if tokens and working_code:
        canon_tokens: List[str] = []
        canon_descs: List[str] = []
        canon_im = False
        unmatched_tokens: List[str] = []

        for tok in tokens:
            detail = svc9.lookup_code(tok) if svc9 is not None else None
            ref_hit = ref_map.get(tok)
            if detail:
                canon_tokens.append(str(detail.get("kode") or tok))
                judul = str(detail.get("judul") or "").strip()
                if ref_hit and ref_hit.get("is_im") and ref_hit.get("deskripsi"):
                    canon_descs.append(str(ref_hit["deskripsi"]).strip())
                    canon_im = True
                elif judul:
                    canon_descs.append(judul)
            elif ref_hit:
                canon_tokens.append(tok)
                if ref_hit.get("deskripsi"):
                    canon_descs.append(str(ref_hit["deskripsi"]).strip())
                canon_im = canon_im or bool(ref_hit.get("is_im"))
            else:
                unmatched_tokens.append(tok)

        if canon_tokens and not unmatched_tokens:
            new_code = ", ".join(canon_tokens)
            db_desc = "; ".join(dict.fromkeys(canon_descs))
            replaced = bool(raw_code and new_code != raw_code) or (not raw_code and bool(new_code))
            return {
                "kode": new_code,
                "deskripsi": db_desc or ai_desc_clean,
                "ai_awal": raw_code if replaced else "",
                "replaced": replaced,
                "valid": True,
                "status": "exact",
                "db_kode": new_code,
                "db_deskripsi": db_desc,
                "is_im": canon_im,
                "saran_kode": "",
                "saran_deskripsi": "",
            }

    # AI code not found in DB (or invalid/empty) -> search DB via Lead Term + Index + Tabular
    rep_kode = ""
    rep_desc = ""
    rep_im = False

    def _try_leadterm_query(query_txt: str) -> Tuple[str, str]:
        if svc9 is None or not query_txt or query_txt == "-":
            return "", ""
        sug = svc9.suggest_code(query_txt)
        top_k = str(sug.get("kode_otomatis") or "").strip()
        if top_k:
            detail = svc9.lookup_code(top_k)
            if detail:
                return str(detail.get("kode") or top_k), str(detail.get("judul") or sug.get("judul_kode") or "").strip()
        for cand in sug.get("alternatif") or []:
            ck = str(cand.get("kode") or "").strip()
            if not ck:
                continue
            detail = svc9.lookup_code(ck)
            if detail:
                return str(detail.get("kode") or ck), str(detail.get("judul") or cand.get("judul") or "").strip()
        return "", ""

    if proc_clean and proc_clean != "-":
        rep_kode, rep_desc = _try_leadterm_query(proc_clean)
        if not rep_kode and icd9_refs:
            hits = suggest_from_icd_refs(proc_clean, icd9_refs, limit=1)
            if hits:
                cand_k = str(hits[0].get("kode") or "").strip()
                detail = svc9.lookup_code(cand_k) if (svc9 is not None and cand_k) else None
                if detail or cand_k in ref_map:
                    rep_kode = str((detail or {}).get("kode") or cand_k)
                    rep_desc = str(hits[0].get("deskripsi") or (detail or {}).get("judul") or "").strip()
                    rep_im = bool(hits[0].get("is_im"))

    if not rep_kode and ai_desc_clean:
        rep_kode, rep_desc = _try_leadterm_query(ai_desc_clean)

    if rep_kode:
        if is_pregnancy and "usg" in proc_clean.lower() and rep_kode == "88.79":
            rep_kode = "88.78"
            detail_8878 = svc9.lookup_code("88.78") if svc9 is not None else None
            if detail_8878 and detail_8878.get("judul"):
                rep_desc = str(detail_8878["judul"]).strip()
        replaced = bool(raw_code and rep_kode.upper() != raw_code)
        return {
            "kode": rep_kode,
            "deskripsi": rep_desc or ai_desc_clean,
            "ai_awal": raw_code if replaced else "",
            "replaced": replaced,
            "valid": True,
            "status": "exact",
            "db_kode": rep_kode,
            "db_deskripsi": rep_desc,
            "is_im": rep_im,
            "saran_kode": "",
            "saran_deskripsi": "",
        }

    return {
        "kode": working_code,
        "deskripsi": ai_desc_clean,
        "ai_awal": raw_code if (raw_code and working_code != raw_code) else "",
        "replaced": bool(raw_code and working_code != raw_code),
        "valid": False,
        "status": "not_found",
        "db_kode": "",
        "db_deskripsi": "",
        "is_im": False,
        "saran_kode": "",
        "saran_deskripsi": "",
    }


def validate_doctor_icd9_rows(
    tindakan_rows: List[Dict[str, Any]],
    icd9_refs: Optional[List[Dict[str, Any]]] = None,
    is_pregnancy: bool = False,
    fill_missing: bool = True,
) -> Tuple[List[Dict[str, Any]], int, int]:
    """Validate doctor/Rehab Medik ICD-9 rows directly against icd9.db without calling AI."""
    try:
        from app.services.icd9 import get_icd9_service

        svc9 = get_icd9_service()
    except Exception:
        svc9 = None

    ref_map: Dict[str, Dict[str, Any]] = {}
    for ref in icd9_refs or []:
        rk = str(ref.get("kode") or "").strip().upper()
        if rk and rk not in ref_map:
            ref_map[rk] = ref

    updated: List[Dict[str, Any]] = []
    valid_cnt = 0
    invalid_cnt = 0

    for row in tindakan_rows or []:
        if not isinstance(row, dict):
            continue
        r = dict(row)
        proc_txt = str(r.get("tindakan") or "").strip()
        existing_code = str(r.get("icd9") or "").strip().upper()
        if not proc_txt or proc_txt == "-":
            updated.append(r)
            continue

        if existing_code:
            tokens = re.findall(r"\b[0-9]{2}(?:\.[0-9]{1,2})?\b", existing_code)
            matched_codes: List[str] = []
            matched_descs: List[str] = []
            matched_im = False
            all_ok = bool(tokens)

            for tok in tokens:
                detail = svc9.lookup_code(tok) if svc9 is not None else None
                ref_hit = ref_map.get(tok)
                if detail:
                    matched_codes.append(str(detail.get("kode") or tok))
                    judul = str(detail.get("judul") or "").strip()
                    if ref_hit and ref_hit.get("is_im") and ref_hit.get("deskripsi"):
                        matched_descs.append(str(ref_hit["deskripsi"]).strip())
                        matched_im = True
                    elif judul:
                        matched_descs.append(judul)
                elif ref_hit:
                    matched_codes.append(tok)
                    if ref_hit.get("deskripsi"):
                        matched_descs.append(str(ref_hit["deskripsi"]).strip())
                    matched_im = matched_im or bool(ref_hit.get("is_im"))
                else:
                    all_ok = False

            if all_ok and matched_codes:
                db_kode = ", ".join(dict.fromkeys(matched_codes))
                db_desc = "; ".join(dict.fromkeys(matched_descs))
                r["icd9_valid_db"] = True
                r["icd9_db_status"] = "exact"
                r["icd9_db_kode"] = db_kode
                r["icd9_db_deskripsi"] = db_desc
                r["icd9_db_is_im"] = matched_im
                r["icd9_db_saran"] = ""
                r["icd9_db_saran_deskripsi"] = ""
                if db_desc and not str(r.get("deskripsi_icd9") or "").strip():
                    r["deskripsi_icd9"] = db_desc
                valid_cnt += 1
            elif svc9 is not None or ref_map:
                # Preserve doctor's code, record not_found + lead-term suggestion
                saran_k = ""
                saran_d = ""
                if svc9 is not None:
                    sug = svc9.suggest_code(proc_txt)
                    saran_k = str(sug.get("kode_otomatis") or "").strip()
                    saran_d = str(sug.get("judul_kode") or "").strip()
                r["icd9_valid_db"] = False
                r["icd9_db_status"] = "not_found"
                r["icd9_db_kode"] = ""
                r["icd9_db_deskripsi"] = ""
                r["icd9_db_is_im"] = False
                r["icd9_db_saran"] = saran_k
                r["icd9_db_saran_deskripsi"] = saran_d
                invalid_cnt += 1
            updated.append(r)
            continue

        if not fill_missing:
            updated.append(r)
            continue

        # No explicit code from doctor yet -> DB + leadterm lookup only (NO AI)
        rec = reconcile_icd9_with_db(
            "",
            proc_txt,
            str(r.get("deskripsi_icd9") or ""),
            icd9_refs=icd9_refs,
            is_pregnancy=is_pregnancy,
        )
        if rec["kode"]:
            r["icd9"] = rec["kode"]
        if rec["deskripsi"]:
            r["deskripsi_icd9"] = rec["deskripsi"]
        r["icd9_valid_db"] = rec["valid"]
        r["icd9_db_status"] = rec["status"]
        r["icd9_db_kode"] = rec["db_kode"]
        r["icd9_db_deskripsi"] = rec["db_deskripsi"]
        r["icd9_db_is_im"] = rec["is_im"]
        r["icd9_db_saran"] = rec["saran_kode"]
        r["icd9_db_saran_deskripsi"] = rec["saran_deskripsi"]
        if rec["valid"] is True:
            valid_cnt += 1
        elif rec["valid"] is False:
            invalid_cnt += 1
        updated.append(r)

    return updated, valid_cnt, invalid_cnt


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

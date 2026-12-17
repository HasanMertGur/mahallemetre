from datetime import datetime, timezone
import html
import io
import json
from pathlib import Path
import re
import sqlite3
import sys
import time
from typing import Dict, List, Optional, Tuple
import xml.etree.ElementTree as ET
import zipfile
import requests

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

RAW_DIR = BACKEND_DIR / "data" / "raw"
DEMO_CACHE_DIR = RAW_DIR / "demographics"
TOPO_DISTRICTS_FILE = RAW_DIR / "turkey_districts_topo.json"
PROVINCE_DEMOGRAPHICS_FILE = RAW_DIR / "turkey_provinces_demographics.json"
GOLBASI_DEMOGRAPHICS_FILE = RAW_DIR / "golbasi_demographics.json"
FINAL_DB_FILE = BACKEND_DIR / "data" / "turkey_demographics.db"
BUILDING_DB_FILE = BACKEND_DIR / "data" / "turkey_demographics_building.db"

URLS = {
    "topo_districts": "https://raw.githubusercontent.com/topografya/veri/yayin/sinirlar/ilce-sade.topo.json",
    "gostergeler": "https://raw.githubusercontent.com/topografya/veri/yayin/nufus/gostergeler.json",
    "piramit": "https://raw.githubusercontent.com/topografya/veri/yayin/nufus/piramit.json",
    "medas_mahalle": "https://raw.githubusercontent.com/topografya/veri/main/scripts/nufus/ham/mahalle/medas_mahalle_2025_toplam.csv",
    "medas_koy": "https://raw.githubusercontent.com/topografya/veri/main/scripts/nufus/ham/mahalle/medas_koy_2025_toplam.csv",
    "hgm_areas": "https://www.harita.gov.tr/uploads/files-folder/il_ilce_alanlari.xlsx",
    "nufusu_home": "https://www.nufusu.com/",
}

TR_ASCII_MAP = str.maketrans({
    "İ": "i", "I": "i", "ı": "i", "i": "i",
    "Ş": "s", "ş": "s",
    "Ğ": "g", "ğ": "g",
    "Ü": "u", "ü": "u",
    "Ö": "o", "ö": "o",
    "Ç": "c", "ç": "c",
    "Â": "a", "â": "a",
    "Î": "i", "î": "i",
    "Û": "u", "û": "u",
})

PROVINCE_FIX = {
    "Elâzığ": "Elazığ",
    "Hakkâri": "Hakkari",
    "Afyon": "Afyonkarahisar",
    "İçel": "Mersin",
    "K.Maraş": "Kahramanmaraş",
    "K.maraş": "Kahramanmaraş",
}

DISTRICT_KEY_ALIASES = {
    "ondokuzmayis": "19mayis",
    "19mayis": "19mayis",
    "eyup": "eyupsultan",
    "eyupsultan": "eyupsultan",
    "kazan": "kahramankazan",
    "kahramankazan": "kahramankazan",
    "sarikayaderesi": "sarikaya",
    "balisih": "baliseyh",
    "panos": "patnos",
    "nazmiye": "nazimiye",
    "marmaraereglisi": "marmaraereglisi",
    "eregli": "eregli",
    "sultanhan": "sultanhani",
    "sultanhani": "sultanhani",
    "akkoy": "akkoy",
    "doganyurt": "doganyurt",
    "hanonu": "hanonu",
    "pinarbasi": "pinarbasi",
    "kemalpasa": "kemalpasa",
    "selcuklu": "selcuklu",
    "merkezefendi": "merkezefendi",
    "pamukkale": "pamukkale",
    "antakya": "antakya",
    "defne": "defne",
    "payas": "payas",
    "arsuz": "arsuz",
    "erzin": "erzin",
    "kirikhan": "kirikhan",
    "altinordu": "altinordu",
    "sehitkamil": "sehitkamil",
    "sahinbey": "sahinbey",
    "ortahisar": "ortahisar",
    "yunusemre": "yunusemre",
    "sehzadeler": "sehzadeler",
    "efeler": "efeler",
    "haliliye": "haliliye",
    "eyyubiye": "eyyubiye",
    "karakopru": "karakopru",
    "suleymanpasa": "suleymanpasa",
    "kapakli": "kapakli",
    "ergene": "ergene",
    "mentese": "mentese",
    "seydikemer": "seydikemer",
    "karabuk": "merkez",
    "kayapinar": "kayapinar",
    "baglar": "baglar",
    "yenisehir": "yenisehir",
    "sur": "sur",
    "ipekyolu": "ipekyolu",
    "tusba": "tusba",
    "edremit": "edremit",
    "dulkadiroglu": "dulkadiroglu",
    "onikisubat": "onikisubat",
    "artuklu": "artuklu",
    "kiziltepe": "kiziltepe",
    "duzici": "duzici",
    "bahce": "bahce",
    "kadirli": "kadirli",
    "sumbas": "sumbas",
    "toprakkale": "toprakkale",
    "hasanbeyli": "hasanbeyli",
    "yesilova": "yesilova",
    "gole": "gole",
    "cilcildim": "cildir",
}

AGE_BUCKET_SPEC: List[Tuple[str, str, List[int]]] = [
    ("0-14", "0–14 yaş (Çocuk)", [0, 1, 2]),
    ("15-24", "15–24 yaş (Genç)", [3, 4]),
    ("25-44", "25–44 yaş (Genç Yetişkin)", [5, 6, 7, 8]),
    ("45-64", "45–64 yaş (Orta Yaş)", [9, 10, 11, 12]),
    ("65+", "65+ yaş (İleri Yaş)", [13, 14, 15, 16, 17, 18]),
]

def norm_key(text: Optional[str]) -> str:
    """Metni küçük ASCII alfanümerik anahtara çevirir ('Kahramanmaraş' -> 'kahramanmaras')."""
    if not text:
        return ""
    s = str(text).translate(TR_ASCII_MAP).lower().strip()
    return re.sub(r"[^a-z0-9]+", "", s)

def canonical_province_key(text: Optional[str]) -> str:
    """İl adını bilinen yazım varyasyonlarından temizleyip standart ASCII anahtar üretir."""
    cleaned = PROVINCE_FIX.get((text or "").strip(), text or "")
    k = norm_key(cleaned)
    if k == "kmaras":
        return "kahramanmaras"
    if k == "afyon":
        return "afyonkarahisar"
    if k == "icel":
        return "mersin"
    return k

def canonical_district_key(district_name: Optional[str], prov_key: str) -> str:
    """İlçe adını ('Bayburt Merkez', 'Ankara Gölbaşı', 'BAYBURT_MERKEZ', '19 Mayıs' vb.) ortak anahtara çevirir."""
    k = norm_key(district_name)
    if not k:
        return ""
    if k == "merkez" or k == f"{prov_key}merkez" or k == f"{prov_key}merkezi":
        return "merkez"
    if prov_key and k.startswith(prov_key) and len(k) > len(prov_key):
        suffix = k[len(prov_key):]
        if suffix not in {"li", "lu", "koy", "kent", "pazari", "hisar"}:
            k = suffix
    return DISTRICT_KEY_ALIASES.get(k, k)

def normalize_settlement_key(text: Optional[str]) -> str:
    """Mahalle veya köy adını eklerden ('Mahallesi', 'Mah.', 'Köyü', 'Köy.') arındırıp arama anahtarı üretir."""
    if not text:
        return ""
    s = str(text).translate(TR_ASCII_MAP).lower().strip()
    s = re.sub(r"[.,;/\-_()]+", " ", s)
    s = re.sub(r"\b(?:mahallesi|mahalle|mah|mh|koyu|koy|beldesi|belde|bel)\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()

def clean_settlement_display_name(raw_segment: str) -> str:
    """MEDAS satırındaki 'Akören Mah.' veya 'Akdurak Köy.' metnini temiz ekranda gösterilecek ada çevirir."""
    cleaned = re.sub(r"\s+(?:Mahallesi|Mah\.?|Köyü|Köy\.?|Bel\.?)\s*$", "", raw_segment.strip(), flags=re.IGNORECASE)
    return cleaned.strip() or raw_segment.strip()

def download_cached(url: str, target_path: Path, is_binary: bool = False, min_bytes: int = 100) -> bytes:
    """Dosya yerelde henüz yoksa veya bozuksa indirip önbelleğe alır; varsa ağa çıkmadan diskten okur."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    if target_path.exists() and target_path.stat().st_size >= min_bytes:
        return target_path.read_bytes()

    last_err = None
    for attempt in range(1, 4):
        try:
            resp = requests.get(
                url,
                headers={"User-Agent": "Mozilla/5.0 (MahalleKarnesi/2.0)"},
                timeout=30,
            )
            resp.raise_for_status()
            if len(resp.content) < min_bytes:
                raise ValueError(f"Beklenenden küçük yanıt: {len(resp.content)} bayt")
            target_path.write_bytes(resp.content)
            return resp.content
        except Exception as err:
            last_err = err
            time.sleep(1.2 * attempt)
    raise RuntimeError(f"İndirme başarısız ({url}): {last_err}")

def parse_hgm_areas_xlsx(xlsx_bytes: bytes) -> Tuple[Dict[str, float], Dict[Tuple[str, str], float]]:
    """
    Harita Genel Müdürlüğü (HGM) resmi 'il_ilce_alanlari.xlsx' dosyasını harici kütüphane
    kullanmadan (yalnızca zipfile + XML) ayrıştırıp 81 il ve 973 ilçe yüzölçümünü (km²) döndürür.
    """
    prov_areas: Dict[str, float] = {}
    dist_areas: Dict[Tuple[str, str], float] = {}

    with zipfile.ZipFile(io.BytesIO(xlsx_bytes)) as zf:
        ns = {"a": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        sst: List[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.findall("a:si", ns):
                sst.append("".join(t.text or "" for t in si.findall(".//a:t", ns)))

        sheet = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
        current_prov_key: Optional[str] = None

        for row in sheet.findall(".//a:sheetData/a:row", ns):
            vals: List[str] = []
            for c in row.findall("a:c", ns):
                ctype = c.attrib.get("t")
                v = c.find("a:v", ns)
                if v is None or v.text is None:
                    vals.append("")
                elif ctype == "s":
                    vals.append(sst[int(v.text)])
                else:
                    vals.append(v.text)

            if not vals or len(vals) < 2:
                continue

            c0 = vals[0].strip()
            if c0.isdigit() and len(vals) >= 4 and current_prov_key:
                dist_name = vals[2].strip()
                area_str = vals[3].strip().replace(",", ".")
                if dist_name and area_str:
                    try:
                        area_val = float(area_str)
                        dkey = canonical_district_key(dist_name, current_prov_key)
                        if dkey:
                            dist_areas[(current_prov_key, dkey)] = area_val
                    except ValueError:
                        pass
            elif c0 and c0 not in {"İL / İLÇE", "İL VE İLÇE YÜZ ÖLÇÜMLERİ", "TÜRKİYE TOPLAMI"} and not c0.startswith("AÇIKLAMA"):
                area_str = vals[1].strip().replace(",", ".")
                try:
                    area_val = float(area_str)
                    pkey = canonical_province_key(c0)
                    if pkey:
                        current_prov_key = pkey
                        prov_areas[pkey] = area_val
                except ValueError:
                    continue

    return prov_areas, dist_areas

def parse_tr_int(text: str) -> int:
    return int(text.replace(".", "").replace(",", "").strip())

def fetch_nufusu_district_gender() -> Dict[Tuple[str, str], Tuple[int, int, int]]:
    """
    nufusu.com üzerinden 81 ilin ilçe bazlı 2025 TÜİK ADNKS erkek/kadın dağılımını çeker
    ve tekrar ağa çıkmamak için diske (nufusu_districts_2025.json) önbellekler.
    """
    cache_file = DEMO_CACHE_DIR / "nufusu_districts_2025.json"
    if cache_file.exists() and cache_file.stat().st_size > 10000:
        cached = json.loads(cache_file.read_text(encoding="utf-8"))
        return {
            (row["province_key"], row["district_key"]): (row["total"], row["male"], row["female"])
            for row in cached
        }

    print("nufusu.com üzerinden 81 il için 2025 ilçe cinsiyet dağılımı çekiliyor...")
    home_bytes = download_cached(URLS["nufusu_home"], DEMO_CACHE_DIR / "nufusu_home.html", min_bytes=2000)
    home_html = home_bytes.decode("utf-8", errors="ignore")
    links = sorted(set(re.findall(r'href=["\'](/il/[a-z0-9-]+-nufusu)["\']', home_html)))
    assert len(links) == 81, f"nufusu.com il link sayısı 81 değil: {len(links)}"

    rows_out: List[Dict] = []
    result_map: Dict[Tuple[str, str], Tuple[int, int, int]] = {}

    for idx, rel_link in enumerate(links, start=1):
        slug = rel_link.rsplit("/", 1)[-1].replace("-nufusu", "")
        prov_key = canonical_province_key(slug)
        url = f"https://www.nufusu.com{rel_link}"

        page_html = None
        for attempt in range(1, 3):
            try:
                resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0 (MahalleKarnesi/2.0)"}, timeout=20)
                resp.raise_for_status()
                page_html = resp.text
                break
            except Exception:
                time.sleep(0.8 * attempt)

        if not page_html:
            print(f"  UYARI: {rel_link} indirilemedi, ilçe toplamı gostergeler.json'dan alınacak.")
            continue

        tables = re.findall(r"<table[^>]*>(.*?)</table>", page_html, re.S)
        target_table = None
        for t in tables:
            if "İlçe Nüfusu" in t and "Erkek Nüfusu" in t:
                target_table = t
                break

        if not target_table:
            print(f"  UYARI: {rel_link} ilçe tablosu bulunamadı.")
            continue

        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", target_table, re.S)[1:]:
            cells = [
                html.unescape(re.sub(r"<[^>]+>", "", c)).strip()
                for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S)
            ]
            if len(cells) < 5:
                continue
            try:
                dist_name = cells[1].strip()
                total = parse_tr_int(cells[2])
                male = parse_tr_int(cells[3])
                female = parse_tr_int(cells[4])
            except ValueError:
                continue

            if male + female != total:
                continue
            dkey = canonical_district_key(dist_name, prov_key)
            if dkey:
                result_map[(prov_key, dkey)] = (total, male, female)
                rows_out.append({
                    "province_key": prov_key,
                    "district_key": dkey,
                    "district_name": dist_name,
                    "total": total,
                    "male": male,
                    "female": female,
                })

        if idx % 20 == 0 or idx == len(links):
            print(f"  nufusu.com ilerleme: {idx}/{len(links)} il ({len(result_map)} ilçe)")
        time.sleep(0.18)

    cache_file.write_text(json.dumps(rows_out, ensure_ascii=False, indent=2), encoding="utf-8")
    return result_map

def parse_medas_settlements(csv_bytes: bytes, kind: str) -> List[Tuple[str, str, str, str, str, str, int]]:
    """
    TÜİK MEDAS ham CSV satırlarını ('Adana(Aladağ/Aladağ Bel./Akören Mah.)-176887|872.0|')
    ayrıştırıp (province_key, district_key, norm_name, display_name, kind, tuik_code, total) döndürür.
    """
    text = csv_bytes.decode("utf-8-sig", errors="replace")
    parsed: List[Tuple[str, str, str, str, str, str, int]] = []
    pat = re.compile(r"^([^(]+)\(([^)]+)\)-(\d+)\s*$")

    for line in text.splitlines():
        if "|" not in line:
            continue
        cols = line.split("|")
        if len(cols) < 3:
            continue
        raw_loc = cols[1].strip()
        raw_val = cols[2].strip()
        if not raw_loc or not raw_val:
            continue

        m = pat.match(raw_loc)
        if not m:
            continue

        raw_prov, inside, tuik_code = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
        parts = [p.strip() for p in inside.split("/") if p.strip()]
        if len(parts) < 2:
            continue

        raw_dist = parts[0]
        raw_settlement = parts[-1]
        try:
            total = int(round(float(raw_val)))
        except ValueError:
            continue

        pkey = canonical_province_key(raw_prov)
        dkey = canonical_district_key(raw_dist, pkey)
        disp_name = clean_settlement_display_name(raw_settlement)
        nkey = normalize_settlement_key(disp_name)
        if pkey and dkey and nkey:
            parsed.append((pkey, dkey, nkey, disp_name, kind, tuik_code, total))

    return parsed

def build_demographics_database():
    t0 = time.time()
    print("1/6 Açık kaynaklı TÜİK & HGM ham verileri indiriliyor / önbellekten okunuyor...")

    topo_bytes = download_cached(URLS["topo_districts"], TOPO_DISTRICTS_FILE, min_bytes=50000)
    gost_bytes = download_cached(URLS["gostergeler"], DEMO_CACHE_DIR / "gostergeler.json", min_bytes=50000)
    pir_bytes = download_cached(URLS["piramit"], DEMO_CACHE_DIR / "piramit.json", min_bytes=50000)
    mah_bytes = download_cached(URLS["medas_mahalle"], DEMO_CACHE_DIR / "medas_mahalle_2025_toplam.csv", min_bytes=100000)
    koy_bytes = download_cached(URLS["medas_koy"], DEMO_CACHE_DIR / "medas_koy_2025_toplam.csv", min_bytes=50000)
    hgm_bytes = download_cached(URLS["hgm_areas"], DEMO_CACHE_DIR / "il_ilce_alanlari.xlsx", min_bytes=10000)

    del topo_bytes

    gost_data = json.loads(gost_bytes.decode("utf-8"))
    pir_data = json.loads(pir_bytes.decode("utf-8"))

    prov_demo_raw = json.loads(PROVINCE_DEMOGRAPHICS_FILE.read_text(encoding="utf-8"))
    prov_gender_by_key = {p["key"]: p for p in prov_demo_raw.get("provinces", []) if p.get("key")}

    print("2/6 HGM resmi yüzölçümleri (2026) ve nufusu.com ilçe cinsiyet verileri ayrıştırılıyor...")
    hgm_prov_areas, hgm_dist_areas = parse_hgm_areas_xlsx(hgm_bytes)
    nufusu_dist_gender = fetch_nufusu_district_gender()

    print("3/6 TÜİK 2025 MEDAS mahalle & köy kayıtları ayrıştırılıyor...")
    mah_rows = parse_medas_settlements(mah_bytes, "Mahalle")
    koy_rows = parse_medas_settlements(koy_bytes, "Köy")
    all_settlements = mah_rows + koy_rows
    print(f"  Ayrıştırılan yerleşim: {len(mah_rows):,} mahalle + {len(koy_rows):,} köy = {len(all_settlements):,}")

    gender_by_prov_code: Dict[Tuple[str, str], Tuple[int, int, int]] = {}
    gender_by_key: Dict[Tuple[str, str, str], List[Tuple[int, int, int]]] = {}
    mah_gender_jsonl = DEMO_CACHE_DIR / "nufusune_mahalle_gender_2025.jsonl"
    if mah_gender_jsonl.exists():
        with open(mah_gender_jsonl, "r", encoding="utf-8") as gf:
            for line in gf:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                pk = canonical_province_key(rec.get("province_slug", ""))
                dk = canonical_district_key(rec.get("district_slug", ""), pk)
                for r in rec.get("rows", []):
                    t_val = int(r["total"])
                    m_val = int(r["male"])
                    f_val = int(r["female"])
                    code = str(r.get("code") or "").strip()
                    if pk and code:
                        gender_by_prov_code[(pk, code)] = (t_val, m_val, f_val)
                    nk = normalize_settlement_key(r.get("name", ""))
                    if pk and dk and nk:
                        gender_by_key.setdefault((pk, dk, nk), []).append((t_val, m_val, f_val))
        print(f"  Mahalle cinsiyet önbelleği yüklendi: {len(gender_by_prov_code):,} (il+kod), {len(gender_by_key):,} (il+ilçe+ad)")

    golbasi_gender_map: Dict[str, Tuple[int, int]] = {}
    golbasi_age_groups = None
    if GOLBASI_DEMOGRAPHICS_FILE.exists():
        gd = json.loads(GOLBASI_DEMOGRAPHICS_FILE.read_text(encoding="utf-8"))
        golbasi_age_groups = gd.get("age_groups")
        for m in gd.get("neighborhoods", []):
            mk = normalize_settlement_key(m.get("name"))
            if mk and m.get("male") is not None and m.get("female") is not None:
                golbasi_gender_map[mk] = (int(m["male"]), int(m["female"]))

    if BUILDING_DB_FILE.exists():
        BUILDING_DB_FILE.unlink()

    conn = sqlite3.connect(str(BUILDING_DB_FILE))
    conn.execute("PRAGMA synchronous = OFF;")
    conn.execute("PRAGMA journal_mode = MEMORY;")
    conn.executescript(
        """
        CREATE TABLE provinces (
            province_key TEXT PRIMARY KEY,
            plate_code TEXT NOT NULL,
            name TEXT NOT NULL,
            year INTEGER NOT NULL,
            total INTEGER NOT NULL,
            male INTEGER,
            female INTEGER,
            share_of_turkey_pct REAL,
            area_km2 REAL NOT NULL,
            area_source TEXT NOT NULL,
            density_per_km2 REAL NOT NULL,
            median_age REAL,
            avg_household_size REAL,
            growth_rate_permille REAL
        );

        CREATE TABLE province_age_groups (
            province_key TEXT NOT NULL,
            group_key TEXT NOT NULL,
            label TEXT NOT NULL,
            year INTEGER NOT NULL,
            male INTEGER NOT NULL,
            female INTEGER NOT NULL,
            total INTEGER NOT NULL,
            PRIMARY KEY (province_key, group_key)
        );

        CREATE TABLE districts (
            province_key TEXT NOT NULL,
            district_key TEXT NOT NULL,
            province_name TEXT NOT NULL,
            name TEXT NOT NULL,
            year INTEGER NOT NULL,
            total INTEGER NOT NULL,
            male INTEGER,
            female INTEGER,
            area_km2 REAL NOT NULL,
            area_source TEXT NOT NULL,
            density_per_km2 REAL NOT NULL,
            growth_rate_permille REAL,
            share_of_province_pct REAL,
            PRIMARY KEY (province_key, district_key)
        );

        CREATE TABLE district_age_groups (
            province_key TEXT NOT NULL,
            district_key TEXT NOT NULL,
            group_key TEXT NOT NULL,
            label TEXT NOT NULL,
            year INTEGER NOT NULL,
            count INTEGER NOT NULL,
            PRIMARY KEY (province_key, district_key, group_key)
        );

        CREATE TABLE neighborhoods (
            id INTEGER PRIMARY KEY,
            province_key TEXT NOT NULL,
            district_key TEXT NOT NULL,
            norm_name TEXT NOT NULL,
            name TEXT NOT NULL,
            kind TEXT NOT NULL,
            tuik_code TEXT,
            year INTEGER NOT NULL,
            total INTEGER NOT NULL,
            male INTEGER,
            female INTEGER
        );

        CREATE TABLE meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """
    )

    print("4/6 İl, ilçe, yaş piramidi ve mahalle tabloları SQLite'a yazılıyor...")
    latest_year = int(gost_data["yillar"][-1])
    pir_year = int(pir_data["yillar"][-1])

    prov_batch = []
    prov_age_batch = []
    dist_batch = []
    hgm_dist_matched = 0
    gender_dist_matched = 0
    total_districts = 0

    for il in gost_data["iller"]:
        plate = il["kod"]
        prov_name = PROVINCE_FIX.get(il["ad"], il["ad"])
        pkey = canonical_province_key(prov_name)
        prov_total = int(il["nufus"][-1])
        pg = prov_gender_by_key.get(pkey, {})
        prov_male = pg.get("male")
        prov_female = pg.get("female")
        share_tr = pg.get("share_of_turkey_pct")

        if pkey in hgm_prov_areas and hgm_prov_areas[pkey] > 0:
            p_area = float(hgm_prov_areas[pkey])
            p_area_src = "HGM"
        else:
            p_area = float(il["alan_km2"])
            p_area_src = "OSM"

        p_density = round(prov_total / p_area, 1) if p_area > 0 else 0.0
        median_age = il.get("ortanca", [[None]])[0][-1]
        avg_hh = il.get("hanehalki", [None])[-1]
        growth = il.get("artis", [None])[-1]

        prov_batch.append((
            pkey, plate, prov_name, latest_year, prov_total, prov_male, prov_female,
            share_tr, round(p_area, 1), p_area_src, p_density, median_age, avg_hh, growth,
        ))

        p_pir = pir_data["piramit"].get(plate)
        if p_pir:
            e_latest = p_pir["E"][-1]
            k_latest = p_pir["K"][-1]
            for gkey, glabel, indices in AGE_BUCKET_SPEC:
                g_male = sum(int(e_latest[i]) for i in indices)
                g_female = sum(int(k_latest[i]) for i in indices)
                prov_age_batch.append((pkey, gkey, glabel, pir_year, g_male, g_female, g_male + g_female))

        for ilce in il.get("ilceler", []):
            total_districts += 1
            d_raw_name = ilce["ad"].strip()
            if d_raw_name == f"{prov_name} Merkez":
                d_disp_name = "Merkez"
            elif d_raw_name.startswith(f"{prov_name} "):
                d_disp_name = d_raw_name[len(prov_name) + 1:].strip()
            else:
                d_disp_name = d_raw_name
            dkey = canonical_district_key(d_raw_name, pkey)
            d_total = int(ilce["n"][-1])

            g_match = nufusu_dist_gender.get((pkey, dkey))
            d_male, d_female = (None, None)
            if g_match:
                _, m_val, f_val = g_match
                if abs((m_val + f_val) - d_total) <= 5:
                    d_total = m_val + f_val
                    d_male, d_female = m_val, f_val
                    gender_dist_matched += 1
                else:
                    d_male, d_female = m_val, f_val
                    gender_dist_matched += 1

            hgm_area = hgm_dist_areas.get((pkey, dkey))
            if hgm_area and hgm_area > 0:
                d_area = float(hgm_area)
                d_area_src = "HGM"
                hgm_dist_matched += 1
            else:
                d_area = float(ilce.get("alan_km2") or 1.0)
                d_area_src = "OSM"

            d_density = round(d_total / d_area, 1) if d_area > 0 else 0.0
            d_growth = ilce.get("artis", [None])[-1]
            d_share = round((d_total / prov_total) * 100.0, 2) if prov_total > 0 else 0.0

            dist_batch.append((
                pkey, dkey, prov_name, d_disp_name, latest_year, d_total, d_male, d_female,
                round(d_area, 1), d_area_src, d_density, d_growth, d_share,
            ))

    conn.executemany(
        "INSERT INTO provinces VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);",
        prov_batch,
    )
    conn.executemany(
        "INSERT INTO province_age_groups VALUES (?, ?, ?, ?, ?, ?, ?);",
        prov_age_batch,
    )
    conn.executemany(
        "INSERT INTO districts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);",
        dist_batch,
    )

    if golbasi_age_groups:
        age_year = int(golbasi_age_groups["year"])
        conn.executemany(
            "INSERT INTO district_age_groups VALUES (?, ?, ?, ?, ?, ?);",
            [
                ("ankara", "golbasi", g["key"], g["label"], age_year, int(g["count"]))
                for g in golbasi_age_groups.get("groups", [])
            ],
        )

    mah_batch = []
    gender_mah_matched = 0
    for idx, (pkey, dkey, nkey, disp_name, kind, tuik_code, total) in enumerate(all_settlements, start=1):
        male, female = (None, None)
        final_total = total

        g_match = None
        cand_code = gender_by_prov_code.get((pkey, tuik_code))
        if cand_code and abs(cand_code[0] - total) <= 25:
            g_match = cand_code

        if g_match is None:
            cands = gender_by_key.get((pkey, dkey, nkey), [])
            if cands:
                best = min(cands, key=lambda c: abs(c[0] - total))
                if abs(best[0] - total) <= 25:
                    g_match = best

        if g_match is not None:
            g_tot, g_m, g_f = g_match
            if g_m + g_f == g_tot:
                male, female = g_m, g_f
                final_total = g_tot
                gender_mah_matched += 1

        if male is None and pkey == "ankara" and dkey == "golbasi" and nkey in golbasi_gender_map:
            male, female = golbasi_gender_map[nkey]
            gender_mah_matched += 1

        mah_batch.append((idx, pkey, dkey, nkey, disp_name, kind, tuik_code, latest_year, final_total, male, female))

    conn.executemany("INSERT INTO neighborhoods VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);", mah_batch)

    print("5/6 Hızlı mahalle/ilçe arama indeksleri oluşturuluyor...")
    conn.execute("CREATE INDEX idx_mah_lookup ON neighborhoods(province_key, district_key, norm_name);")
    conn.execute("CREATE INDEX idx_mah_prov ON neighborhoods(province_key, norm_name);")

    meta_rows = {
        "built_at_utc": datetime.now(timezone.utc).isoformat(),
        "tuik_year": str(latest_year),
        "provinces_count": str(len(prov_batch)),
        "districts_count": str(total_districts),
        "hgm_area_matched_districts": str(hgm_dist_matched),
        "gender_matched_districts": str(gender_dist_matched),
        "neighborhoods_count": str(len(mah_batch)),
        "gender_matched_neighborhoods": str(gender_mah_matched),
    }
    conn.executemany("INSERT INTO meta VALUES (?, ?);", list(meta_rows.items()))
    conn.commit()
    conn.execute("PRAGMA journal_mode = DELETE;")
    conn.close()

    for attempt in range(3):
        try:
            BUILDING_DB_FILE.replace(FINAL_DB_FILE)
            break
        except PermissionError:
            time.sleep(0.6)

    db_mb = FINAL_DB_FILE.stat().st_size / (1024 * 1024)
    print(
        f"6/6 Tamamlandı ({time.time() - t0:.1f} sn) -> {FINAL_DB_FILE} ({db_mb:.2f} MB)\n"
        f"    İl: {len(prov_batch)} | İlçe: {total_districts} (HGM alan: {hgm_dist_matched}/{total_districts}, "
        f"Cinsiyet: {gender_dist_matched}/{total_districts}) | Mahalle/Köy: {len(mah_batch):,} "
        f"(Cinsiyet eşleşen: {gender_mah_matched:,}/{len(mah_batch):,})"
    )

if __name__ == "__main__":
    build_demographics_database()

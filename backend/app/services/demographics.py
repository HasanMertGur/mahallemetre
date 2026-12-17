import json
import re
import sqlite3
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from app.services.geo_admin import (
    canonical_district_key,
    canonical_province_key,
    resolve_admin_by_coords,
)
from app.services.scoring import resolve_province_for_coords

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
TURKEY_DEMO_DB_FILE = DATA_DIR / "turkey_demographics.db"
PROVINCE_DEMOGRAPHICS_FILE = DATA_DIR / "raw" / "turkey_provinces_demographics.json"
LEGACY_GOLBASI_FILE = DATA_DIR / "raw" / "golbasi_demographics.json"

TURKEY_LAT_MIN, TURKEY_LAT_MAX = 35.0, 43.0
TURKEY_LON_MIN, TURKEY_LON_MAX = 25.0, 45.5

TR_CHAR_MAP = str.maketrans({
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

def normalize_ascii_tr(text: Optional[str]) -> str:
    """Mahalle, köy ve ilçe adlarını büyük/küçük harf, Türkçe karakter ve idari eklerden arındırır."""
    if not text:
        return ""
    normalized = str(text).translate(TR_CHAR_MAP).lower().strip()
    normalized = re.sub(r"[.,;/\-_()]+", " ", normalized)
    normalized = re.sub(
        r"\b(?:mahallesi|mahalle|mah|mh|koyu|koy|beldesi|belde|bel|ilcesi|ilce)\b",
        " ",
        normalized,
    )
    return re.sub(r"\s+", " ", normalized).strip()

def calc_pct(part: Optional[int], whole: Optional[int], digits: int = 1) -> Optional[float]:
    """Bölünen sıfır veya None olduğunda hata vermeden yuvarlanmış yüzde hesaplar."""
    if part is None or whole is None or whole <= 0:
        return None
    return round((part / whole) * 100.0, digits)

def _get_demo_conn() -> Optional[sqlite3.Connection]:
    """turkey_demographics.db veritabanına salt-okunur (thread-safe) SQLite bağlantısı açar."""
    if not TURKEY_DEMO_DB_FILE.exists():
        return None
    conn = sqlite3.connect(f"file:{TURKEY_DEMO_DB_FILE}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn

def _looks_like_settlement_name(text: Optional[str]) -> bool:
    """Nominatim küçük illerde 'city_district' alanına mahalle adını koyabildiği için bunu tespit eder."""
    if not text:
        return False
    low = str(text).translate(TR_CHAR_MAP).lower()
    return bool(re.search(r"\b(?:mahallesi|mahalle|mah|mh|koyu|koy)\b", low))

def _resolve_target_admin(
    conn: sqlite3.Connection,
    province: Optional[str],
    district: Optional[str],
    lat: Optional[float],
    lon: Optional[float],
) -> Tuple[Optional[str], Optional[str]]:
    """
    Konumun hangi il ve ilçeye ait olduğunu öncelikle çevrimdışı 973 ilçe sınır poligonundan,
    koordinat yoksa veya sınır dışındaysa verilen il/ilçe metinlerinden kesin olarak belirler.
    """
    prov_key: Optional[str] = None
    dist_key: Optional[str] = None

    if lat is not None and lon is not None:
        admin = resolve_admin_by_coords(lat, lon)
        if admin:
            prov_key = admin["province_key"]
            dist_key = admin["district_key"]

    if not prov_key and province:
        cand_p = canonical_province_key(province)
        row = conn.execute(
            "SELECT province_key FROM provinces WHERE province_key = ?", (cand_p,)
        ).fetchone()
        if row:
            prov_key = row["province_key"]

    if not prov_key and lat is not None and lon is not None:
        prov_key = resolve_province_for_coords(lat, lon, province).get("key")

    if prov_key and not dist_key and district and not _looks_like_settlement_name(district):
        cand_d = canonical_district_key(district, prov_key)
        if cand_d:
            drow = conn.execute(
                "SELECT district_key FROM districts WHERE province_key = ? AND district_key = ?",
                (prov_key, cand_d),
            ).fetchone()
            if drow:
                dist_key = drow["district_key"]

    return prov_key, dist_key

def _find_scoped_neighborhood(
    conn: sqlite3.Connection,
    prov_key: str,
    dist_key: str,
    neighborhood: Optional[str],
    district: Optional[str],
    label: Optional[str],
) -> Optional[sqlite3.Row]:
    """
    Mahalle veya köy kaydını SADECE ilgili (il, ilçe) kapsamı içinde arar.
    Böylece Ankara/Çankaya Bahçelievler ile Ankara/Gölbaşı Bahçelievler ya da İstanbul Bahçelievler asla karışmaz!
    """
    rows = conn.execute(
        """
        SELECT name, kind, norm_name, year, total, male, female
        FROM neighborhoods
        WHERE province_key = ? AND district_key = ?
        ORDER BY CASE WHEN kind = 'Mahalle' THEN 0 ELSE 1 END, total DESC
        """,
        (prov_key, dist_key),
    ).fetchall()

    if not rows:
        return None

    exact_map: Dict[str, sqlite3.Row] = {}
    for r in rows:
        exact_map.setdefault(r["norm_name"], r)

    candidates = [neighborhood]
    if district and _looks_like_settlement_name(district):
        candidates.append(district)

    for raw in candidates:
        nkey = normalize_ascii_tr(raw)
        if nkey and nkey in exact_map:
            return exact_map[nkey]

    if label:
        for seg in label.split(","):
            skey = normalize_ascii_tr(seg)
            if skey and skey in exact_map:
                return exact_map[skey]

        norm_label = normalize_ascii_tr(label)
        if norm_label:
            sorted_keys = sorted(exact_map.keys(), key=len, reverse=True)
            for k in sorted_keys:
                if len(k) >= 3 and re.search(rf"\b{re.escape(k)}\b", norm_label):
                    return exact_map[k]

    return None

def get_demographics_report(
    neighborhood: Optional[str] = None,
    district: Optional[str] = None,
    province: Optional[str] = None,
    label: Optional[str] = None,
    lat: Optional[float] = None,
    lon: Optional[float] = None,
) -> Dict:
    """
    Türkiye'nin 81 ili, 973 ilçesi ve ~50.400 mahalle/köyü için resmi TÜİK ADNKS + HGM demografi raporunu üretir:
      - İl özeti (nüfus, cinsiyet, yoğunluk, ortanca yaş, ortalama hanehalkı büyüklüğü)
      - İlçe özeti (nüfus, erkek/kadın dağılımı, HGM yüzölçümü ve nüfus yoğunluğu kişi/km²)
      - Mahalle veya köy nüfusu (ilçe nüfusundaki payı ve varsa mahalle cinsiyet dağılımı)
      - Yaş grubu dağılımı (ilçe kırılımı varsa ilçe düzeyi, yoksa bulunduğu ilin 2025 TÜİK yaş piramidi)
    """
    if lat is not None and lon is not None:
        if not (TURKEY_LAT_MIN <= lat <= TURKEY_LAT_MAX and TURKEY_LON_MIN <= lon <= TURKEY_LON_MAX):
            return {
                "available": False,
                "message": "Seçilen koordinat Türkiye sınırları dışında kalıyor.",
            }

    conn = _get_demo_conn()
    if conn is None:
        return _legacy_fallback_demographics(province, district, neighborhood, label, lat, lon)

    try:
        prov_key, dist_key = _resolve_target_admin(conn, province, district, lat, lon)
        if not prov_key:
            return {
                "available": False,
                "message": "Bu konum için TÜİK demografi kaydı eşleştirilemedi.",
            }

        prow = conn.execute("SELECT * FROM provinces WHERE province_key = ?", (prov_key,)).fetchone()
        if not prow:
            return {
                "available": False,
                "message": "Bu il için TÜİK demografi kaydı bulunamadı.",
            }

        p_total = int(prow["total"])
        p_male = int(prow["male"]) if prow["male"] is not None else None
        p_female = int(prow["female"]) if prow["female"] is not None else None
        province_summary = {
            "key": prow["province_key"],
            "province": prow["name"],
            "year": int(prow["year"]),
            "total": p_total,
            "male": p_male,
            "female": p_female,
            "male_pct": calc_pct(p_male, p_total),
            "female_pct": calc_pct(p_female, p_total),
            "share_of_turkey_pct": prow["share_of_turkey_pct"],
            "area_km2": prow["area_km2"],
            "density_per_km2": prow["density_per_km2"],
            "median_age": prow["median_age"],
            "avg_household_size": prow["avg_household_size"],
            "growth_rate_permille": prow["growth_rate_permille"],
        }

        district_payload = None
        neighborhood_payload = None
        age_groups_payload = None

        if dist_key:
            drow = conn.execute(
                "SELECT * FROM districts WHERE province_key = ? AND district_key = ?",
                (prov_key, dist_key),
            ).fetchone()
            if drow:
                d_total = int(drow["total"])
                d_male = int(drow["male"]) if drow["male"] is not None else None
                d_female = int(drow["female"]) if drow["female"] is not None else None
                district_payload = {
                    "province": drow["province_name"],
                    "name": drow["name"],
                    "year": int(drow["year"]),
                    "total": d_total,
                    "male": d_male,
                    "female": d_female,
                    "male_pct": calc_pct(d_male, d_total),
                    "female_pct": calc_pct(d_female, d_total),
                    "area_km2": drow["area_km2"],
                    "area_source": drow["area_source"],
                    "density_per_km2": drow["density_per_km2"],
                    "growth_rate_permille": drow["growth_rate_permille"],
                    "share_of_province_pct": drow["share_of_province_pct"],
                }

                mrow = _find_scoped_neighborhood(conn, prov_key, dist_key, neighborhood, district, label)
                if mrow:
                    m_total = int(mrow["total"])
                    m_male = int(mrow["male"]) if mrow["male"] is not None else None
                    m_female = int(mrow["female"]) if mrow["female"] is not None else None
                    neighborhood_payload = {
                        "name": mrow["name"],
                        "kind": mrow["kind"],
                        "year": int(mrow["year"]),
                        "total": m_total,
                        "male": m_male,
                        "female": m_female,
                        "male_pct": calc_pct(m_male, m_total),
                        "female_pct": calc_pct(m_female, m_total),
                        "share_of_district_pct": calc_pct(m_total, d_total),
                    }

                d_ages = conn.execute(
                    "SELECT group_key, label, year, count FROM district_age_groups WHERE province_key = ? AND district_key = ?",
                    (prov_key, dist_key),
                ).fetchall()
                if d_ages:
                    age_ref = sum(int(r["count"]) for r in d_ages)
                    age_groups_payload = {
                        "scope": "district",
                        "scope_label": f"{drow['name']} İlçesi",
                        "year": int(d_ages[0]["year"]),
                        "total_reference": age_ref,
                        "groups": [
                            {
                                "key": r["group_key"],
                                "label": r["label"],
                                "count": int(r["count"]),
                                "pct": calc_pct(int(r["count"]), age_ref),
                            }
                            for r in d_ages
                        ],
                    }

        if age_groups_payload is None:
            p_ages = conn.execute(
                "SELECT group_key, label, year, total FROM province_age_groups WHERE province_key = ?",
                (prov_key,),
            ).fetchall()
            if p_ages:
                age_ref = sum(int(r["total"]) for r in p_ages)
                age_groups_payload = {
                    "scope": "province",
                    "scope_label": f"{prow['name']} İli",
                    "year": int(p_ages[0]["year"]),
                    "total_reference": age_ref,
                    "groups": [
                        {
                            "key": r["group_key"],
                            "label": r["label"],
                            "count": int(r["total"]),
                            "pct": calc_pct(int(r["total"]), age_ref),
                        }
                        for r in p_ages
                    ],
                }

        return {
            "available": True,
            "province_summary": province_summary,
            "district": district_payload,
            "neighborhood": neighborhood_payload,
            "age_groups": age_groups_payload,
            "sources": {
                "population": f"TÜİK ADNKS ({prow['year']})",
                "area": (
                    "Harita Genel Müdürlüğü (2026)"
                    if district_payload and district_payload.get("area_source") == "HGM"
                    else "OpenStreetMap idari sınırları"
                ),
            },
        }
    finally:
        conn.close()

def _legacy_fallback_demographics(
    province: Optional[str],
    district: Optional[str],
    neighborhood: Optional[str],
    label: Optional[str],
    lat: Optional[float],
    lon: Optional[float],
) -> Dict:
    """turkey_demographics.db bulunamazsa en azından 81 il özet JSON dosyasını dönen güvenli yedek."""
    if PROVINCE_DEMOGRAPHICS_FILE.exists():
        try:
            raw = json.loads(PROVINCE_DEMOGRAPHICS_FILE.read_text(encoding="utf-8"))
            by_key = {p["key"]: p for p in raw.get("provinces", []) if p.get("key")}
            pkey = canonical_province_key(province) if province else ""
            if pkey not in by_key and lat is not None and lon is not None:
                pkey = resolve_province_for_coords(lat, lon, province).get("key", "")
            if pkey in by_key:
                return {
                    "available": True,
                    "province_summary": by_key[pkey],
                    "district": None,
                    "neighborhood": None,
                    "age_groups": None,
                    "detail_note": "Yerel demografi veritabanı bulunamadığı için yalnızca il özeti gösteriliyor.",
                    "sources": {"province": raw.get("source", "TÜİK ADNKS (2025)")},
                }
        except Exception:
            pass
    return {
        "available": False,
        "message": "Bu konum için TÜİK demografi kaydı eşleştirilemedi.",
    }

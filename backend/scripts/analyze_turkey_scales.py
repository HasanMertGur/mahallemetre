from collections import Counter
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import random
import sqlite3
import sys
import time
from typing import Dict, List, Tuple

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from app.services.geo_admin import get_all_districts_meta, resolve_admin_by_coords
from app.services.scoring import (
    BASE_TURKEY_TARGETS,
    FULL_RATIO,
    SATURATION_K,
    TARGET_MULTIPLIER_BOUNDS,
    calculate_effective_count,
)

DB_FILE = BACKEND_DIR / "data" / "turkey_pois.db"
CITY_CENTERS_FILE = BACKEND_DIR / "data" / "raw" / "turkey_city_centers.json"
SCALES_OUTPUT_FILE = BACKEND_DIR / "data" / "turkey_scales.json"

CATEGORIES = ["transit", "health", "daily", "green", "sports", "education", "social"]

def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return r * 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))

def percentile(values: List[float], q: float) -> float:
    """Sıralı listeden q yüzdelik (ör. 0.75 = P75) değerini döndürür."""
    if not values:
        return 0.0
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int((len(s) - 1) * q)))
    return float(s[idx])

def query_effective_counts(
    conn: sqlite3.Connection, lat: float, lon: float, radius: float = 600.0
) -> Tuple[int, Dict[str, float]]:
    """Verilen hücre merkezinin 600 m çevresindeki tüm mekanları R-Tree'den çekip 7 kategori etkin sayısını döndürür."""
    dlat = radius / 111320.0
    dlon = radius / (111320.0 * max(0.2, math.cos(math.radians(lat))))
    rows = conn.execute(
        """
        SELECT p.name, p.category, p.lat, p.lon, p.area_m2, p.tags_json
        FROM pois_rtree r
        JOIN pois p ON p.id = r.id
        WHERE r.min_lat >= ? AND r.max_lat <= ?
          AND r.min_lon >= ? AND r.max_lon <= ?
        """,
        (lat - dlat, lat + dlat, lon - dlon, lon + dlon),
    ).fetchall()

    grouped: Dict[str, List[Tuple[Dict, float]]] = {c: [] for c in CATEGORIES}
    total_raw = 0
    for name, cat, plat, plon, area_m2, tags_json in rows:
        if cat not in grouped:
            continue
        dist = haversine(lat, lon, plat, plon)
        if dist <= radius:
            total_raw += 1
            poi = {
                "name": name,
                "category": cat,
                "lat": plat,
                "lon": plon,
                "area_m2": area_m2,
                "tags": json.loads(tags_json),
            }
            grouped[cat].append((poi, dist))

    return total_raw, {cat: calculate_effective_count(cat, grouped[cat]) for cat in CATEGORIES}

def clamp_target(cat: str, mult: float) -> float:
    """İnsan beklentisi tabanını izin verilen göreceli çarpan sınırları içinde ölçekler."""
    lo, hi = TARGET_MULTIPLIER_BOUNDS[cat]
    clamped_mult = min(hi, max(lo, mult))
    return round(BASE_TURKEY_TARGETS[cat] * clamped_mult, 2)

def is_transit_sparse(transit_cnt: int, total_cnt: int) -> bool:
    """
    Bir ilçe/ilin OSM'de resmi belediye otobüsü/metro/tramvay durağı verisinin yok veya çok seyrek
    olup olmadığını belirler (dolmuş ağırlıklı küçük yerleşimleri ayırmak için kullanılır).
    """
    ratio = transit_cnt / max(1, total_cnt)
    return transit_cnt < 12 or (transit_cnt < 25 and ratio < 0.04)

def analyze_all_scales():
    t0 = time.time()
    cities = json.loads(CITY_CENTERS_FILE.read_text(encoding="utf-8"))
    city_name_by_key = {c["key"]: c["province"] for c in cities if c.get("key")}
    all_districts_meta = get_all_districts_meta()
    assert len(all_districts_meta) >= 950, f"geo_admin ilçe sayısı düşük: {len(all_districts_meta)}"

    conn = sqlite3.connect(f"file:{DB_FILE}?mode=ro", uri=True)

    print("0/4 İl ve ilçe bazlı toplu taşıma durak yoğunluğu hesaplanıyor...")
    prov_total_counts: Counter = Counter()
    prov_transit_counts: Counter = Counter()
    dist_total_counts: Counter = Counter()
    dist_transit_counts: Counter = Counter()

    for p_cat, p_lat, p_lon in conn.execute("SELECT category, lat, lon FROM pois"):
        adm = resolve_admin_by_coords(float(p_lat), float(p_lon))
        if not adm:
            continue
        pk = adm["province_key"]
        comp_k = f"{pk}:{adm['district_key']}"
        prov_total_counts[pk] += 1
        dist_total_counts[comp_k] += 1
        if p_cat == "transit":
            prov_transit_counts[pk] += 1
            dist_transit_counts[comp_k] += 1

    print("1/4 ~1 km mekansal yerleşim ızgara hücreleri çıkarılıyor (n>=2 tümü & n>=6 kent)...")
    grid_rows = conn.execute(
        """
        SELECT AVG(lat) AS clat, AVG(lon) AS clon, COUNT(*) AS n
        FROM pois
        GROUP BY ROUND(lat, 2), ROUND(lon, 2)
        HAVING n >= 2
        """
    ).fetchall()
    print(f"  Toplam yerleşim hücresi (n>=2): {len(grid_rows):,} | Kent hücresi (n>=6): {sum(1 for r in grid_rows if r[2] >= 6):,}")

    dist_all_cells: Dict[str, List[Tuple[float, float]]] = {}
    dist_urban_cells: Dict[str, List[Tuple[float, float]]] = {}
    prov_urban_cells: Dict[str, List[Tuple[float, float]]] = {k: [] for k in city_name_by_key}

    for clat, clon, cnt in grid_rows:
        admin = resolve_admin_by_coords(float(clat), float(clon))
        if not admin:
            continue
        pk = admin["province_key"]
        comp_key = f"{pk}:{admin['district_key']}"
        dist_all_cells.setdefault(comp_key, []).append((float(clat), float(clon)))
        if int(cnt) >= 6:
            dist_urban_cells.setdefault(comp_key, []).append((float(clat), float(clon)))
            if pk in prov_urban_cells:
                prov_urban_cells[pk].append((float(clat), float(clon)))

    print("2/4 İl ve ilçe hücrelerinin 600 m etkin yoğunluk dağılımları hesaplanıyor...")
    random.seed(42)
    dist_samples: Dict[str, Dict[str, List[float]]] = {}
    prov_all_samples: Dict[str, Dict[str, List[float]]] = {k: {c: [] for c in CATEGORIES} for k in city_name_by_key}
    prov_urban_samples: Dict[str, Dict[str, List[float]]] = {k: {c: [] for c in CATEGORIES} for k in city_name_by_key}

    nat_pool: Dict[str, List[float]] = {c: [] for c in CATEGORIES}
    eff_cache: Dict[Tuple[float, float], Dict[str, float]] = {}

    def cached_qeff(lat: float, lon: float) -> Dict[str, float]:
        key = (lat, lon)
        if key not in eff_cache:
            _, eff = query_effective_counts(conn, lat, lon, radius=600.0)
            eff_cache[key] = eff
        return eff_cache[key]

    for pk, u_cells in prov_urban_cells.items():
        if not u_cells:
            continue
        pick = random.sample(u_cells, min(100, len(u_cells)))
        for clat, clon in pick:
            eff = cached_qeff(clat, clon)
            for c in CATEGORIES:
                nat_pool[c].append(eff[c])
                prov_urban_samples[pk][c].append(eff[c])

    for dmeta in all_districts_meta:
        pkey = dmeta["province_key"]
        dkey = dmeta["district_key"]
        comp_key = f"{pkey}:{dkey}"
        u_cells = dist_urban_cells.get(comp_key, [])
        a_cells = dist_all_cells.get(comp_key, [])
        source_cells = u_cells if len(u_cells) >= 8 else a_cells

        if not source_cells:
            dist_samples[comp_key] = {c: [] for c in CATEGORIES}
            continue

        picked = random.sample(source_cells, 45) if len(source_cells) > 45 else source_cells
        d_vals: Dict[str, List[float]] = {c: [] for c in CATEGORIES}
        for clat, clon in picked:
            eff = cached_qeff(clat, clon)
            for c in CATEGORIES:
                d_vals[c].append(eff[c])
                prov_all_samples[pkey][c].append(eff[c])
        dist_samples[comp_key] = d_vals

    conn.close()
    print(f"  Toplam {len(eff_cache):,} benzersiz 1 km yerleşim hücresi 600 m analizinden geçirildi.")

    print("3/4 Empirical Bayes sönümleme ile 81 İl ve 973 İlçe hedefleri kalibre ediliyor...")
    nat_p75: Dict[str, float] = {c: max(1.0, percentile(nat_pool[c], 0.75)) for c in CATEGORIES}
    turkey_scales: Dict[str, float] = {c: round(BASE_TURKEY_TARGETS[c], 2) for c in CATEGORIES}

    provinces_out: Dict[str, Dict] = {}
    prov_p75_map: Dict[str, Dict[str, float]] = {}

    for pkey, p_name in sorted(city_name_by_key.items()):
        u_dict = prov_urban_samples.get(pkey, {c: [] for c in CATEGORIES})
        a_dict = prov_all_samples.get(pkey, {c: [] for c in CATEGORIES})
        cdict = u_dict if len(u_dict["transit"]) >= 15 else a_dict
        n_p = len(cdict["transit"])

        eb_weight = n_p / (n_p + 10.0) if n_p > 0 else 0.0
        p_scales: Dict[str, float] = {}
        p_p75: Dict[str, float] = {}

        for c in CATEGORIES:
            raw_p75 = percentile(cdict[c], 0.75) if n_p > 0 else nat_p75[c]
            shrunk_p75 = eb_weight * raw_p75 + (1.0 - eb_weight) * nat_p75[c]
            p_p75[c] = shrunk_p75
            rel_mult = ((shrunk_p75 + 0.5) / (nat_p75[c] + 0.5)) ** 0.50
            p_scales[c] = clamp_target(c, rel_mult)

        prov_p75_map[pkey] = p_p75
        p_tot_cnt = int(prov_total_counts[pkey])
        p_tr_cnt = int(prov_transit_counts[pkey])
        provinces_out[pkey] = {
            "province": p_name,
            "sample_count": n_p,
            "total_pois": p_tot_cnt,
            "transit_pois": p_tr_cnt,
            "transit_sparse": is_transit_sparse(p_tr_cnt, p_tot_cnt),
            "scales": p_scales,
        }

    districts_out: Dict[str, Dict] = {}
    for dmeta in all_districts_meta:
        pkey = dmeta["province_key"]
        dkey = dmeta["district_key"]
        comp_key = f"{pkey}:{dkey}"
        cdict = dist_samples.get(comp_key, {c: [] for c in CATEGORIES})
        n_d = len(cdict["transit"])
        parent_p75 = prov_p75_map.get(pkey, nat_p75)

        eb_weight = n_d / (n_d + 8.0) if n_d > 0 else 0.0
        d_scales: Dict[str, float] = {}
        for c in CATEGORIES:
            raw_d_p75 = percentile(cdict[c], 0.75) if n_d > 0 else parent_p75[c]
            shrunk_d_p75 = eb_weight * raw_d_p75 + (1.0 - eb_weight) * parent_p75[c]
            rel_mult = ((shrunk_d_p75 + 0.5) / (nat_p75[c] + 0.5)) ** 0.50
            d_scales[c] = clamp_target(c, rel_mult)

        d_tot_cnt = int(dist_total_counts[comp_key])
        d_tr_cnt = int(dist_transit_counts[comp_key])
        districts_out[comp_key] = {
            "province_key": pkey,
            "province": dmeta["province_name"],
            "district_key": dkey,
            "district": dmeta["district_name"],
            "sample_count": n_d,
            "total_pois": d_tot_cnt,
            "transit_pois": d_tr_cnt,
            "transit_sparse": is_transit_sparse(d_tr_cnt, d_tot_cnt),
            "scales": d_scales,
        }

    output = {
        "built_at_utc": datetime.now(timezone.utc).isoformat(),
        "method": "Human-Anchored Base (K=ln(5), full=2.0) + Urban 1km Grid P75 + Empirical Bayes Shrinkage (81 Provinces, 973 Districts)",
        "curve_params": {
            "k": round(SATURATION_K, 6),
            "full_ratio": FULL_RATIO,
        },
        "multiplier_bounds": {k: list(v) for k, v in TARGET_MULTIPLIER_BOUNDS.items()},
        "nat_p75_reference": {k: round(v, 2) for k, v in nat_p75.items()},
        "turkey": turkey_scales,
        "provinces": provinces_out,
        "districts": districts_out,
    }
    SCALES_OUTPUT_FILE.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"4/4 Tamamlandı ({time.time() - t0:.1f} sn) -> {SCALES_OUTPUT_FILE}")
    print("  Türkiye Geneli Taban Hedefler:", turkey_scales)
    print("  Ulusal Kentsel P75 Referansı:", output["nat_p75_reference"])
    for sample_p in ["istanbul", "ankara", "izmir", "trabzon", "bayburt", "cankiri"]:
        p = provinces_out[sample_p]
        print(f"  İl   {p['province']:10s} (n={p['sample_count']:3d}): {p['scales']}")
    for sample_d in ["istanbul:kadikoy", "ankara:cankaya", "ankara:golbasi", "trabzon:ortahisar", "bayburt:merkez", "cankiri:merkez"]:
        d = districts_out.get(sample_d)
        if d:
            print(f"  İlçe {d['district']:10s} (n={d['sample_count']:3d}): {d['scales']}")

if __name__ == "__main__":
    analyze_all_scales()

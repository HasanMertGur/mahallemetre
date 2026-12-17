from collections import Counter
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import sqlite3
import sys
import time
from typing import Dict, List, Optional, Tuple
import osmium

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from app.services.spatial import (
    calculate_polygon_area_m2,
    categorize_poi,
    haversine_distance,
    resolve_poi_name,
)

PBF_FILE = BACKEND_DIR / "data" / "raw" / "turkey-latest.osm.pbf"
CITY_CENTERS_FILE = BACKEND_DIR / "data" / "raw" / "turkey_city_centers.json"
FINAL_DB_FILE = BACKEND_DIR / "data" / "turkey_pois.db"
BUILDING_DB_FILE = BACKEND_DIR / "data" / "turkey_pois_building.db"

BATCH_SIZE = 5000

FAST_SKIP_SINGLE_KEYS = {"building", "source", "addr:housenumber", "created_by", "natural"}

GENERIC_EDU_NAMES = {
    "Okul Alanı",
    "Eğitim Kurumu",
    "Anaokulu / Kreş",
    "Üniversite Alanı",
    "Kolej / Yüksekokul",
}

RE_UNI_INDICATOR = re.compile(
    r"(?:üniversite|fakülte|enstitü|bölümü|yüksekokul|rektörlük|dekanlık|yadyo|\bodtü\b|\bitü\b|\bytü\b|\bktü\b|\bbau\b|\bhacettepe\b|\bbilkent\b|\bboğaziçi\b)"
)
RE_UNI_SUBUNIT = re.compile(
    r"(?:fakülte|bölümü|blok\b|dekanlık|enstitü|ofisi|daire\b|yüksekokul|hazırlık|confucius|international|kuluçka)"
)
RE_UNI_BRAND = re.compile(r"^(.+?\büniversitesi)\b", re.IGNORECASE)
UNI_ACRONYMS = ("ODTÜ", "İTÜ", "YTÜ", "KTÜ", "BAU", "TOBB ETÜ")

TR_KEY_MAP = str.maketrans({
    "İ": "i", "I": "i", "ı": "i", "i": "i",
    "Ş": "s", "ş": "s",
    "Ğ": "g", "ğ": "g",
    "Ü": "u", "ü": "u",
    "Ö": "o", "ö": "o",
    "Ç": "c", "ç": "c",
    "Â": "a", "â": "a",
})

def _norm_tr_ascii(text: str) -> str:
    s = text.translate(TR_KEY_MAP).lower().strip()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()

def _extract_uni_brand(name: str) -> Tuple[Optional[str], Optional[str]]:
    """'Atılım Üniversitesi Hukuk Fakültesi' -> ('atilim universitesi', 'Atılım Üniversitesi')."""
    if not name:
        return None, None
    m = RE_UNI_BRAND.match(name.strip())
    if m:
        disp = m.group(1).strip()
        return _norm_tr_ascii(disp), disp
    up = name.replace("i", "İ").replace("ı", "I").upper()
    for acr in UNI_ACRONYMS:
        if re.search(rf"(?<![A-ZÇĞİÖŞÜ]){re.escape(acr)}(?![A-ZÇĞİÖŞÜ])", up):
            return _norm_tr_ascii(acr), acr
    return None, None

class _UnionFind:
    """Küme birleştirme (Union-Find) veri yapısı."""
    def __init__(self, n: int):
        self.parent = list(range(n))

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra

def deduplicate_education_pois(conn: sqlite3.Connection) -> Dict[str, int]:
    """
    Eğitim kategorisindeki iki ana gürültü kaynağını temizler:
      A) Üniversite Kampüs Birleştirme: Aynı kampüs içindeki fakülte/bölüm/idari binaları
         (450 m içi veya aynı üniversite markası altında 750 m içi) tek bir kampüs noktasında toplar.
      B) Okul Bahçesi Tekilleştirme: Aynı okul bahçesindeki 90 m içi isimsiz 'Okul Alanı'
         veya aynı isimli mükerrer bina/nokta kayıtlarını tek gerçek okul kaydına indirger.
    """
    rows = conn.execute(
        "SELECT id, osm_id, osm_type, name, lat, lon, area_m2, tags_json FROM pois WHERE category = 'education'"
    ).fetchall()

    before_count = len(rows)
    if before_count == 0:
        return {"before": 0, "after": 0, "uni_merged": 0, "school_merged": 0}

    records: List[Dict] = []
    for row_id, osm_id, osm_type, name, lat, lon, area_m2, tags_json in rows:
        tags = json.loads(tags_json) if tags_json else {}
        raw_name = (tags.get("name") or "").strip()
        is_unnamed = (not raw_name) or (name in GENERIC_EDU_NAMES)
        nl = name.replace("İ", "i").replace("I", "ı").lower().strip()
        is_uni = (tags.get("amenity") == "university") or bool(RE_UNI_INDICATOR.search(nl))
        brand_key, brand_disp = _extract_uni_brand(name) if is_uni and not is_unnamed else (None, None)
        records.append({
            "id": int(row_id),
            "osm_id": int(osm_id),
            "osm_type": osm_type,
            "name": name,
            "lat": float(lat),
            "lon": float(lon),
            "area_m2": float(area_m2) if area_m2 is not None else None,
            "is_unnamed": is_unnamed,
            "norm_name": "" if is_unnamed else _norm_tr_ascii(name),
            "is_uni": is_uni,
            "is_clean_uni": is_uni and (not is_unnamed) and (not RE_UNI_SUBUNIT.search(nl)),
            "brand_key": brand_key,
            "brand_disp": brand_disp,
        })

    ids_to_delete: List[int] = []
    updates_pois: List[Tuple[str, float, float, Optional[float], int]] = []
    updates_rtree: List[Tuple[float, float, float, float, int]] = []

    uni_records = [r for r in records if r["is_uni"]]
    uni_uf = _UnionFind(len(uni_records))
    uni_grid: Dict[Tuple[int, int], List[int]] = {}
    cell_step = 0.007

    for idx, rec in enumerate(uni_records):
        gx = int(math.floor(rec["lat"] / cell_step))
        gy = int(math.floor(rec["lon"] / cell_step))
        uni_grid.setdefault((gx, gy), []).append(idx)

    for idx, r1 in enumerate(uni_records):
        gx = int(math.floor(r1["lat"] / cell_step))
        gy = int(math.floor(r1["lon"] / cell_step))
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for j in uni_grid.get((gx + dx, gy + dy), ()):
                    if j <= idx:
                        continue
                    r2 = uni_records[j]
                    dist = haversine_distance(r1["lat"], r1["lon"], r2["lat"], r2["lon"])
                    same_brand = bool(r1["brand_key"] and r1["brand_key"] == r2["brand_key"])
                    either_subunit = (not r1["is_clean_uni"]) or (not r2["is_clean_uni"])
                    if dist <= 650.0 or (same_brand and dist <= 900.0) or (either_subunit and dist <= 750.0):
                        uni_uf.union(idx, j)

    uni_clusters: Dict[int, List[Dict]] = {}
    for idx, rec in enumerate(uni_records):
        uni_clusters.setdefault(uni_uf.find(idx), []).append(rec)

    uni_merged = 0
    for cluster in uni_clusters.values():
        if len(cluster) < 2:
            continue

        rep = max(
            cluster,
            key=lambda r: (
                1 if r["is_clean_uni"] else 0,
                0 if r["is_unnamed"] else 1,
                1 if r["osm_type"] == "way" else 0,
                r["area_m2"] or 0.0,
            ),
        )
        brands = [r["brand_disp"] for r in cluster if r["brand_disp"]]
        best_brand = Counter(brands).most_common(1)[0][0] if brands else None

        new_name = rep["name"]
        new_lat, new_lon = rep["lat"], rep["lon"]
        max_area = max((r["area_m2"] for r in cluster if r["area_m2"] is not None), default=None)

        if not (rep["is_clean_uni"] and rep["osm_type"] == "way" and (rep["area_m2"] or 0.0) >= 8000.0):
            new_lat = sum(r["lat"] for r in cluster) / len(cluster)
            new_lon = sum(r["lon"] for r in cluster) / len(cluster)
            if not rep["is_clean_uni"] and best_brand:
                new_name = f"{best_brand} Kampüsü"

        updates_pois.append((new_name, new_lat, new_lon, max_area, rep["id"]))
        updates_rtree.append((new_lat, new_lat, new_lon, new_lon, rep["id"]))
        for item in cluster:
            if item["id"] != rep["id"]:
                ids_to_delete.append(item["id"])
                uni_merged += 1

    school_records = [r for r in records if not r["is_uni"]]
    sch_uf = _UnionFind(len(school_records))
    sch_grid: Dict[Tuple[int, int], List[int]] = {}
    sch_step = 0.0012

    for idx, rec in enumerate(school_records):
        gx = int(math.floor(rec["lat"] / sch_step))
        gy = int(math.floor(rec["lon"] / sch_step))
        sch_grid.setdefault((gx, gy), []).append(idx)

    for idx, r1 in enumerate(school_records):
        gx = int(math.floor(r1["lat"] / sch_step))
        gy = int(math.floor(r1["lon"] / sch_step))
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for j in sch_grid.get((gx + dx, gy + dy), ()):
                    if j <= idx:
                        continue
                    r2 = school_records[j]
                    dist = haversine_distance(r1["lat"], r1["lon"], r2["lat"], r2["lon"])
                    if dist > 90.0:
                        continue

                    n1, n2 = r1["norm_name"], r2["norm_name"]
                    same_school = (
                        r1["is_unnamed"]
                        or r2["is_unnamed"]
                        or (n1 == n2)
                        or (min(len(n1), len(n2)) >= 10 and (n1 in n2 or n2 in n1))
                    )
                    if same_school:
                        sch_uf.union(idx, j)

    sch_clusters: Dict[int, List[Dict]] = {}
    for idx, rec in enumerate(school_records):
        sch_clusters.setdefault(sch_uf.find(idx), []).append(rec)

    school_merged = 0
    for cluster in sch_clusters.values():
        if len(cluster) < 2:
            continue
        rep = max(
            cluster,
            key=lambda r: (
                0 if r["is_unnamed"] else 1,
                1 if r["osm_type"] == "way" else 0,
                r["area_m2"] or 0.0,
                -len(r["name"]),
            ),
        )
        for item in cluster:
            if item["id"] != rep["id"]:
                ids_to_delete.append(item["id"])
                school_merged += 1

    if updates_pois:
        conn.executemany(
            "UPDATE pois SET name = ?, lat = ?, lon = ?, area_m2 = ? WHERE id = ?",
            updates_pois,
        )
        conn.executemany(
            "UPDATE pois_rtree SET min_lat = ?, max_lat = ?, min_lon = ?, max_lon = ? WHERE id = ?",
            updates_rtree,
        )

    if ids_to_delete:
        del_params = [(rid,) for rid in ids_to_delete]
        conn.executemany("DELETE FROM pois WHERE id = ?", del_params)
        conn.executemany("DELETE FROM pois_rtree WHERE id = ?", del_params)

    conn.commit()
    after_count = int(conn.execute("SELECT COUNT(*) FROM pois WHERE category = 'education'").fetchone()[0])
    print(
        f"Eğitim tekilleştirme: {before_count:,} -> {after_count:,} "
        f"(Kampüs/fakülte birleşen: {uni_merged:,}, mükerrer okul: {school_merged:,})"
    )
    return {
        "before": before_count,
        "after": after_count,
        "uni_merged": uni_merged,
        "school_merged": school_merged,
    }

class TurkeyPoiHandler(osmium.SimpleHandler):
    """PBF dosyasını akış halinde okuyup yalnızca 7 kategorimize giren mekanları SQLite + R-Tree'ye yazar."""

    def __init__(self, conn: sqlite3.Connection):
        super().__init__()
        self.conn = conn
        self.batch: List[tuple] = []
        self.next_id = 1
        self.category_counts: Counter = Counter()
        self.city_centers: List[Dict] = []

    def _enqueue_poi(
        self,
        osm_id: int,
        osm_type: str,
        tags: Dict[str, str],
        lat: float,
        lon: float,
        area_m2: Optional[float],
        category: Optional[str] = None,
    ):
        resolved_cat = category if category is not None else categorize_poi(tags)
        if resolved_cat is None:
            return

        name = resolve_poi_name(tags, resolved_cat)
        tags_json = json.dumps(tags, ensure_ascii=False, separators=(",", ":"))
        row_id = self.next_id
        self.next_id += 1
        self.category_counts[resolved_cat] += 1

        self.batch.append((row_id, osm_id, osm_type, name, resolved_cat, lat, lon, area_m2, tags_json))
        if len(self.batch) >= BATCH_SIZE:
            self.flush()

    def flush(self):
        """Bellekte biriken POI listesini hem ana tabloya hem R-Tree konumsal indeksine tek işlemde yazar."""
        if not self.batch:
            return
        self.conn.executemany(
            """
            INSERT INTO pois (id, osm_id, osm_type, name, category, lat, lon, area_m2, tags_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            self.batch,
        )
        self.conn.executemany(
            """
            INSERT INTO pois_rtree (id, min_lat, max_lat, min_lon, max_lon)
            VALUES (?, ?, ?, ?, ?)
            """,
            [(r[0], r[5], r[5], r[6], r[6]) for r in self.batch],
        )
        self.conn.commit()
        self.batch.clear()

    @staticmethod
    def _should_fast_skip(tag_list) -> bool:
        """Etiketsiz veya sadece tek bir düz bina/yol etiketi taşıyan nesneleri sözlüğe çevirmeden eler."""
        if not tag_list:
            return True
        if len(tag_list) == 1:
            for k, v in tag_list:
                if k in FAST_SKIP_SINGLE_KEYS:
                    return True
                if k == "highway" and v not in {"bus_stop", "platform"}:
                    return True
        return False

    def node(self, n):
        if not n.location.valid() or self._should_fast_skip(n.tags):
            return
        tags = dict(n.tags)
        lat = float(n.location.lat)
        lon = float(n.location.lon)

        if tags.get("place") == "city" and tags.get("name"):
            self.city_centers.append(
                {
                    "name": tags["name"],
                    "lat": round(lat, 5),
                    "lon": round(lon, 5),
                    "population": tags.get("population"),
                }
            )

        category = categorize_poi(tags)
        if category is None:
            return
        self._enqueue_poi(int(n.id), "node", tags, lat, lon, None, category=category)

    def way(self, w):
        if self._should_fast_skip(w.tags):
            return
        tags = dict(w.tags)
        category = categorize_poi(tags)
        if category is None:
            return

        pts = []
        for nd in w.nodes:
            if nd.location.valid():
                pts.append({"lat": float(nd.location.lat), "lon": float(nd.location.lon)})

        if len(pts) < 2:
            return

        lats = [p["lat"] for p in pts]
        lons = [p["lon"] for p in pts]
        center_lat = (min(lats) + max(lats)) / 2.0
        center_lon = (min(lons) + max(lons)) / 2.0
        area_m2 = calculate_polygon_area_m2(pts) if len(pts) >= 3 else None

        self._enqueue_poi(int(w.id), "way", tags, center_lat, center_lon, area_m2, category=category)

def build_database():
    if not PBF_FILE.exists():
        raise FileNotFoundError(f"OSM PBF dosyası bulunamadı: {PBF_FILE}")

    print(f"Türkiye OSM PBF akıllı filtreleme ile ayrıştırılıyor: {PBF_FILE.name} ({PBF_FILE.stat().st_size / (1024**2):.1f} MB)...")
    t0 = time.time()

    if BUILDING_DB_FILE.exists():
        BUILDING_DB_FILE.unlink()

    conn = sqlite3.connect(str(BUILDING_DB_FILE))
    conn.execute("PRAGMA synchronous = OFF;")
    conn.execute("PRAGMA journal_mode = MEMORY;")
    conn.execute("PRAGMA temp_store = MEMORY;")

    conn.executescript(
        """
        CREATE TABLE pois (
            id INTEGER PRIMARY KEY,
            osm_id INTEGER NOT NULL,
            osm_type TEXT NOT NULL,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            lat REAL NOT NULL,
            lon REAL NOT NULL,
            area_m2 REAL,
            tags_json TEXT NOT NULL
        );

        CREATE VIRTUAL TABLE pois_rtree USING rtree(
            id,
            min_lat, max_lat,
            min_lon, max_lon
        );

        CREATE TABLE meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """
    )

    handler = TurkeyPoiHandler(conn)
    handler.apply_file(str(PBF_FILE), locations=True, idx="flex_mem")
    handler.flush()

    conn.execute("CREATE INDEX idx_pois_category ON pois(category);")

    edu_stats = deduplicate_education_pois(conn)
    handler.category_counts["education"] = edu_stats["after"]

    total_pois = sum(handler.category_counts.values())
    build_meta = {
        "built_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_pbf": PBF_FILE.name,
        "total_pois": str(total_pois),
        "category_counts": json.dumps(dict(handler.category_counts), ensure_ascii=False),
        "education_dedup": json.dumps(edu_stats, ensure_ascii=False),
    }
    conn.executemany("INSERT INTO meta (key, value) VALUES (?, ?);", list(build_meta.items()))
    conn.commit()
    conn.execute("PRAGMA journal_mode = DELETE;")
    conn.close()

    for attempt in range(4):
        try:
            BUILDING_DB_FILE.replace(FINAL_DB_FILE)
            break
        except PermissionError:
            if attempt == 3:
                raise
            time.sleep(0.8)

    if not CITY_CENTERS_FILE.exists():
        with open(CITY_CENTERS_FILE, "w", encoding="utf-8") as f:
            json.dump(handler.city_centers, f, ensure_ascii=False, indent=2)
        print(f"Şehir merkezi yedek kaydı yazıldı ({len(handler.city_centers)}) -> {CITY_CENTERS_FILE}")
    else:
        print(f"Mevcut temiz 81 il merkezi korundu -> {CITY_CENTERS_FILE}")

    elapsed = time.time() - t0
    db_mb = FINAL_DB_FILE.stat().st_size / (1024 * 1024)
    print(f"Tamamlandı! Süre: {elapsed:.1f} sn | Toplam POI: {total_pois:,} | DB boyutu: {db_mb:.1f} MB")
    print("Kategori dağılımı:", dict(handler.category_counts))

if __name__ == "__main__":
    build_database()

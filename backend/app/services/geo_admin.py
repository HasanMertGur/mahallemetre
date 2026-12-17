import json
import math
from pathlib import Path
import re
from typing import Dict, List, Optional, Tuple

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
TOPO_DISTRICTS_FILE = DATA_DIR / "raw" / "turkey_districts_topo.json"

TR_KEY_MAP = str.maketrans({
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
}

DISTRICT_ALIASES = {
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
}

def _norm_ascii(text: Optional[str]) -> str:
    if not text:
        return ""
    s = str(text).translate(TR_KEY_MAP).lower().strip()
    return re.sub(r"[^a-z0-9]+", "", s)

def canonical_province_key(text: Optional[str]) -> str:
    """İl adını ('Ankara İli', 'Elâzığ') standart ASCII anahtara ('ankara', 'elazig') çevirir."""
    if not text:
        return ""
    cleaned = PROVINCE_FIX.get(text.strip(), text.strip())
    s = cleaned.translate(TR_KEY_MAP).lower().strip()
    s = re.sub(r"\b(?:ili|province|valiligi)\b", " ", s)
    k = re.sub(r"[^a-z0-9]+", "", s)
    if k == "kmaras":
        return "kahramanmaras"
    if k == "afyon":
        return "afyonkarahisar"
    if k == "icel":
        return "mersin"
    return k

def canonical_district_key(district_name: Optional[str], prov_key: str = "") -> str:
    """İlçe adını ('Bayburt Merkez', 'Ankara Gölbaşı', 'Çankaya') standart DB anahtarına ('merkez', 'golbasi', 'cankaya') indirger."""
    k = _norm_ascii(district_name)
    if not k:
        return ""
    if k == "merkez" or (prov_key and k in {f"{prov_key}merkez", f"{prov_key}merkezi"}):
        return "merkez"
    if prov_key and k.startswith(prov_key) and len(k) > len(prov_key):
        suffix = k[len(prov_key):]
        if suffix not in {"li", "lu", "koy", "kent", "pazari", "hisar"}:
            k = suffix
    return DISTRICT_ALIASES.get(k, k)

def _decode_arcs(topo: Dict) -> List[List[Tuple[float, float]]]:
    """TopoJSON içindeki delta-kodlu tam sayı yaylarını (arcs) gerçek (lon, lat) koordinat listelerine çözer."""
    transform = topo.get("transform") or {}
    sx, sy = transform.get("scale", [1.0, 1.0])
    tx, ty = transform.get("translate", [0.0, 0.0])

    decoded: List[List[Tuple[float, float]]] = []
    for arc in topo.get("arcs", []):
        pts: List[Tuple[float, float]] = []
        x, y = 0, 0
        for dx, dy in arc:
            x += dx
            y += dy
            pts.append((x * sx + tx, y * sy + ty))
        decoded.append(pts)
    return decoded

def _stitch_ring(arc_indices: List[int], decoded_arcs: List[List[Tuple[float, float]]]) -> List[Tuple[float, float]]:
    """TopoJSON halka indekslerini (~negatif indekslerde ters çevirerek) kapalı (lon, lat) poligon halkasına bağlar."""
    ring: List[Tuple[float, float]] = []
    for raw_idx in arc_indices:
        if raw_idx >= 0:
            seg = decoded_arcs[raw_idx]
        else:
            seg = list(reversed(decoded_arcs[~raw_idx]))
        if not seg:
            continue
        if ring:
            ring.extend(seg[1:])
        else:
            ring.extend(seg)
    return ring

def _point_in_ring(lon: float, lat: float, ring: List[Tuple[float, float]]) -> bool:
    """Klasik Ray-Casting (ışın kesişim) algoritması ile (lon, lat) noktasının poligon halkası içinde olup olmadığını test eder."""
    inside = False
    n = len(ring)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if ((yi > lat) != (yj > lat)) and (
            lon < (xj - xi) * (lat - yi) / ((yj - yi) + 1e-18) + xi
        ):
            inside = not inside
        j = i
    return inside

def _point_in_polygon_group(lon: float, lat: float, rings: List[List[Tuple[float, float]]]) -> bool:
    """Dış halka içindeyse ve (varsa) delik/enklav halkalarının dışındaysa True döndürür."""
    if not rings or not _point_in_ring(lon, lat, rings[0]):
        return False
    for hole in rings[1:]:
        if _point_in_ring(lon, lat, hole):
            return False
    return True

def _load_districts_index() -> List[Dict]:
    """turkey_districts_topo.json dosyasını açılışta bir kez belleğe yükler ve bbox indeksini kurar."""
    if not TOPO_DISTRICTS_FILE.exists():
        return []

    try:
        topo = json.loads(TOPO_DISTRICTS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []

    decoded_arcs = _decode_arcs(topo)
    objects = topo.get("objects") or {}
    if not objects:
        return []
    first_layer = next(iter(objects.values()))
    geometries = first_layer.get("geometries") or []

    districts: List[Dict] = []
    for geom in geometries:
        props = geom.get("properties") or {}
        prov_name = PROVINCE_FIX.get(props.get("il_adi", ""), props.get("il_adi", ""))
        raw_dist = props.get("ilce_adi", "")
        pkey = canonical_province_key(prov_name)
        dkey = canonical_district_key(raw_dist, pkey)
        disp_dist = "Merkez" if raw_dist == f"{prov_name} Merkez" else raw_dist

        gtype = geom.get("type")
        raw_arcs = geom.get("arcs") or []
        polygons: List[List[List[Tuple[float, float]]]] = []

        if gtype == "Polygon":
            poly_rings = [_stitch_ring(r, decoded_arcs) for r in raw_arcs]
            polygons.append([r for r in poly_rings if len(r) >= 3])
        elif gtype == "MultiPolygon":
            for poly in raw_arcs:
                poly_rings = [_stitch_ring(r, decoded_arcs) for r in poly]
                cleaned = [r for r in poly_rings if len(r) >= 3]
                if cleaned:
                    polygons.append(cleaned)

        all_lons = [pt[0] for poly in polygons for ring in poly for pt in ring]
        all_lats = [pt[1] for poly in polygons for ring in poly for pt in ring]
        if not all_lons:
            continue

        min_lon, max_lon = min(all_lons), max(all_lons)
        min_lat, max_lat = min(all_lats), max(all_lats)
        districts.append({
            "province_code": str(props.get("il_kodu", "")),
            "province_name": prov_name,
            "province_key": pkey,
            "district_name": disp_dist,
            "district_key": dkey,
            "area_km2": float(props.get("alan_km2") or 0.0),
            "bbox": (min_lat, max_lat, min_lon, max_lon),
            "center": ((min_lat + max_lat) / 2.0, (min_lon + max_lon) / 2.0),
            "polygons": polygons,
        })

    return districts

DISTRICTS_INDEX: List[Dict] = _load_districts_index()

def reload_districts_index() -> int:
    """Yeni turkey_districts_topo.json oluşturulduktan sonra çalışan süreçte indeksi tazelemek için kullanılır."""
    global DISTRICTS_INDEX
    DISTRICTS_INDEX = _load_districts_index()
    return len(DISTRICTS_INDEX)

def get_all_districts_meta() -> List[Dict]:
    """Tüm 973 ilçenin hafif kimlik/alan bilgilerini (poligon koordinatları olmadan) döndürür."""
    return [
        {
            "province_code": d["province_code"],
            "province_name": d["province_name"],
            "province_key": d["province_key"],
            "district_name": d["district_name"],
            "district_key": d["district_key"],
            "area_km2": d["area_km2"],
        }
        for d in DISTRICTS_INDEX
    ]

def resolve_admin_by_coords(lat: float, lon: float) -> Optional[Dict]:
    """
    Verilen (lat, lon) koordinatının Türkiye'nin hangi il ve ilçesine düştüğünü
    çevrimdışı TopoJSON sınırlarıyla (<0.3 ms) kesin olarak belirler.
    """
    if not DISTRICTS_INDEX:
        return None

    for d in DISTRICTS_INDEX:
        min_lat, max_lat, min_lon, max_lon = d["bbox"]
        if not (min_lat <= lat <= max_lat and min_lon <= lon <= max_lon):
            continue
        for poly in d["polygons"]:
            if _point_in_polygon_group(lon, lat, poly):
                return {
                    "province_code": d["province_code"],
                    "province_name": d["province_name"],
                    "province_key": d["province_key"],
                    "district_name": d["district_name"],
                    "district_key": d["district_key"],
                    "area_km2": d["area_km2"],
                }

    # Sadeleştirilmiş kıyı poligonlarının hemen dışındaki iskele/sahil noktaları için ~12 km en yakın sınır toleransı
    best_dist = 1e18
    best_item = None
    cos_lat = max(0.3, math.cos(math.radians(lat)))
    pad = 0.12

    for d in DISTRICTS_INDEX:
        min_lat, max_lat, min_lon, max_lon = d["bbox"]
        if not ((min_lat - pad) <= lat <= (max_lat + pad) and (min_lon - pad) <= lon <= (max_lon + pad)):
            continue
        for poly in d["polygons"]:
            for pt_lon, pt_lat in poly[0]:
                dy = pt_lat - lat
                dx = (pt_lon - lon) * cos_lat
                d2 = dx * dx + dy * dy
                if d2 < best_dist:
                    best_dist = d2
                    best_item = d

    if best_item and best_dist <= (0.12 * 0.12):
        return {
            "province_code": best_item["province_code"],
            "province_name": best_item["province_name"],
            "province_key": best_item["province_key"],
            "district_name": best_item["district_name"],
            "district_key": best_item["district_key"],
            "area_km2": best_item["area_km2"],
        }

    return None

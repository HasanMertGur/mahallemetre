import json
import math
from pathlib import Path
import re
from typing import Dict, List, Optional, Set, Tuple

from app.services.geo_admin import (
    canonical_district_key,
    canonical_province_key,
    resolve_admin_by_coords,
)
from app.services.spatial import (
    get_pois_within_radius,
    get_total_pois_count,
    haversine_distance,
)

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
SCALES_FILE = DATA_DIR / "turkey_scales.json"
CITY_CENTERS_FILE = DATA_DIR / "raw" / "turkey_city_centers.json"

# Normalize edilmiş doygunluk eğrisi: target'ta ~83/100, 2*target ve üstünde 100/100 verir
SATURATION_K = math.log(5.0)
FULL_RATIO = 2.0
NORM_DENOM = 1.0 - math.exp(-SATURATION_K * FULL_RATIO)

BASE_TURKEY_TARGETS: Dict[str, float] = {
    "transit": 10.0,
    "health": 5.4,
    "daily": 9.0,
    "green": 5.5,
    "sports": 4.0,
    "education": 3.3,
    "social": 14.0,
}

CATEGORY_CONFIG: Dict[str, Dict] = {
    "transit": {"label": "Ulaşım", "scale": BASE_TURKEY_TARGETS["transit"]},
    "health": {"label": "Sağlık", "scale": BASE_TURKEY_TARGETS["health"]},
    "daily": {"label": "Market & Alışveriş", "scale": BASE_TURKEY_TARGETS["daily"]},
    "green": {"label": "Parklar & Yeşil Alan", "scale": BASE_TURKEY_TARGETS["green"]},
    "sports": {"label": "Spor & Oyun Alanları", "scale": BASE_TURKEY_TARGETS["sports"]},
    "education": {"label": "Eğitim", "scale": BASE_TURKEY_TARGETS["education"]},
    "social": {"label": "Sosyal Yaşam", "scale": BASE_TURKEY_TARGETS["social"]},
}

TARGET_MULTIPLIER_BOUNDS: Dict[str, Tuple[float, float]] = {
    "transit": (0.45, 1.22),
    "health": (0.55, 1.12),
    "daily": (0.48, 1.22),
    "green": (0.52, 1.20),
    "sports": (0.52, 1.20),
    "education": (0.55, 1.12),
    "social": (0.42, 1.25),
}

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

def _tr_lower(text: Optional[str]) -> str:
    """Türkçe büyük 'İ'/'I' harflerini bozmadan küçük harfe çevirir."""
    if not text:
        return ""
    return str(text).replace("İ", "i").replace("I", "ı").lower().strip()

def _split_vals(val: Optional[str]) -> Set[str]:
    """Noktalı virgüllü OSM etiket değerlerini temiz küçük harf kümesine çevirir."""
    if not val:
        return set()
    return {p.strip().lower() for p in str(val).split(";") if p.strip()}

def normalize_province_key(text: Optional[str]) -> str:
    """İl adını küçük ASCII anahtara dönüştürür ('Ankara İli' -> 'ankara')."""
    return canonical_province_key(text)

def _load_calibration_data() -> Tuple[Dict, List[Dict], Dict[str, Dict]]:
    """turkey_scales.json ve turkey_city_centers.json dosyalarını bellek içine okur."""
    scales_data: Dict = {}
    if SCALES_FILE.exists():
        try:
            scales_data = json.loads(SCALES_FILE.read_text(encoding="utf-8"))
        except Exception:
            scales_data = {}

    cities: List[Dict] = []
    if CITY_CENTERS_FILE.exists():
        try:
            cities = json.loads(CITY_CENTERS_FILE.read_text(encoding="utf-8"))
        except Exception:
            cities = []

    city_by_key = {c["key"]: c for c in cities if c.get("key")}
    return scales_data, cities, city_by_key

TURKEY_SCALES_DATA, CITY_CENTERS_LIST, CITY_CENTERS_BY_KEY = _load_calibration_data()

def reload_scales_data() -> bool:
    """Yeni turkey_scales.json üretildiğinde çalışan sunucuda önbelleği tazelemek için kullanılır."""
    global TURKEY_SCALES_DATA, CITY_CENTERS_LIST, CITY_CENTERS_BY_KEY
    TURKEY_SCALES_DATA, CITY_CENTERS_LIST, CITY_CENTERS_BY_KEY = _load_calibration_data()
    return bool(TURKEY_SCALES_DATA)

DEFAULT_WEIGHTS: Dict[str, float] = {
    "transit": 5.0,
    "health": 5.0,
    "daily": 5.0,
    "green": 5.0,
    "sports": 5.0,
    "education": 5.0,
    "social": 5.0,
}

def calculate_saturation_score(count: float, scale: float) -> int:
    """
    Normalleştirilmiş doygunluk eğrisiyle etkin mekan sayısını 0–100 puana çevirir.
    scale parametresi ~92/100 ("Çok İyi") hedef eşiğidir; 1.65*scale ve üstü tam 100 verir.
    """
    if count <= 0 or scale <= 0:
        return 0
    ratio = float(count) / float(scale)
    if ratio >= FULL_RATIO:
        return 100
    raw_score = 100.0 * (1.0 - math.exp(-SATURATION_K * ratio)) / NORM_DENOM
    return min(100, round(raw_score))

def calculate_effective_count(category_key: str, items: List[Tuple[Dict, float]]) -> float:
    """
    Her kategori için yalnızca ham mekan sayısını değil; mekanın önemini, büyüklüğünü ve tür çeşitliliğini
    hesaba katarak etkin puan ağırlığını (effective count) hesaplar.
    """
    if not items:
        return 0.0

    if category_key == "health":
        total = 0.0
        pharmacy_total = 0.0

        for poi, _ in items:
            tags = poi.get("tags", {})
            am = _split_vals(tags.get("amenity"))
            hc = _split_vals(tags.get("healthcare"))
            off = _split_vals(tags.get("office"))
            name_lower = _tr_lower(poi.get("name"))

            if (
                ("pharmacy" in am or "pharmacy" in hc)
                or ("eczane" in name_lower and not any(k in name_lower for k in ("hastane", "poliklinik", "tıp merkezi")))
            ):
                pharmacy_total += 0.9
            elif ("hospital" in am or "hospital" in hc) or "hastane" in name_lower:
                total += 5.0
            elif (
                bool(am & {"clinic", "doctors"})
                or bool(hc & {"clinic", "doctor", "centre", "birthing_centre", "dialysis"})
                or bool(off & {"doctor", "physician", "medical"})
                or any(k in name_lower for k in ("sağlık ocağı", "aile sağlığı", "sağlık merkezi", "poliklinik", "tıp merkezi"))
            ):
                total += 2.5
            elif (
                ("dentist" in am or "dentist" in hc or "dentist" in off)
                or any(k in name_lower for k in ("diş", "dental", "ortodonti", "implant", "ağız"))
            ):
                total += 2.0
            else:
                total += 1.2

        return round(total + min(2.7, pharmacy_total), 3)

    if category_key == "transit":
        transit_total = 0.0
        for poi, _ in items:
            tags = poi.get("tags", {})
            rw = _split_vals(tags.get("railway"))
            am = _split_vals(tags.get("amenity"))
            aw = _split_vals(tags.get("aerialway"))
            name_lower = _tr_lower(poi.get("name"))

            if (
                bool(rw & {"station", "halt", "subway_entrance"})
                or tags.get("station") == "subway"
                or tags.get("subway") == "yes"
                or bool(am & {"ferry_terminal", "bus_station"})
                or "station" in aw
                or any(k in name_lower for k in ("metro", "metrobüs", "marmaray", "izban", "başkentray", "ankaray", "iskelesi", "garı", "otogar"))
            ):
                transit_total += 3.0
            elif "tram_stop" in rw or tags.get("tram") == "yes" or "tramvay" in name_lower:
                transit_total += 2.0
            else:
                transit_total += 1.0
        return round(transit_total, 3)

    if category_key == "daily":
        total = 0.0
        buckets: Set[str] = set()
        for poi, _ in items:
            tags = poi.get("tags", {})
            am = _split_vals(tags.get("amenity"))
            sh = _split_vals(tags.get("shop"))
            nl = _tr_lower(poi.get("name"))

            if "marketplace" in am or "semt pazarı" in nl or "kapalı pazar" in nl:
                total += 2.0
                buckets.add("marketplace")
            elif bool(sh & {"supermarket", "department_store"}) or any(
                k in nl for k in ("süpermarket", "migros", "carrefour", "file ", "çağdaş", "gimsa", "makro", "gross")
            ):
                total += 1.5
                buckets.add("supermarket")
            elif ("bakery" in sh) or any(k in nl for k in ("fırın", "halk ekmek")):
                total += 1.1
                buckets.add("bakery")
            elif bool(sh & {"greengrocer", "butcher", "deli", "dairy", "cheese", "seafood", "farm", "organic"}) or any(
                k in nl for k in ("manav", "kasap", "şarküteri")
            ):
                total += 1.1
                buckets.add("fresh")
            else:
                total += 0.8
                buckets.add("convenience")

        div_map = {2: 0.7, 3: 1.4}
        diversity_bonus = 2.0 if len(buckets) >= 4 else div_map.get(len(buckets), 0.0)
        return round(total + diversity_bonus, 3)

    if category_key == "green":
        green_total = 0.0
        for poi, _ in items:
            area_m2 = poi.get("area_m2")
            if area_m2 is None:
                green_total += 1.1
            elif area_m2 < 2000.0:
                green_total += 0.7
            elif area_m2 < 15000.0:
                green_total += 1.4
            elif area_m2 <= 50000.0:
                green_total += 2.4
            else:
                green_total += 3.5
        return round(green_total, 3)

    if category_key == "sports":
        sports_total = 0.0
        indoor_tags = {"sports_centre", "fitness_centre", "sports_hall", "stadium", "ice_rink", "swimming_pool"}
        for poi, _ in items:
            tags = poi.get("tags", {})
            ls = _split_vals(tags.get("leisure"))
            cl = _split_vals(tags.get("club"))
            nl = _tr_lower(poi.get("name"))
            if (
                bool(ls & indoor_tags)
                or "sport" in cl
                or any(k in nl for k in ("spor salonu", "spor merkezi", "spor tesisi", "fitness", "pilates", "macfit", "yüzme", "havuz", "stadyum"))
            ):
                sports_total += 2.5
            else:
                sports_total += 1.0
        return round(sports_total, 3)

    if category_key == "education":
        edu_total = 0.0
        formal_am = {"school", "kindergarten", "university", "college"}
        for poi, _ in items:
            tags = poi.get("tags", {})
            am = _split_vals(tags.get("amenity"))
            bd = _split_vals(tags.get("building"))
            nl = _tr_lower(poi.get("name"))
            if (
                bool(am & formal_am)
                or bool(bd & formal_am)
                or any(k in nl for k in ("ilkokul", "ortaokul", "lise", "üniversite", "anaokulu", "kreş", "kolej", "fakülte"))
            ):
                edu_total += 1.0
            else:
                edu_total += 0.7
        return round(edu_total, 3)

    if category_key == "social":
        social_total = 0.0
        has_dining = False
        has_culture = False
        cultural_am = {"cinema", "theatre", "arts_centre", "library", "community_centre", "social_centre", "events_venue"}
        cultural_tm = {"museum", "gallery", "zoo", "aquarium", "theme_park"}

        for poi, _ in items:
            tags = poi.get("tags", {})
            am = _split_vals(tags.get("amenity"))
            sh = _split_vals(tags.get("shop"))
            tm = _split_vals(tags.get("tourism"))
            ls = _split_vals(tags.get("leisure"))

            if bool(am & cultural_am) or ("mall" in sh) or bool(tm & cultural_tm) or bool(ls & {"water_park", "bowling_alley", "marina"}):
                social_total += 2.0
                has_culture = True
            elif bool(am & {"cafe", "restaurant", "bar", "pub", "biergarten", "teahouse", "tea"}) or bool(sh & {"pastry", "confectionery", "coffee", "tea"}):
                social_total += 1.0
                has_dining = True
            else:
                social_total += 0.8
                has_dining = True

        if has_dining and has_culture:
            social_total += 1.5
        return round(social_total, 3)

    return float(len(items))

def get_health_priority_rank(poi: Dict) -> int:
    """
    Sağlık mekanlarını önem sırasına göre derecelendirir:
      0 -> Hastane (en yüksek öncelik)
      1 -> Aile Sağlığı Merkezi / Klinik / Doktor / Tıp Merkezi
      2 -> Eczane, Dişçi vb. (mesafeye göre sıralanır)
    """
    tags = poi.get("tags", {})
    am = _split_vals(tags.get("amenity"))
    hc = _split_vals(tags.get("healthcare"))
    off = _split_vals(tags.get("office"))
    name_lower = _tr_lower(poi.get("name"))

    if ("pharmacy" in am or "pharmacy" in hc) or (
        "eczane" in name_lower and not any(k in name_lower for k in ("hastane", "poliklinik", "tıp merkezi"))
    ):
        return 2
    if ("hospital" in am or "hospital" in hc) or "hastane" in name_lower:
        return 0
    if (
        bool(am & {"clinic", "doctors"})
        or bool(hc & {"clinic", "doctor", "centre", "birthing_centre", "dialysis"})
        or bool(off & {"doctor", "physician", "medical"})
        or any(k in name_lower for k in ("sağlık ocağı", "aile sağlığı", "sağlık merkezi", "poliklinik", "tıp merkezi"))
    ):
        return 1
    return 2

def build_closest_list(category_key: str, items: List[Tuple[Dict, float]], limit: int = 3) -> List[Dict]:
    """
    Kart detayında gösterilecek en yakın 3 mekanı hazırlar.
    Sağlık kategorisinde yarıçap içinde hastane veya sağlık ocağı varsa (uzakta bile olsa) her zaman
    1. sırada gösterilir; 2. ve 3. sıralar kalan mekanlar arasından en yakın mesafeye göre gelir.
    """
    ordered_items: List[Tuple[Dict, float]]

    if category_key == "health" and items:
        priority_candidates = [
            (idx, poi, dist, get_health_priority_rank(poi))
            for idx, (poi, dist) in enumerate(items)
            if get_health_priority_rank(poi) in (0, 1)
        ]
        if priority_candidates:
            best_idx, best_poi, best_dist, _ = min(priority_candidates, key=lambda x: (x[3], x[2]))
            remaining = [(poi, dist) for idx, (poi, dist) in enumerate(items) if idx != best_idx]
            ordered_items = [(best_poi, best_dist)] + remaining[: max(0, limit - 1)]
        else:
            ordered_items = items[:limit]
    else:
        ordered_items = items[:limit]

    result: List[Dict] = []
    for p, d in ordered_items:
        entry: Dict = {"name": p["name"], "distance_m": round(d)}
        if category_key == "green" and p.get("area_m2") is not None:
            entry["area_m2"] = round(p["area_m2"])
        result.append(entry)
    return result

def build_category_reason(
    category_key: str,
    items: List[Tuple[Dict, float]],
    radius_meters: float,
) -> str:
    label = CATEGORY_CONFIG[category_key]["label"]
    walk_min = round((radius_meters * 1.35) / 75.0)

    if not items:
        return f"{int(radius_meters)}m yarıçapında (~{walk_min} dk yürüyüş) kayıtlı {label.lower()} noktası bulunamadı."

    closest_poi, closest_dist = items[0]
    return (
        f"{int(radius_meters)}m yarıçapında (~{walk_min} dk yürüyüş) {len(items)} adet nokta var. "
        f"En yakını: {closest_poi['name']} ({round(closest_dist)}m)."
    )

def resolve_province_for_coords(lat: float, lon: float, province_hint: Optional[str] = None) -> Dict:
    """
    Konumun hangi ile ait olduğunu bulur: önce ilçe sınır poligonlarını (geo_admin) ve
    il ipucunu kontrol eder, hiçbiri eşleşmezse 81 il merkezi arasından en yakınını seçer.
    """
    if province_hint:
        key = normalize_province_key(province_hint)
        if key in CITY_CENTERS_BY_KEY:
            return CITY_CENTERS_BY_KEY[key]
        for known_key, city_obj in CITY_CENTERS_BY_KEY.items():
            if known_key and known_key in key:
                return city_obj

    admin = resolve_admin_by_coords(lat, lon)
    if admin and admin["province_key"] in CITY_CENTERS_BY_KEY:
        return CITY_CENTERS_BY_KEY[admin["province_key"]]

    if CITY_CENTERS_LIST:
        return min(
            CITY_CENTERS_LIST,
            key=lambda c: haversine_distance(lat, lon, float(c["lat"]), float(c["lon"])),
        )

    return {"key": "ankara", "province": "Ankara", "name": "Kızılay Meydanı", "lat": 39.9208, "lon": 32.8541}

def resolve_scoring_scales(
    lat: float,
    lon: float,
    scale_scope: str = "turkey",
    province_hint: Optional[str] = None,
    district_hint: Optional[str] = None,
    admin: Optional[Dict] = None,
    admin_resolved: bool = False,
) -> Tuple[Dict[str, float], str, str, Optional[str]]:
    """
    Kullanıcının seçtiği ölçeğe ('turkey', 'province', 'district') göre önceden kalibre edilmiş
    O(1) hızındaki doygunluk hedeflerini, okunabilir etiketi, il adını ve ilçe adını döndürür.
    """
    national = TURKEY_SCALES_DATA.get("turkey") or dict(BASE_TURKEY_TARGETS)

    resolved_admin = admin if admin_resolved else resolve_admin_by_coords(lat, lon)
    if resolved_admin:
        prov_key = resolved_admin["province_key"]
        prov_name = resolved_admin["province_name"]
        dist_key = resolved_admin["district_key"]
        dist_name = resolved_admin["district_name"]
    else:
        prov_info = resolve_province_for_coords(lat, lon, province_hint)
        prov_key = prov_info["key"]
        prov_name = prov_info["province"]
        dist_key = canonical_district_key(district_hint, prov_key) if district_hint else ""
        dist_name = district_hint.strip() if district_hint else None

    if not resolved_admin and province_hint:
        hint_p = normalize_province_key(province_hint)
        if hint_p in CITY_CENTERS_BY_KEY:
            prov_key = hint_p
            prov_name = CITY_CENTERS_BY_KEY[hint_p]["province"]

    prov_entry = (TURKEY_SCALES_DATA.get("provinces") or {}).get(prov_key)
    prov_scales = prov_entry["scales"] if prov_entry else national

    if scale_scope == "province":
        return dict(prov_scales), f"{prov_name} İl Ölçeği", prov_name, dist_name

    if scale_scope == "district":
        districts_map = TURKEY_SCALES_DATA.get("districts") or {}
        d_composite = f"{prov_key}:{dist_key}" if (prov_key and dist_key) else ""
        dist_entry = districts_map.get(d_composite)

        if not dist_entry and prov_key and district_hint:
            alt_dkey = canonical_district_key(district_hint, prov_key)
            dist_entry = districts_map.get(f"{prov_key}:{alt_dkey}")

        if dist_entry:
            d_label_name = dist_entry.get("district") or dist_name or "İlçe"
            p_label_name = dist_entry.get("province") or prov_name
            if d_label_name == "Merkez":
                readable_label = f"{p_label_name} Merkez İlçe Ölçeği"
            else:
                readable_label = f"{d_label_name} İlçe Ölçeği ({p_label_name})"
            return dict(dist_entry["scales"]), readable_label, p_label_name, d_label_name

        return dict(prov_scales), f"Yerel / İlçe Ölçeği ({prov_name})", prov_name, dist_name

    return dict(national), "Türkiye Geneli Ölçeği", prov_name, dist_name

def check_district_transit_sparse(
    lat: float,
    lon: float,
    province_hint: Optional[str] = None,
    district_hint: Optional[str] = None,
    admin: Optional[Dict] = None,
    admin_resolved: bool = False,
) -> bool:
    """
    Konumun bulunduğu ilçe/ilde resmi belediye otobüsü, metro veya tramvay durağı verisinin
    olup olmadığını (küçük şehir/ilçelerde dolmuş ağırlıklı olup olmadığını) kontrol eder.
    """
    resolved_admin = admin if admin_resolved else resolve_admin_by_coords(lat, lon)
    if resolved_admin:
        prov_key = resolved_admin["province_key"]
        dist_key = resolved_admin["district_key"]
    else:
        prov_info = resolve_province_for_coords(lat, lon, province_hint)
        prov_key = prov_info["key"]
        dist_key = canonical_district_key(district_hint, prov_key) if district_hint else ""

    districts_map = TURKEY_SCALES_DATA.get("districts") or {}
    if prov_key and dist_key:
        d_entry = districts_map.get(f"{prov_key}:{dist_key}")
        if d_entry and "transit_sparse" in d_entry:
            return bool(d_entry["transit_sparse"])

    prov_entry = (TURKEY_SCALES_DATA.get("provinces") or {}).get(prov_key)
    if prov_entry and "transit_sparse" in prov_entry:
        return bool(prov_entry["transit_sparse"])

    return False

def calculate_location_score(
    lat: float,
    lon: float,
    radius_meters: float = 600.0,
    weights: Optional[Dict[str, float]] = None,
    scale_scope: str = "turkey",
    province: Optional[str] = None,
    district: Optional[str] = None,
    include_map_pois: bool = False,
) -> Dict:
    active_weights = weights if weights is not None else DEFAULT_WEIGHTS
    admin = resolve_admin_by_coords(lat, lon)
    active_scales, scale_label, province_name, district_name = resolve_scoring_scales(
        lat=lat,
        lon=lon,
        scale_scope=scale_scope,
        province_hint=province,
        district_hint=district,
        admin=admin,
        admin_resolved=True,
    )
    district_transit_sparse = check_district_transit_sparse(
        lat,
        lon,
        province,
        district,
        admin=admin,
        admin_resolved=True,
    )

    nearby_pois = get_pois_within_radius(lat, lon, radius_meters)
    grouped: Dict[str, List[Tuple[Dict, float]]] = {key: [] for key in CATEGORY_CONFIG}

    for poi, dist in nearby_pois:
        cat = poi["category"]
        if cat in grouped:
            grouped[cat].append((poi, dist))

    categories_result: Dict[str, Dict] = {}
    weighted_sum = 0.0
    total_weight = 0.0

    for key, config in CATEGORY_CONFIG.items():
        items = grouped[key]
        effective_count = calculate_effective_count(key, items)
        cat_scale = float(active_scales.get(key, config["scale"]))
        score = calculate_saturation_score(effective_count, cat_scale)
        reason = build_category_reason(key, items, radius_meters)
        weight = max(0.0, float(active_weights.get(key, DEFAULT_WEIGHTS[key])))

        is_excluded = False
        exclusion_note: Optional[str] = None
        if key == "transit" and district_transit_sparse and len(items) <= 1:
            is_excluded = True
            if len(items) == 0:
                exclusion_note = (
                    "Bu bölgede resmi belediye otobüsü, metro, metrobüs veya tramvay durağı verisi bulunamamıştır. "
                    "Bölgede şehir içi ulaşım muhtemelen dolmuş/minibüs hatlarıyla sağlandığından ve dolmuş durağı "
                    "verileri haritada yer almadığından ulaşım puanı genel puana etki etmeyecektir."
                )
                reason = exclusion_note
            else:
                exclusion_note = (
                    "Bu ilçede resmi belediye otobüsü, metro veya tramvay durağı verisi çok seyrek olduğundan "
                    "(bölgede şehir içi ulaşım ağırlıklı olarak dolmuş/minibüs ile sağlandığından) "
                    "ulaşım puanı genel puana etki etmeyecektir."
                )
                closest_poi, closest_dist = items[0]
                reason = f"{exclusion_note} Yakındaki tek kayıt: {closest_poi['name']} ({round(closest_dist)}m)."

        if not is_excluded:
            weighted_sum += score * weight
            total_weight += weight

        categories_result[key] = {
            "label": config["label"],
            "score": score,
            "count": len(items),
            "weight": weight,
            "scale_used": round(cat_scale, 2),
            "reason": reason,
            "excluded": is_excluded,
            "exclusion_note": exclusion_note,
            "closest": build_closest_list(key, items, limit=3),
        }

    active_categories = [c for c in categories_result.values() if not c.get("excluded")] or list(
        categories_result.values()
    )

    if total_weight > 0:
        overall_score = round(weighted_sum / total_weight)
    else:
        overall_score = round(sum(c["score"] for c in active_categories) / len(active_categories))

    best_cat = max(active_categories, key=lambda c: c["score"])
    worst_cat = min(active_categories, key=lambda c: c["score"])

    if best_cat["score"] == 0 and worst_cat["score"] == 0:
        summary = "Bu yarıçapta incelenen kategorilerde kayıtlı açık harita noktası bulunamadı."
    elif best_cat["score"] == worst_cat["score"]:
        summary = f"İncelenen tüm aktif kategorilerde dengeli ({best_cat['score']}/100) bir konum."
    else:
        summary = (
            f"{best_cat['label']} açısından güçlü ({best_cat['score']}/100), "
            f"{worst_cat['label']} açısından görece zayıf ({worst_cat['score']}/100) bir konum."
        )

    total_loaded = get_total_pois_count()
    total_tr_fmt = f"{total_loaded:,}".replace(",", ".")

    report = {
        "coordinates": {"lat": lat, "lon": lon},
        "radius_meters": radius_meters,
        "overall_score": overall_score,
        "summary": summary,
        "scale_scope": scale_scope,
        "scale_label": scale_label,
        "province_name": province_name,
        "district_name": district_name,
        "active_scales": active_scales,
        "total_pois_found": len(nearby_pois),
        "categories": categories_result,
        "data_source": f"OpenStreetMap (Türkiye) · {total_tr_fmt} mekan",
    }
    if include_map_pois:
        report["map_pois"] = [
            {
                "name": poi["name"],
                "category": poi["category"],
                "distance_m": round(dist),
                "lat": poi["lat"],
                "lon": poi["lon"],
            }
            for poi, dist in nearby_pois
        ]
    return report

import json
import math
from pathlib import Path
import re
import sqlite3
from typing import Dict, List, Optional, Set, Tuple

RAW_DATA_FILE = Path(__file__).resolve().parent.parent.parent / "data" / "raw" / "golbasi_osm_raw.json"
TURKEY_DB_FILE = Path(__file__).resolve().parent.parent.parent / "data" / "turkey_pois.db"

TRANSIT_HIGHWAY_TAGS: Set[str] = {"bus_stop", "platform"}
TRANSIT_PUBLIC_TAGS: Set[str] = {"platform", "station"}
TRANSIT_RAILWAY_TAGS: Set[str] = {"station", "halt", "tram_stop", "subway_entrance", "stop"}
TRANSIT_AMENITY_TAGS: Set[str] = {"ferry_terminal", "bus_station"}

EDU_AMENITY_TAGS: Set[str] = {
    "school", "kindergarten", "university", "college",
    "prep_school", "language_school", "music_school", "childcare",
}
EDU_BUILDING_TAGS: Set[str] = {"school", "kindergarten", "university", "college"}

HEALTH_AMENITY_TAGS: Set[str] = {"pharmacy", "hospital", "clinic", "doctors", "dentist"}
HEALTH_OFFICE_TAGS: Set[str] = {"dentist", "doctor", "physician", "medical", "therapist", "health"}
HEALTH_EXCLUDED_HEALTHCARE: Set[str] = {"no", "veterinary"}

DAILY_SHOP_TAGS: Set[str] = {
    "supermarket", "convenience", "bakery", "greengrocer",
    "butcher", "deli", "kiosk", "dairy", "cheese", "seafood",
    "spices", "nuts", "farm", "general", "department_store",
    "variety_store", "frozen_food", "health_food", "beverages",
    "water", "organic", "food",
}

SOCIAL_AMENITY_TAGS: Set[str] = {
    "cafe", "restaurant", "fast_food", "bar", "pub", "biergarten",
    "ice_cream", "food_court", "cinema", "theatre", "arts_centre",
    "community_centre", "social_centre", "library", "nightclub",
    "internet_cafe", "events_venue", "hookah_lounge", "teahouse", "tea",
}
SOCIAL_SHOP_TAGS: Set[str] = {
    "pastry", "confectionery", "coffee", "tea", "ice_cream", "chocolate", "mall",
}
SOCIAL_TOURISM_TAGS: Set[str] = {"museum", "gallery", "zoo", "aquarium", "theme_park"}
SOCIAL_LEISURE_TAGS: Set[str] = {
    "water_park", "amusement_arcade", "bowling_alley",
    "escape_game", "dance", "turkish_bath", "marina",
}

SPORTS_LEISURE_TAGS: Set[str] = {
    "playground", "pitch", "sports_centre", "fitness_centre",
    "fitness_station", "sports_hall", "stadium", "track",
    "ice_rink", "horse_riding", "golf_course",
}

GREEN_LEISURE_TAGS: Set[str] = {"park", "garden", "recreation_ground", "nature_reserve", "dog_park", "common"}
GREEN_LANDUSE_TAGS: Set[str] = {"recreation_ground", "village_green"}

NON_POI_LANDUSE: Set[str] = {
    "residential", "commercial", "industrial", "farmland", "cemetery",
    "military", "quarry", "construction", "landfill", "railway",
    "retail", "orchard", "vineyard", "farmyard", "basin", "reservoir",
    "brownfield", "greenfield", "religious",
}
NON_POI_AMENITIES: Set[str] = {
    "place_of_worship", "parking", "parking_space", "parking_entrance",
    "fuel", "atm", "bank", "police", "fire_station", "post_office",
    "post_box", "toilets", "waste_disposal", "waste_basket", "recycling",
    "bench", "fountain", "drinking_water", "shelter", "car_wash",
    "car_rental", "veterinary", "townhall", "courthouse", "prison",
    "grave_yard", "embassy", "vending_machine", "parcel_locker",
    "charging_station", "bicycle_parking", "taxi", "telephone", "clock",
    "driving_school", "bicycle_rental", "motorcycle_parking",
    "bureau_de_change", "money_transfer", "funeral_hall", "crematorium",
    "public_building", "ranger_station",
}
NON_POI_TOURISM: Set[str] = {
    "hotel", "motel", "hostel", "guest_house", "apartment", "chalet",
    "camp_site", "caravan_site", "camp_pitch", "information", "artwork",
    "viewpoint", "alpine_hut", "wilderness_hut",
}

TR_LBOUND = r"(?<![a-zçğıöşü])"
TR_RBOUND = r"(?![a-zçğıöşü])"

def _wb_regex(terms: List[str]) -> re.Pattern:
    """Türkçe karakterleri bozmayan tam/kök kelime regex kalıbı derler."""
    parts = [rf"{TR_LBOUND}{t}" for t in terms]
    return re.compile("|".join(parts))

RE_NAME_TRANSIT = _wb_regex([
    r"otobüs durağı", r"tramvay durağı", r"metro istasyonu", r"metrobüs durağı",
    r"otogar", r"otobüs terminali", r"vapur iskelesi", r"feribot iskelesi",
    r"teleferik", r"dolmuş durağı", r"minibüs durağı", r"tren garı",
])
RE_NAME_SPORTS = _wb_regex([
    r"halı saha", r"futbol sahası", r"basketbol sahası", r"voleybol sahası",
    r"tenis kortu", r"stadyum", r"oyun alanı", r"spor salonu", r"spor tesisi",
    r"spor kompleksi", r"spor merkezi", r"kapalı spor", r"yüzme havuzu",
    r"fitness", r"pilates", r"crossfit", r"macfit", rf"gym{TR_RBOUND}", r"buz pisti",
])
RE_NAME_HEALTH = _wb_regex([
    r"hastane", r"eczane", r"sağlık ocağı", r"aile sağlığı", r"sağlık merkezi",
    r"poliklinik", r"tıp merkezi", r"diş kliniği", r"diş hekimi", r"diş polikliniği",
    r"diş sağlığı", r"diş merkezi", r"diş hastanesi", r"diş muayenehane",
    r"ağız ve diş", r"dental", r"ortodonti", r"implant", r"dt\.",
    r"fizik tedavi", r"diyaliz",
    r"(?:tıbbi|tıp|biyokimya|patoloji|tahlil|klinik)\s+laboratuvar",
    r"tahlil", r"psikoterapi", r"diyetisyen",
])
RE_NAME_EDU = _wb_regex([
    r"anaokulu", r"kreş", r"gündüz bakımevi", r"ilkokul", r"ilköğretim", r"ortaokul",
    rf"lise(?:si|leri)?{TR_RBOUND}", r"üniversite", r"kolej", r"fakülte", r"yüksekokul",
    r"dershane", r"etüt merkezi", r"bilsem", r"halk eğitim", rf"okul(?:u|ları)?{TR_RBOUND}",
])
RE_NAME_DAILY = _wb_regex([
    r"süpermarket", r"hipermarket", rf"market(?:i)?{TR_RBOUND}", r"bakkal", r"fırın",
    r"halk ekmek", r"manav", r"gross", r"kasap", r"şarküteri", r"büfe", r"kuruyemiş",
    r"aktar", r"semt pazarı", r"kapalı pazar", rf"bim{TR_RBOUND}", rf"a101{TR_RBOUND}",
    r"a-101", r"şok market", r"migros", r"carrefour", r"tarım kredi", r"file market",
    r"çağdaş market", r"hakmar",
])
RE_NAME_SOCIAL = _wb_regex([
    r"kafe", r"cafe", r"coffee", r"kahve", r"kahvehane", r"kıraathane",
    r"çay evi", r"çay ocağı", r"çay bahçesi", r"restoran", r"restaurant", r"lokanta",
    r"pide", r"kebap", r"kebab", r"döner", r"köfte", r"burger", r"pizza", r"çorbacı",
    r"pastane", r"pastahane", r"waffle", r"börek", r"simit", r"tatlıcı", r"baklava",
    r"künefe", r"dondurma", r"çiğ köfte", r"çiğköfte", r"lahmacun", r"tantuni",
    r"kokoreç", r"ocakbaşı", r"meyhane", r"bistro", rf"pub{TR_RBOUND}", r"mantı",
    r"pilavcı", r"balık restoran", r"kumpir", r"tostçu", r"gözleme",
    r"kültür merkezi", r"gençlik merkezi", r"sinema", r"tiyatro", r"kütüphane",
    rf"avm{TR_RBOUND}", r"alışveriş merkezi", r"sosyal tesis", r"öğretmenevi", r"polisevi",
])
RE_NAME_GREEN = _wb_regex([
    r"millet bahçesi", r"botanik bahçe", r"hobi bahçesi", r"kent ormanı",
    r"tabiat parkı", r"mesire", r"korusu", rf"parkı{TR_RBOUND}", rf"park{TR_RBOUND}",
])

GREEN_FALSE_HINTS = (
    "otopark", "bahçelievler", "bahçeşehir", "paşabahçe", "arkabahçe", "ortabahçe",
    "yenibahçe", "yeşilbahçe", "veteriner", "matbaa", "emlak", "otel", "hotel",
    "apart", "sitesi", "konutları", "rezidans", "plaza", "iş merkezi", "muhtarlık",
    "camii", "cami",
)
EDU_NON_CAMPUS_HINTS = (
    "misafirhane", "otopark", "durak", "durağı", "lojman", "kargo", "yurdu",
    "nizamiye", "idari bina", "rektörlük", "dekanlık", "öğrenci işleri",
    "daire başkanlığı", "ön kuluçka", "kuluçka", "teknokent", "yemekhane",
    "kantin", "çarşı", "mediko", "güvenlik", "laboratuvar", "labı",
    "amfi", "derslik", "international cooperations",
)
WOOD_OR_FOREST_PARK_HINTS = ("kent ormanı", "koru", "tabiat parkı", "millet bahçesi", "mesire")

def _tr_lower(text: Optional[str]) -> str:
    """Türkçe 'İ' ve 'I' harflerini bozmadan küçük harfe çevirir."""
    if not text:
        return ""
    return str(text).replace("İ", "i").replace("I", "ı").lower().strip()

def _split_tag_values(val: Optional[str]) -> Set[str]:
    """OSM etiketlerindeki noktalı virgüllü çoklu değerleri ('cafe;restaurant') temiz kümeye ayırır."""
    if not val:
        return set()
    return {part.strip().lower() for part in str(val).split(";") if part.strip()}

def _is_excluded_non_poi(tags: Dict[str, str]) -> bool:
    """
    Yol, akarsu, mahalle sınırı, ibadethane, otopark, alakasız dükkan (giyim/matbaa/mobilya) veya
    otel/konaklama gibi mekan-dışı kayıtların isim benzerliğiyle puan kategorilerine sızmasını engeller.
    """
    hw = _split_tag_values(tags.get("highway"))
    if hw and not (hw & TRANSIT_HIGHWAY_TAGS):
        return True

    if any(tags.get(k) for k in ("waterway", "boundary", "place", "power", "barrier", "route", "aeroway", "military", "man_made")):
        return True

    nat = _split_tag_values(tags.get("natural"))
    if nat:
        if nat & {"wood", "park"}:
            nl = _tr_lower(tags.get("name"))
            if not any(h in nl for h in WOOD_OR_FOREST_PARK_HINTS):
                return True
        else:
            return True

    lu = _split_tag_values(tags.get("landuse"))
    if lu & NON_POI_LANDUSE:
        return True
    if "forest" in lu:
        nl = _tr_lower(tags.get("name"))
        if not any(h in nl for h in WOOD_OR_FOREST_PARK_HINTS):
            return True

    am = _split_tag_values(tags.get("amenity"))
    if am & NON_POI_AMENITIES:
        return True

    hc = _split_tag_values(tags.get("healthcare"))
    if "veterinary" in hc:
        return True

    tm = _split_tag_values(tags.get("tourism"))
    if tm & NON_POI_TOURISM:
        return True

    sh = _split_tag_values(tags.get("shop"))
    allowed_shops = DAILY_SHOP_TAGS | SOCIAL_SHOP_TAGS | {"sports", "yes"}
    if sh and not (sh & allowed_shops):
        return True

    off = _split_tag_values(tags.get("office"))
    allowed_offices = HEALTH_OFFICE_TAGS | {"educational_institution", "yes"}
    if off and not (off & allowed_offices):
        return True

    return False

def haversine_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0

    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = (
        math.sin(delta_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    distance_in_meters = r * c
    return distance_in_meters

def calculate_polygon_area_m2(geometry: Optional[List[Dict]]) -> Optional[float]:
    """
    OSM 'way' poligonunun köşe koordinatlarından (~m² cinsinden) yaklaşık yüzey alanını hesaplar.
    Parkları büyüklüğüne göre (cep parkı vs dev kent parkı) ağırlıklandırmak için kullanılır.
    """
    if not geometry or len(geometry) < 3:
        return None

    pts = [
        (float(p["lat"]), float(p["lon"]))
        for p in geometry
        if isinstance(p, dict) and p.get("lat") is not None and p.get("lon") is not None
    ]
    if len(pts) < 3:
        return None

    avg_lat_rad = math.radians(sum(p[0] for p in pts) / len(pts))
    meters_per_deg_lat = 111132.92
    meters_per_deg_lon = 111412.84 * math.cos(avg_lat_rad)

    lat0, lon0 = pts[0]
    xy = [((lon - lon0) * meters_per_deg_lon, (lat - lat0) * meters_per_deg_lat) for lat, lon in pts]

    area = 0.0
    n = len(xy)
    for i in range(n):
        x1, y1 = xy[i]
        x2, y2 = xy[(i + 1) % n]
        area += x1 * y2 - x2 * y1

    return round(abs(area) / 2.0, 1)

def infer_category_from_name(tags: Dict[str, str], bypass_exclusion: bool = False) -> Optional[str]:
    """
    OSM etiketleri eksik veya belirsiz olduğunda mekanın Türkçe adından kelime-sınırı kurallarıyla
    akıllıca kategori tahmin eder (dişçi, poliklinik, kıraathane, dönerci, fitness, AVM vb.).
    """
    name_lower = _tr_lower(tags.get("name"))
    if not name_lower:
        return None

    if not bypass_exclusion and _is_excluded_non_poi(tags):
        return None

    if RE_NAME_TRANSIT.search(name_lower):
        return "transit"

    if RE_NAME_SPORTS.search(name_lower):
        return "sports"

    if RE_NAME_HEALTH.search(name_lower):
        return "health"

    if RE_NAME_EDU.search(name_lower):
        if any(h in name_lower for h in EDU_NON_CAMPUS_HINTS):
            return None
        return "education"

    if RE_NAME_DAILY.search(name_lower):
        return "daily"

    if RE_NAME_SOCIAL.search(name_lower):
        return "social"

    if RE_NAME_GREEN.search(name_lower):
        if any(h in name_lower for h in GREEN_FALSE_HINTS):
            return None
        return "green"

    return None

def categorize_poi(tags: Dict[str, str]) -> Optional[str]:
    """
    Tek bir OSM noktasını (node/way) tüm Türkiye standartlarında 7 ana kategoriye ayrıştırır.
    Öncelik sırası kasıtlıdır: durak > eğitim > sağlık > günlük alışveriş > sosyal > spor > park > isim tahmini.
    """
    hw = _split_tag_values(tags.get("highway"))
    pt = _split_tag_values(tags.get("public_transport"))
    rw = _split_tag_values(tags.get("railway"))
    am = _split_tag_values(tags.get("amenity"))
    aw = _split_tag_values(tags.get("aerialway"))
    hc = _split_tag_values(tags.get("healthcare"))
    sh = _split_tag_values(tags.get("shop"))
    off = _split_tag_values(tags.get("office"))
    ls = _split_tag_values(tags.get("leisure"))
    lu = _split_tag_values(tags.get("landuse"))
    tm = _split_tag_values(tags.get("tourism"))
    sp = _split_tag_values(tags.get("sport"))
    cl = _split_tag_values(tags.get("club"))
    bd = _split_tag_values(tags.get("building"))
    cr = _split_tag_values(tags.get("craft"))
    nat = _split_tag_values(tags.get("natural"))

    if (
        (hw & TRANSIT_HIGHWAY_TAGS)
        or (pt & TRANSIT_PUBLIC_TAGS)
        or (rw & TRANSIT_RAILWAY_TAGS)
        or (am & TRANSIT_AMENITY_TAGS)
        or ("station" in aw)
    ):
        return "transit"

    if (am & NON_POI_AMENITIES) or hw or tags.get("boundary") or tags.get("waterway") or tags.get("place"):
        return None

    if am & EDU_AMENITY_TAGS:
        nl = _tr_lower(tags.get("name"))
        if any(h in nl for h in EDU_NON_CAMPUS_HINTS):
            return None
        return "education"
    if "educational_institution" in off:
        nl = _tr_lower(tags.get("name"))
        if not any(h in nl for h in EDU_NON_CAMPUS_HINTS):
            return "education"
    if "training" in am:
        nl = _tr_lower(tags.get("name"))
        if not any(b in nl for b in ("sürücü", "ehliyet")) and any(
            g in nl for g in ("kurs", "akademi", "etüt", "eğitim", "dil", "müzik", "bilsem")
        ):
            return "education"

    if (
        (am & HEALTH_AMENITY_TAGS)
        or (hc and not (hc & HEALTH_EXCLUDED_HEALTHCARE))
        or (off & HEALTH_OFFICE_TAGS)
    ):
        return "health"

    if ("marketplace" in am) or (sh & DAILY_SHOP_TAGS):
        return "daily"

    if (
        (am & SOCIAL_AMENITY_TAGS)
        or (sh & SOCIAL_SHOP_TAGS)
        or ("confectionery" in cr)
        or (tm & SOCIAL_TOURISM_TAGS)
        or (ls & SOCIAL_LEISURE_TAGS)
    ):
        return "social"

    if (ls & SPORTS_LEISURE_TAGS) or ("sport" in cl):
        return "sports"
    if "swimming_pool" in ls:
        acc = _tr_lower(tags.get("access"))
        nl = _tr_lower(tags.get("name"))
        if acc not in {"private", "no", "customers"} and not (tm & NON_POI_TOURISM):
            if acc in {"yes", "public", "permissive"} or any(
                k in nl for k in ("yüzme", "havuz", "olimpik", "belediye", "gençlik", "spor", "aquapark", "tesis")
            ):
                return "sports"
    if sp and not (tm & NON_POI_TOURISM):
        acc = _tr_lower(tags.get("access"))
        if acc not in {"private", "no"} and (tags.get("name") or ls) and "swimming" not in sp:
            return "sports"

    if "park" in ls:
        inferred = infer_category_from_name(tags, bypass_exclusion=True)
        if inferred in {"education", "health", "daily", "social"}:
            return inferred

    if (ls & GREEN_LEISURE_TAGS) or (lu & GREEN_LANDUSE_TAGS) or ("picnic_site" in tm):
        if ls == {"garden"} and (
            _tr_lower(tags.get("access")) == "private"
            or _tr_lower(tags.get("garden:type")) == "residential"
        ):
            return None
        return "green"

    if ("forest" in lu) or (nat & {"wood", "park"}):
        nl = _tr_lower(tags.get("name"))
        if any(h in nl for h in WOOD_OR_FOREST_PARK_HINTS):
            return "green"

    return infer_category_from_name(tags)

def resolve_poi_name(tags: Dict[str, str], category: str) -> str:
    """OSM etiketlerinde 'name' boşsa, mekanın türüne göre anlaşılır Türkçe varsayılan isim üretir."""
    raw_name = tags.get("name")
    if isinstance(raw_name, str) and raw_name.strip():
        return raw_name.strip()

    rw = _split_tag_values(tags.get("railway"))
    aw = _split_tag_values(tags.get("aerialway"))
    am = _split_tag_values(tags.get("amenity"))
    hc = _split_tag_values(tags.get("healthcare"))
    off = _split_tag_values(tags.get("office"))
    hw = _split_tag_values(tags.get("highway"))
    pt = _split_tag_values(tags.get("public_transport"))
    sh = _split_tag_values(tags.get("shop"))
    ls = _split_tag_values(tags.get("leisure"))
    lu = _split_tag_values(tags.get("landuse"))
    tm = _split_tag_values(tags.get("tourism"))

    if "subway_entrance" in rw or tags.get("station") == "subway":
        return "Metro İstasyonu"
    if "tram_stop" in rw:
        return "Tramvay Durağı"
    if "ferry_terminal" in am:
        return "Vapur / Feribot İskelesi"
    if "bus_station" in am:
        return "Otobüs Terminali / Otogar"
    if "station" in aw:
        return "Teleferik İstasyonu"
    if (rw & {"station", "halt", "stop"}) or "station" in pt:
        return "Raylı Sistem İstasyonu"
    if (hw & TRANSIT_HIGHWAY_TAGS) or "platform" in pt:
        return "Otobüs Durağı"

    amenity_names: Dict[str, str] = {
        "pharmacy": "Eczane",
        "hospital": "Hastane",
        "clinic": "Sağlık Ocağı / Klinik",
        "doctors": "Aile Sağlığı / Doktor",
        "dentist": "Diş Kliniği / Ağız ve Diş Sağlığı",
        "school": "Okul Alanı",
        "kindergarten": "Anaokulu / Kreş",
        "university": "Üniversite Alanı",
        "college": "Kolej / Yüksekokul",
        "prep_school": "Hazırlık / Etüt Merkezi",
        "language_school": "Dil Kursu",
        "music_school": "Müzik Kursu",
        "childcare": "Çocuk Bakımevi / Kreş",
        "cafe": "Kafe",
        "restaurant": "Restoran",
        "fast_food": "Fast Food / Büfe",
        "bar": "Bar / Kafe",
        "pub": "Pub / Bistro",
        "biergarten": "Açık Hava Kafe / Bahçe",
        "ice_cream": "Dondurmacı",
        "food_court": "Yeme-İçme Alanı",
        "cinema": "Sinema",
        "theatre": "Tiyatro / Sahne",
        "arts_centre": "Sanat Merkezi",
        "community_centre": "Kültür / Toplum Merkezi",
        "social_centre": "Sosyal Tesis",
        "library": "Kütüphane",
        "internet_cafe": "İnternet Kafe / Oyun Salonu",
        "events_venue": "Etkinlik / Kültür Salonu",
        "hookah_lounge": "Kafe / Nargile Salonu",
        "teahouse": "Çay Evi / Kıraathane",
        "tea": "Çay Ocağı / Kıraathane",
        "marketplace": "Semt Pazarı",
    }
    for key, label in amenity_names.items():
        if key in am:
            return label

    healthcare_names: Dict[str, str] = {
        "dentist": "Diş Kliniği / Ağız ve Diş Sağlığı",
        "hospital": "Hastane",
        "clinic": "Sağlık Ocağı / Poliklinik",
        "doctor": "Aile Sağlığı / Doktor",
        "pharmacy": "Eczane",
        "laboratory": "Tıbbi Laboratuvar",
        "physiotherapist": "Fizik Tedavi Merkezi",
        "rehabilitation": "Rehabilitasyon Merkezi",
        "psychotherapist": "Psikolojik Danışmanlık",
        "dialysis": "Diyaliz Merkezi",
        "centre": "Sağlık Merkezi",
    }
    for key, label in healthcare_names.items():
        if key in hc:
            return label
    if "dentist" in off:
        return "Diş Hekimi / Muayenehane"
    if off & HEALTH_OFFICE_TAGS:
        return "Sağlık Muayenehanesi"
    if "educational_institution" in off:
        return "Eğitim Kurumu"

    shop_names: Dict[str, str] = {
        "supermarket": "Süpermarket",
        "convenience": "Mahalle Bakkalı / Market",
        "bakery": "Fırın / Ekmek Fırını",
        "greengrocer": "Manav",
        "butcher": "Kasap",
        "deli": "Şarküteri",
        "kiosk": "Büfe",
        "dairy": "Süt Ürünleri / Mandıra",
        "cheese": "Peynirci / Şarküteri",
        "seafood": "Balıkçı",
        "spices": "Aktar / Baharatçı",
        "nuts": "Kuruyemişçi",
        "department_store": "Büyük Mağaza / Market",
        "pastry": "Pastane / Tatlıcı",
        "confectionery": "Pastane / Şekerleme",
        "coffee": "Kahve Dükkanı",
        "mall": "Alışveriş Merkezi (AVM)",
    }
    for key, label in shop_names.items():
        if key in sh:
            return label

    leisure_or_landuse_names: Dict[str, str] = {
        "park": "Mahalle Parkı",
        "garden": "Bahçe / Yeşil Alan",
        "nature_reserve": "Koruma Alanı / Tabiat Parkı",
        "dog_park": "Evcil Hayvan Parkı",
        "common": "Ortak Yeşil Alan",
        "playground": "Çocuk Oyun Parkı",
        "pitch": "Açık Spor Sahası",
        "sports_centre": "Kapalı Spor Tesisi",
        "fitness_centre": "Fitness / Spor Salonu",
        "fitness_station": "Açık Hava Spor Aletleri",
        "sports_hall": "Kapalı Spor Salonu",
        "stadium": "Stadyum",
        "track": "Koşu / Atletizm Pisti",
        "swimming_pool": "Yüzme Havuzu",
        "recreation_ground": "Dinlenme / Mesire Alanı",
        "village_green": "Yeşil Alan",
        "water_park": "Su Parkı",
    }
    for key, label in leisure_or_landuse_names.items():
        if key in ls or key in lu:
            return label

    tourism_names: Dict[str, str] = {
        "museum": "Müze",
        "gallery": "Sanat Galerisi",
        "picnic_site": "Piknik / Mesire Alanı",
        "zoo": "Hayvanat Bahçesi",
        "aquarium": "Akvaryum",
        "theme_park": "Tema Park",
    }
    for key, label in tourism_names.items():
        if key in tm:
            return label

    category_fallback_names: Dict[str, str] = {
        "transit": "Toplu Taşıma Durağı",
        "health": "Sağlık Noktası",
        "daily": "Market / Alışveriş Noktası",
        "green": "Yeşil Alan",
        "sports": "Spor / Oyun Alanı",
        "education": "Eğitim Kurumu",
        "social": "Sosyal Mekan",
    }
    return category_fallback_names.get(category, "Bölge Noktası")

def load_raw_pois(data_path: Optional[Path] = None) -> List[Dict]:
    """Yedek yerel JSON dosyasından mekanları okur (turkey_pois.db yoksa devreye girer)."""
    file_path = data_path or RAW_DATA_FILE
    if not file_path.exists():
        return []

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            raw_data = json.load(f)
    except Exception:
        return []

    elements = raw_data.get("elements", [])
    valid_pois = []

    for el in elements:
        lat = el.get("lat")
        lon = el.get("lon")
        geometry = el.get("geometry")

        if (lat is None or lon is None) and isinstance(el.get("center"), dict):
            lat = el["center"].get("lat")
            lon = el["center"].get("lon")
        if (lat is None or lon is None) and isinstance(el.get("bounds"), dict):
            b = el["bounds"]
            if b.get("minlat") is not None and b.get("maxlat") is not None:
                lat = (float(b["minlat"]) + float(b["maxlat"])) / 2.0
                lon = (float(b["minlon"]) + float(b["maxlon"])) / 2.0
        if (lat is None or lon is None) and geometry:
            pts = [p for p in geometry if isinstance(p, dict) and p.get("lat") is not None and p.get("lon") is not None]
            if pts:
                lat = sum(float(p["lat"]) for p in pts) / len(pts)
                lon = sum(float(p["lon"]) for p in pts) / len(pts)

        tags = el.get("tags", {})
        if lat is not None and lon is not None:
            category = categorize_poi(tags)
            if category is not None:
                valid_pois.append({
                    "id": el.get("id"),
                    "name": resolve_poi_name(tags, category),
                    "category": category,
                    "lat": float(lat),
                    "lon": float(lon),
                    "area_m2": calculate_polygon_area_m2(geometry),
                    "tags": tags,
                })

    return valid_pois

GOLBASI_POIS: List[Dict] = [] if TURKEY_DB_FILE.exists() else load_raw_pois()

def get_db_connection() -> Optional[sqlite3.Connection]:
    """Türkiye geneli mekan veritabanına salt-okunur (thread-safe) SQLite bağlantısı açar."""
    if not TURKEY_DB_FILE.exists():
        return None
    return sqlite3.connect(f"file:{TURKEY_DB_FILE}?mode=ro", uri=True)

def get_total_pois_count() -> int:
    """Veritabanında yüklü toplam mekan (POI) sayısını döndürür."""
    conn = get_db_connection()
    if conn is not None:
        try:
            row = conn.execute("SELECT value FROM meta WHERE key = 'total_pois'").fetchone()
            if row and row[0].isdigit():
                return int(row[0])
            return int(conn.execute("SELECT COUNT(*) FROM pois").fetchone()[0])
        finally:
            conn.close()
    return len(GOLBASI_POIS)

def _row_to_poi(row: tuple) -> Dict:
    """SQLite satırını scoring/commute fonksiyonlarının beklediği standart POI sözlüğüne çevirir."""
    oid, name, category, lat, lon, area_m2, tags_json = row
    return {
        "id": oid,
        "name": name,
        "category": category,
        "lat": float(lat),
        "lon": float(lon),
        "area_m2": float(area_m2) if area_m2 is not None else None,
        "tags": json.loads(tags_json) if tags_json else {},
    }

def _query_db_radius(
    center_lat: float,
    center_lon: float,
    radius_meters: float,
    category_filter: Optional[str] = None,
) -> List[Tuple[Dict, float]]:
    """
    R-Tree konumsal indeksiyle önce dikdörtgen kutuyu (~1-4 ms) süzer, sonra her aday için
    kesin Haversine kuş uçuşu mesafesini hesaplayıp yarıçap içindekileri yakından uzağa sıralar.
    """
    conn = get_db_connection()
    if conn is None:
        return []

    dlat = radius_meters / 111320.0
    dlon = radius_meters / (111320.0 * max(0.2, math.cos(math.radians(center_lat))))

    sql = """
        SELECT p.osm_id, p.name, p.category, p.lat, p.lon, p.area_m2, p.tags_json
        FROM pois_rtree r
        JOIN pois p ON p.id = r.id
        WHERE r.min_lat >= ? AND r.max_lat <= ?
          AND r.min_lon >= ? AND r.max_lon <= ?
    """
    params: list = [center_lat - dlat, center_lat + dlat, center_lon - dlon, center_lon + dlon]
    if category_filter:
        sql += " AND p.category = ?"
        params.append(category_filter)

    try:
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()

    nearby_pois: List[Tuple[Dict, float]] = []
    for row in rows:
        dist = haversine_distance(center_lat, center_lon, float(row[3]), float(row[4]))
        if dist <= radius_meters:
            nearby_pois.append((_row_to_poi(row), dist))

    nearby_pois.sort(key=lambda item: item[1])
    return nearby_pois

def get_pois_within_radius(
    center_lat: float,
    center_lon: float,
    radius_meters: float = 600.0,
    pois: Optional[List[Dict]] = None,
) -> List[Tuple[Dict, float]]:
    """Seçilen noktanın yarıçapı içindeki mekanları Türkiye R-Tree DB'den (veya test listesinden) mesafeye göre sıralı getirir."""
    if pois is None and TURKEY_DB_FILE.exists():
        return _query_db_radius(center_lat, center_lon, radius_meters)

    source_pois = pois if pois is not None else GOLBASI_POIS
    nearby_pois = []
    for poi in source_pois:
        dist = haversine_distance(center_lat, center_lon, poi["lat"], poi["lon"])
        if dist <= radius_meters:
            nearby_pois.append((poi, dist))
    nearby_pois.sort(key=lambda item: item[1])
    return nearby_pois

def get_transit_pois_within_radius(
    center_lat: float,
    center_lon: float,
    radius_meters: float = 1500.0,
) -> List[Tuple[Dict, float]]:
    """Ulaşım modülü için yalnızca 'transit' (durak, metro, tramvay, vapur) noktalarını hızlıca getirir."""
    if TURKEY_DB_FILE.exists():
        return _query_db_radius(center_lat, center_lon, radius_meters, category_filter="transit")
    return [
        (p, d)
        for p, d in get_pois_within_radius(center_lat, center_lon, radius_meters)
        if p.get("category") == "transit"
    ]

def get_pois_in_bbox(min_lat: float, max_lat: float, min_lon: float, max_lon: float) -> List[Dict]:
    """Belirli bir dikdörtgen bölgedeki tüm mekanları SQLite R-Tree üzerinden getirir."""
    conn = get_db_connection()
    if conn is None:
        return [
            p
            for p in GOLBASI_POIS
            if min_lat <= p["lat"] <= max_lat and min_lon <= p["lon"] <= max_lon
        ]
    try:
        rows = conn.execute(
            """
            SELECT p.osm_id, p.name, p.category, p.lat, p.lon, p.area_m2, p.tags_json
            FROM pois_rtree r
            JOIN pois p ON p.id = r.id
            WHERE r.min_lat >= ? AND r.max_lat <= ?
              AND r.min_lon >= ? AND r.max_lon <= ?
            """,
            (min_lat, max_lat, min_lon, max_lon),
        ).fetchall()
    finally:
        conn.close()

    return [_row_to_poi(row) for row in rows]

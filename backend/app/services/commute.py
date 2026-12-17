import json
from pathlib import Path
from typing import Dict, Optional

from app.services.scoring import normalize_province_key, resolve_province_for_coords
from app.services.spatial import haversine_distance

CITY_CENTERS_FILE = Path(__file__).resolve().parent.parent.parent / "data" / "raw" / "turkey_city_centers.json"

def _load_city_centers() -> Dict[str, Dict]:
    """81 il merkezinin koordinatlarını ve okunabilir merkez adlarını (Kızılay, Taksim, Konak vb.) yükler."""
    if CITY_CENTERS_FILE.exists():
        try:
            items = json.loads(CITY_CENTERS_FILE.read_text(encoding="utf-8"))
            return {item["key"]: item for item in items if item.get("key")}
        except Exception:
            pass
    return {
        "ankara": {
            "key": "ankara",
            "province": "Ankara",
            "name": "Kızılay Meydanı",
            "lat": 39.9208,
            "lon": 32.8541,
        }
    }

CITY_CENTERS: Dict[str, Dict] = _load_city_centers()

def get_commute_report(
    lat: float,
    lon: float,
    city_key: Optional[str] = None,
    province: Optional[str] = None,
    dest_lat: Optional[float] = None,
    dest_lon: Optional[float] = None,
    dest_label: Optional[str] = None,
) -> Dict:
    """
    Seçilen konumdan bulunduğu ilin merkezine (81 ilden otomatik tespit edilir) veya
    kullanıcının belirlediği özel hedefe (iş, okul vb.) araç, toplu taşıma ve yürüyüş
    seçeneklerinin tümünü tek ekranda açan Google Haritalar rota URL'sini üretir.
    """
    is_custom_destination = dest_lat is not None and dest_lon is not None

    if is_custom_destination:
        clean_label = (dest_label or "").strip() or f"Seçilen Hedef ({dest_lat:.4f}, {dest_lon:.4f})"
        destination = {
            "city": "",
            "name": clean_label,
            "lat": float(dest_lat),
            "lon": float(dest_lon),
        }
    else:
        hint = province or city_key
        matched = None
        if hint:
            key = normalize_province_key(hint)
            matched = CITY_CENTERS.get(key)
        center = matched or resolve_province_for_coords(lat, lon, province)
        destination = {
            "city": center.get("province", center.get("city", "")),
            "name": center["name"],
            "lat": center["lat"],
            "lon": center["lon"],
        }

    distance_crow_km = round(
        haversine_distance(lat, lon, destination["lat"], destination["lon"]) / 1000.0,
        1,
    )

    # travelmode bilinçli olarak boş bırakılır; tüm ulaşım sekmeleri Google Haritalar'da açılır
    google_maps_url = (
        f"https://www.google.com/maps/dir/?api=1"
        f"&origin={lat},{lon}"
        f"&destination={destination['lat']},{destination['lon']}"
    )

    reason_note = (
        "Açık kaynak harita verilerinde anlık trafik yoğunluğu, saatlik yoğunluk "
        "değişimleri, belediye canlı sefer saatleri ve toplu taşıma aktarma süreleri "
        "bulunmadığı için tahmini süre üretilmez. Araç, toplu taşıma ve yürüyüş "
        "seçeneklerini güncel verilerle görmek için rotayı Google Haritalar'da açabilirsin."
    )

    return {
        "destination": destination,
        "is_custom_destination": is_custom_destination,
        "distance_crow_km": distance_crow_km,
        "google_maps_url": google_maps_url,
        "reason_note": reason_note,
    }

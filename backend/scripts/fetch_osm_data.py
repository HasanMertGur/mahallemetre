
from email import header
import json
import time
from pathlib import Path
import requests

OVERPASS_URL = "https://overpass-api.de/api/interpreter"

OUTUPUT_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"

OUTUPUT_FILE = OUTUPUT_DIR / "golbasi_osm_raw.json"

QUERY = """
[out:json][timeout:90];
area(3601809464)->.searchArea;
(
  // 1. Ulaşım
  node["highway"="bus_stop"](area.searchArea);
  node["public_transport"="platform"](area.searchArea);
  
  // 2. Yeşil Alan & Spor & Dinlenme (Hem nokta hem poligon alanlar)
  node["leisure"="park"](area.searchArea);
  way["leisure"="park"](area.searchArea);
  node["leisure"="playground"](area.searchArea);
  way["leisure"="playground"](area.searchArea);
  node["leisure"="pitch"](area.searchArea);
  way["leisure"="pitch"](area.searchArea);
  node["leisure"="sports_centre"](area.searchArea);
  way["leisure"="sports_centre"](area.searchArea);
  
  // 3. Günlük İhtiyaçlar (Market, Eczane, Sağlık, Fırın, Bakkal)
  node["amenity"="pharmacy"](area.searchArea);
  node["shop"="supermarket"](area.searchArea);
  way["shop"="supermarket"](area.searchArea);
  node["shop"="convenience"](area.searchArea);
  node["shop"="bakery"](area.searchArea);
  node["amenity"="hospital"](area.searchArea);
  way["amenity"="hospital"](area.searchArea);
  node["amenity"="clinic"](area.searchArea);
  way["amenity"="clinic"](area.searchArea);
  node["amenity"="doctors"](area.searchArea);
  node["amenity"="dentist"](area.searchArea);
  way["amenity"="dentist"](area.searchArea);
  
  // 4. Sosyal & Yeme-İçme (Kafe, Restoran)
  node["amenity"="cafe"](area.searchArea);
  way["amenity"="cafe"](area.searchArea);
  node["amenity"="restaurant"](area.searchArea);
  way["amenity"="restaurant"](area.searchArea);
  
  // 5. Eğitim (Okul, Kreş, Üniversite - Hem node hem way!)
  node["amenity"="school"](area.searchArea);
  way["amenity"="school"](area.searchArea);
  node["amenity"="kindergarten"](area.searchArea);
  way["amenity"="kindergarten"](area.searchArea);
  node["amenity"="university"](area.searchArea);
  way["amenity"="university"](area.searchArea);
  node["amenity"="college"](area.searchArea);
  way["amenity"="college"](area.searchArea);
);
// 'center' poligon merkezini, 'geom' ise poligonun köşe koordinatlarını döndürür (park alan hesabı için gerekli)
out center geom;
"""

def fetch_data():
    print("Data api'dan çekiliyor")

    OUTUPUT_DIR.mkdir(parents=True, exist_ok=True)

    headers = {"User-Agent" : "MahalleKarnesiApp/1.0 (egitim_projesi)"}

    response =  requests.post(OVERPASS_URL, data={"data": QUERY}, headers=headers, timeout=90)

    if response.status_code != 200:
        print(f"Hata! HTTP Kodu: {response.status_code}")
        print(response.text)
        return

    data =  response.json()

    element_count = len(data.get("elements", []))
    print(f"Başarılı!Toplam {element_count} adet POI çekildi.")
    
    with open(OUTUPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

        print(f"Veri başarıyla kaydedildi: {OUTUPUT_FILE}")

        
if __name__ == "__main__":
    fetch_data()
        
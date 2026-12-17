import json
import time
from pathlib import Path
import requests

OVERPASS_URL = "https://overpass-api.de/api/interpreter"

OUTPUT_DIR =  Path(__file__).resolve().parent.parent / "data" / "raw"

OUTPUT_FILE = OUTPUT_DIR / "golbasi_osm_raw.json"

QUERY = """
[out:json][timeout:60];
area["name"="Gölbaşı"]["admin_level"="6"]->.searchArea;
(
  // Ulaşım
  node["highway"="bus_stop"](area.searchArea);
  node["public_transport"="platform"](area.searchArea);
  
  // Yeşil Alan & Parklar
  node["leisure"="park"](area.searchArea);
  way["leisure"="park"](area.searchArea);
  
  // Günlük İhtiyaçlar (Eczane, Market, Sağlık)
  node["amenity"="pharmacy"](area.searchArea);
  node["shop"="supermarket"](area.searchArea);
  node["amenity"="hospital"](area.searchArea);
  node["amenity"="clinic"](area.searchArea);
  
  // Eğitim
  node["amenity"="school"](area.searchArea);
);
out center;
"""

def fetc_data():
  print("Gölbaşı verileri OSM Overpass API'dan çekiliyor")
  
  OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

  headers = {"User-Agent": "MahalleKarnesiApp/1.0 (egitim_projesi)"}

  respone = requests.post(OVERPASS_URL, data={"data": QUERY},headers=headers,timeout=90)

  if respone.status_code != 200:
    print(f"Hata! HTTP Kodu: {respone.status_code}")
    print(respone.text)
    return
  
  data = respone.json()

  element_count = len(data.get("elements", []))
  print(f"Başarılı! Toplam {element_count} adet POI çekildi.")

  with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:

    json.dump(data,f, ensure_ascii=False, indent=2)

    print("Veri kaydedildi: {OUTPUT_FILE}")

if __name__ == "__main__":
  fetc_data()


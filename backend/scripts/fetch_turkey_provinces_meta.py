import html
import json
from pathlib import Path
import re
import requests

BACKEND_DIR = Path(__file__).resolve().parent.parent
CITY_CENTERS_FILE = BACKEND_DIR / "data" / "raw" / "turkey_city_centers.json"
PROVINCE_DEMOGRAPHICS_FILE = BACKEND_DIR / "data" / "raw" / "turkey_provinces_demographics.json"

NUFUSU_URL = "https://www.nufusu.com/"

TR_KEY_MAP = str.maketrans({
    "İ": "i",
    "I": "i",
    "ı": "i",
    "i": "i",
    "Ş": "s",
    "ş": "s",
    "Ğ": "g",
    "ğ": "g",
    "Ü": "u",
    "ü": "u",
    "Ö": "o",
    "ö": "o",
    "Ç": "c",
    "ç": "c",
    "Â": "a",
    "â": "a",
    "Î": "i",
    "î": "i",
    "Û": "u",
    "û": "u",
})

PROVINCE_NAME_FIX = {
    "Elâzığ": "Elazığ",
    "Hakkâri": "Hakkari",
}

CUSTOM_CENTER_NAMES = {
    "Ankara": ("Kızılay Meydanı", 39.9208, 32.8541),
    "İstanbul": ("Taksim / Şehir Merkezi", 41.0369, 28.9850),
    "İzmir": ("Konak Meydanı", 38.4192, 27.1287),
    "Bursa": ("Heykel / Şehir Merkezi", 40.1826, 29.0665),
    "Antalya": ("Kaleiçi / Şehir Merkezi", 36.8841, 30.7056),
}

def to_ascii_key(text: str) -> str:
    """İl adını küçük ASCII anahtara çevirir ('İstanbul' -> 'istanbul')."""
    cleaned = text.translate(TR_KEY_MAP).lower().strip()
    return re.sub(r"[^a-z0-9]+", "", cleaned)

def parse_tr_int(text: str) -> int:
    return int(text.replace(".", "").replace(",", "").strip())

def parse_tr_float(text: str) -> float:
    return float(text.replace("%", "").replace(",", ".").strip())

def build_clean_city_centers():
    """turkey_city_centers.json dosyasını il olmayan kayıtlardan temizler ve tam 81 il bırakır."""
    raw = json.loads(CITY_CENTERS_FILE.read_text(encoding="utf-8"))
    cleaned = {}

    for item in raw:
        raw_name = (item.get("name") or "").strip()
        if raw_name == "Ceyhan":
            continue
        prov_name = PROVINCE_NAME_FIX.get(raw_name, raw_name)
        key = to_ascii_key(prov_name)

        if prov_name in CUSTOM_CENTER_NAMES:
            center_name, lat, lon = CUSTOM_CENTER_NAMES[prov_name]
        else:
            center_name = f"{prov_name} Şehir Merkezi"
            lat = float(item["lat"])
            lon = float(item["lon"])

        cleaned[key] = {
            "key": key,
            "province": prov_name,
            "name": center_name,
            "lat": round(lat, 5),
            "lon": round(lon, 5),
        }

    cities_list = sorted(cleaned.values(), key=lambda x: x["province"])
    assert len(cities_list) == 81, f"Beklenen il sayısı 81, bulunan: {len(cities_list)}"

    CITY_CENTERS_FILE.write_text(json.dumps(cities_list, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Temiz 81 il merkezi kaydedildi -> {CITY_CENTERS_FILE}")

def fetch_all_province_demographics():
    """nufusu.com üzerinden 81 ilin resmi 2025 TÜİK ADNKS nüfus ve cinsiyet dağılımını çeker."""
    print("81 il TÜİK 2025 nüfus ve cinsiyet tablosu çekiliyor...")
    resp = requests.get(NUFUSU_URL, headers={"User-Agent": "Mozilla/5.0 (MahalleKarnesi/1.0)"}, timeout=20)
    resp.raise_for_status()

    tables = re.findall(r"<table[^>]*>(.*?)</table>", resp.text, re.S)
    target_rows = []
    for table_html in tables:
        rows = re.findall(r"<tr[^>]*>(.*?)</tr>", table_html, re.S)
        if len(rows) >= 81:
            target_rows = rows
            break

    assert target_rows, "81 il tablosu sayfada bulunamadı"

    provinces = {}
    for row_html in target_rows[1:]:
        cells = [
            html.unescape(re.sub(r"<[^>]+>", "", c)).strip()
            for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row_html, re.S)
        ]
        if len(cells) < 6:
            continue

        year = int(cells[0])
        prov_name = PROVINCE_NAME_FIX.get(cells[1], cells[1])
        total = parse_tr_int(cells[2])
        male = parse_tr_int(cells[3])
        female = parse_tr_int(cells[4])
        share_pct = parse_tr_float(cells[5])

        assert male + female == total, f"{prov_name} toplam hatası: {male}+{female}!={total}"
        key = to_ascii_key(prov_name)
        provinces[key] = {
            "key": key,
            "province": prov_name,
            "year": year,
            "total": total,
            "male": male,
            "female": female,
            "male_pct": round((male / total) * 100.0, 1),
            "female_pct": round((female / total) * 100.0, 1),
            "share_of_turkey_pct": share_pct,
        }

    assert len(provinces) == 81, f"Beklenen il sayısı 81, çekilen: {len(provinces)}"

    payload = {
        "source": "TÜİK ADNKS (2025)",
        "total_turkey_population": sum(p["total"] for p in provinces.values()),
        "provinces": list(provinces.values()),
    }
    PROVINCE_DEMOGRAPHICS_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"Başarılı! 81 il TÜİK 2025 nüfusu kaydedildi "
        f"(Türkiye toplam={payload['total_turkey_population']:,}) -> {PROVINCE_DEMOGRAPHICS_FILE}"
    )

if __name__ == "__main__":
    build_clean_city_centers()
    fetch_all_province_demographics()

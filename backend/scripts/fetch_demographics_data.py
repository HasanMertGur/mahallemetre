import html
import json
import re
from pathlib import Path
import requests

NUFUSUNE_URL = "https://www.nufusune.com/golbasi-ilce-nufusu-ankara"

OUTPUT_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"
OUTPUT_FILE = OUTPUT_DIR / "golbasi_demographics.json"

GOLBASI_AREA_KM2 = 1364.0

RAW_AGE_BUCKETS_2023 = {
    "0-4": 8718,
    "5-9": 11357,
    "10-14": 11239,
    "15-19": 13956,
    "20-24": 14204,
    "25-29": 12194,
    "30-34": 11807,
    "35-39": 11943,
    "40-44": 12560,
    "45-49": 11277,
    "50-54": 10034,
    "55-59": 8459,
    "60-64": 6984,
    "65-69": 5257,
    "70-74": 3499,
    "75-79": 2018,
    "80-84": 1208,
    "85-89": 564,
    "90+": 327,
}

def parse_tr_int(text: str) -> int:
    """'29.306' gibi binlik ayraçlı Türkçe sayı metnini tam sayıya çevirir."""
    return int(text.replace(".", "").replace(",", "").strip())

def build_age_groups_summary() -> dict:
    """5 yıllık ham yaş kovalarını kullanıcı dostu 5 ana demografik grupta toplar."""
    b = RAW_AGE_BUCKETS_2023

    total_ref = sum(b.values())
    assert total_ref == 157605, f"Beklenen yaş toplamı 157605, gelen: {total_ref}"

    groups = [
        {"key": "0-14", "label": "0–14 yaş (Çocuk)", "count": b["0-4"] + b["5-9"] + b["10-14"]},
        {"key": "15-24", "label": "15–24 yaş (Genç)", "count": b["15-19"] + b["20-24"]},
        {
            "key": "25-44",
            "label": "25–44 yaş (Genç Yetişkin)",
            "count": b["25-29"] + b["30-34"] + b["35-39"] + b["40-44"],
        },
        {
            "key": "45-64",
            "label": "45–64 yaş (Orta Yaş)",
            "count": b["45-49"] + b["50-54"] + b["55-59"] + b["60-64"],
        },
        {
            "key": "65+",
            "label": "65+ yaş (İleri Yaş)",
            "count": b["65-69"] + b["70-74"] + b["75-79"] + b["80-84"] + b["85-89"] + b["90+"],
        },
    ]

    return {
        "year": 2023,
        "total_reference": total_ref,
        "groups": groups,
    }

def fetch_and_save_demographics():
    """2025 mahalle nüfus/cinsiyet verisini çekip doğrulayarak JSON dosyasına kaydeder."""
    print("Gölbaşı 2025 mahalle nüfus ve cinsiyet verileri çekiliyor...")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    headers = {"User-Agent": "Mozilla/5.0 (MahalleKarnesi/1.0)"}
    response = requests.get(NUFUSUNE_URL, headers=headers, timeout=20)
    response.raise_for_status()

    pattern = re.compile(
        r'<a href="/\d+-ankara-golbasi-[^"]+"[^>]*>([^<]+)</a></div>'
        r'<div role="cell"[^>]*>([\d.]+)</div>'
        r'<div role="cell"[^>]*>([\d.]+)</div>'
        r'<div role="cell"[^>]*>([\d.]+)</div>'
    )
    matches = pattern.findall(response.text)

    neighborhoods = []
    for raw_name, raw_total, raw_male, raw_female in matches:
        clean_name = html.unescape(raw_name).strip()
        total = parse_tr_int(raw_total)
        male = parse_tr_int(raw_male)
        female = parse_tr_int(raw_female)
        neighborhoods.append(
            {
                "name": clean_name,
                "total": total,
                "male": male,
                "female": female,
            }
        )

    district_total = sum(n["total"] for n in neighborhoods)
    district_male = sum(n["male"] for n in neighborhoods)
    district_female = sum(n["female"] for n in neighborhoods)

    assert len(neighborhoods) == 54, f"Beklenen mahalle sayısı 54, bulunan: {len(neighborhoods)}"
    assert district_total == 172810, f"Beklenen toplam nüfus 172810, bulunan: {district_total}"
    assert district_male == 87854, f"Beklenen erkek nüfusu 87854, bulunan: {district_male}"
    assert district_female == 84956, f"Beklenen kadın nüfusu 84956, bulunan: {district_female}"

    density_per_km2 = round(district_total / GOLBASI_AREA_KM2, 1)

    dataset = {
        "province": "Ankara",
        "district": {
            "name": "Gölbaşı",
            "year": 2025,
            "total": district_total,
            "male": district_male,
            "female": district_female,
            "area_km2": GOLBASI_AREA_KM2,
            "density_per_km2": density_per_km2,
        },
        "age_groups": build_age_groups_summary(),
        "neighborhoods": neighborhoods,
        "sources": {
            "population_and_gender": "TÜİK ADNKS (2025)",
            "age_groups": "TÜİK ADNKS (2023)",
            "area": "Harita Genel Müdürlüğü (1.364 km²)",
        },
    }

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(dataset, f, ensure_ascii=False, indent=2)

    print(
        f"Başarılı! {len(neighborhoods)} mahalle, ilçe toplamı={district_total}, "
        f"yoğunluk={density_per_km2} kişi/km² -> {OUTPUT_FILE}"
    )

if __name__ == "__main__":
    fetch_and_save_demographics()

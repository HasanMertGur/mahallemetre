from concurrent.futures import ThreadPoolExecutor, as_completed
import html
import json
from pathlib import Path
import re
import threading
import time
from typing import Dict, List, Set, Tuple
import requests

BACKEND_DIR = Path(__file__).resolve().parent.parent
RAW_DIR = BACKEND_DIR / "data" / "raw"
DEMO_CACHE_DIR = RAW_DIR / "demographics"
CITY_CENTERS_FILE = RAW_DIR / "turkey_city_centers.json"
DISTRICT_URLS_CACHE = DEMO_CACHE_DIR / "nufusune_district_urls.json"
OUTPUT_JSONL = DEMO_CACHE_DIR / "nufusune_mahalle_gender_2025.jsonl"

BASE_URL = "https://www.nufusune.com"
HEADERS = {"User-Agent": "Mozilla/5.0 (MahalleKarnesi/2.0; OpenDataResearch)"}

ROW_RE = re.compile(
    r'href=["\']/(\d+)-[^"\']+["\'][^>]*>([^<]+)</a></div>'
    r'\s*<div[^>]*>([\d.]+)</div>'
    r'\s*<div[^>]*>([\d.]+)</div>'
    r'\s*<div[^>]*>([\d.]+)</div>',
    re.S,
)

DIST_LINK_RE = re.compile(r'href=["\']/([a-z0-9-]+-ilce-nufusu-[a-z0-9-]+)["\']', re.I)

_THREAD_LOCAL = threading.local()
_WRITE_LOCK = threading.Lock()

def _get_session() -> requests.Session:
    """Her iş parçacığı (thread) için Keep-Alive HTTP oturumu açar."""
    if not hasattr(_THREAD_LOCAL, "session"):
        sess = requests.Session()
        sess.headers.update(HEADERS)
        _THREAD_LOCAL.session = sess
    return _THREAD_LOCAL.session

def _fetch_html(url: str, max_retries: int = 3) -> str:
    """HTTP 429/5xx veya geçici ağ hatalarında üstel bekleme (backoff) ile HTML indirir."""
    sess = _get_session()
    last_err = None
    for attempt in range(1, max_retries + 1):
        try:
            resp = sess.get(url, timeout=20)
            if resp.status_code == 429 or resp.status_code >= 500:
                raise requests.HTTPError(f"HTTP {resp.status_code}")
            resp.raise_for_status()
            return resp.text
        except Exception as err:
            last_err = err
            time.sleep((0.8 * attempt) if "429" not in str(err) else (2.5 * attempt))
    raise RuntimeError(f"İndirilemedi ({url}): {last_err}")

def discover_all_district_urls() -> List[Dict[str, str]]:
    """
    81 ilin '-ilceleri' sayfalarını tarayarak Türkiye'deki tüm 973 ilçenin
    mahalle/köy cinsiyet listesi URL'lerini çıkarır ve diske önbellekler.
    """
    DEMO_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    if DISTRICT_URLS_CACHE.exists() and DISTRICT_URLS_CACHE.stat().st_size > 10000:
        cached = json.loads(DISTRICT_URLS_CACHE.read_text(encoding="utf-8"))
        if len(cached) >= 970:
            print(f"Önbellekten {len(cached)} ilçe URL'si yüklendi -> {DISTRICT_URLS_CACHE.name}")
            return cached

    cities = json.loads(CITY_CENTERS_FILE.read_text(encoding="utf-8"))
    prov_slugs = sorted({c["key"] for c in cities if c.get("key")})
    assert len(prov_slugs) == 81, f"Beklenen il sayısı 81, bulunan: {len(prov_slugs)}"

    print(f"1/2 81 il için ilçe listesi URL'leri keşfediliyor...")
    seen_paths: Set[str] = set()
    entries: List[Dict[str, str]] = []

    def _scan_province(pslug: str) -> List[Dict[str, str]]:
        time.sleep(0.08)
        page_html = _fetch_html(f"{BASE_URL}/{pslug}-ilceleri")
        found = []
        for path in sorted(set(DIST_LINK_RE.findall(page_html))):
            dslug = path.split("-ilce-nufusu-", 1)[0]
            found.append({
                "url": f"{BASE_URL}/{path}",
                "province_slug": pslug,
                "district_slug": dslug,
            })
        return found

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(_scan_province, ps): ps for ps in prov_slugs}
        for fut in as_completed(futures):
            ps = futures[fut]
            rows = fut.result()
            for r in rows:
                if r["url"] not in seen_paths:
                    seen_paths.add(r["url"])
                    entries.append(r)

    entries.sort(key=lambda x: (x["province_slug"], x["district_slug"]))
    print(f"  Toplam benzersiz ilçe URL'si: {len(entries)} (beklenen ~973)")
    DISTRICT_URLS_CACHE.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")
    return entries

def load_completed_urls() -> Set[str]:
    """Daha önce indirilip JSONL dosyasına kaydedilmiş ilçe URL'lerini okur (kaldığı yerden devam için)."""
    done: Set[str] = set()
    if not OUTPUT_JSONL.exists():
        return done
    with open(OUTPUT_JSONL, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if obj.get("url"):
                    done.add(obj["url"])
            except Exception:
                continue
    return done

def parse_district_rows(page_html: str) -> List[Dict]:
    """Bir ilçe sayfasındaki tüm mahalle/köy (TÜİK kodu, Ad, Toplam, Erkek, Kadın) satırlarını ayıklar."""
    rows: List[Dict] = []
    seen_codes: Set[str] = set()
    for code, raw_name, tot_s, m_s, f_s in ROW_RE.findall(page_html):
        if code in seen_codes:
            continue
        try:
            total = int(tot_s.replace(".", "").strip())
            male = int(m_s.replace(".", "").strip())
            female = int(f_s.replace(".", "").strip())
        except ValueError:
            continue
        if male + female != total:
            continue
        seen_codes.add(code)
        rows.append({
            "code": code.strip(),
            "name": html.unescape(raw_name).strip(),
            "total": total,
            "male": male,
            "female": female,
        })
    return rows

def fetch_all_mahalle_gender():
    t0 = time.time()
    district_entries = discover_all_district_urls()
    completed = load_completed_urls()
    pending = [d for d in district_entries if d["url"] not in completed]

    print(
        f"2/2 Mahalle/köy 2025 cinsiyet verisi indiriliyor | "
        f"Toplam ilçe: {len(district_entries)} | Tamamlanmış: {len(completed)} | Kalan: {len(pending)}"
    )
    if not pending:
        print("Tüm ilçeler zaten indirilmiş!")
        return

    ok_count = 0
    err_count = 0
    rows_added = 0

    def _worker(item: Dict[str, str]) -> Tuple[Dict[str, str], List[Dict]]:
        time.sleep(0.10)
        page_html = _fetch_html(item["url"])
        return item, parse_district_rows(page_html)

    with open(OUTPUT_JSONL, "a", encoding="utf-8") as out_f:
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = {pool.submit(_worker, item): item for item in pending}
            done_now = 0
            for fut in as_completed(futures):
                item = futures[fut]
                done_now += 1
                try:
                    meta, parsed_rows = fut.result()
                    record = {
                        "url": meta["url"],
                        "province_slug": meta["province_slug"],
                        "district_slug": meta["district_slug"],
                        "rows": parsed_rows,
                    }
                    with _WRITE_LOCK:
                        out_f.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
                        out_f.flush()
                    ok_count += 1
                    rows_added += len(parsed_rows)
                except Exception as exc:
                    err_count += 1
                    print(f"  HATA [{item['province_slug']}/{item['district_slug']}]: {exc}")

                if done_now % 100 == 0 or done_now == len(pending):
                    elapsed = time.time() - t0
                    print(
                        f"  İlerleme: {done_now}/{len(pending)} "
                        f"(başarılı={ok_count}, hata={err_count}, eklenen kayıt={rows_added:,}, {elapsed:.1f} sn)"
                    )

    print(
        f"Tamamlandı ({time.time() - t0:.1f} sn) -> {OUTPUT_JSONL}\n"
        f"  Bu çalıştırmada: {ok_count} ilçe, {rows_added:,} mahalle/köy kaydı | Hata: {err_count}"
    )

if __name__ == "__main__":
    fetch_all_mahalle_gender()

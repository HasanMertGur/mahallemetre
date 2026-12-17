from pathlib import Path
import time
import requests

GEOFABRIK_TURKEY_URL = "https://download.geofabrik.de/europe/turkey-latest.osm.pbf"

RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"
TARGET_FILE = RAW_DIR / "turkey-latest.osm.pbf"
TEMP_FILE = RAW_DIR / "turkey-latest.osm.pbf.part"

def download_turkey_pbf():
    """turkey-latest.osm.pbf dosyasını Range desteğiyle (yarıda kesilse bile kaldığı bayttan devam ederek) indirir."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": "MahalleKarnesiApp/1.0 (egitim_projesi)"}

    head_resp = requests.head(GEOFABRIK_TURKEY_URL, headers=headers, timeout=20, allow_redirects=True)
    head_resp.raise_for_status()
    expected_bytes = int(head_resp.headers.get("Content-Length", "0"))
    supports_range = head_resp.headers.get("Accept-Ranges", "").lower() == "bytes"
    direct_url = head_resp.url or GEOFABRIK_TURKEY_URL

    if TARGET_FILE.exists() and expected_bytes > 0 and TARGET_FILE.stat().st_size == expected_bytes:
        print(f"Güncel dosya zaten mevcut ({expected_bytes / (1024 * 1024):.1f} MB): {TARGET_FILE}")
        return

    t0 = time.time()
    max_retries = 20

    for attempt in range(1, max_retries + 1):
        existing_bytes = TEMP_FILE.stat().st_size if TEMP_FILE.exists() else 0
        if expected_bytes > 0 and existing_bytes > expected_bytes:
            existing_bytes = 0
        if expected_bytes > 0 and existing_bytes == expected_bytes:
            break

        req_headers = dict(headers)
        file_mode = "wb"
        if supports_range and 0 < existing_bytes < expected_bytes:
            req_headers["Range"] = f"bytes={existing_bytes}-"
            file_mode = "ab"
            print(
                f"[Deneme {attempt}/{max_retries}] Kaldığı yerden devam ediyor "
                f"({existing_bytes / (1024 * 1024):.1f} / {expected_bytes / (1024 * 1024):.1f} MB)...",
                flush=True,
            )
        else:
            existing_bytes = 0
            print(
                f"[Deneme {attempt}/{max_retries}] İndirme başlıyor ({expected_bytes / (1024 * 1024):.1f} MB)...",
                flush=True,
            )

        downloaded_total = existing_bytes
        attempt_start = time.time()
        last_log_t = attempt_start

        try:
            with requests.get(direct_url, headers=req_headers, stream=True, timeout=60) as resp:
                resp.raise_for_status()
                if resp.status_code == 200 and file_mode == "ab":
                    file_mode = "wb"
                    downloaded_total = 0

                with open(TEMP_FILE, file_mode) as f:
                    for chunk in resp.iter_content(chunk_size=65536):
                        if not chunk:
                            continue
                        f.write(chunk)
                        downloaded_total += len(chunk)
                        now = time.time()
                        if now - last_log_t >= 15:
                            pct = (downloaded_total / expected_bytes * 100.0) if expected_bytes else 0.0
                            speed_kbs = (downloaded_total - existing_bytes) / 1024.0 / max(0.1, now - attempt_start)
                            print(
                                f"İlerleme: {downloaded_total / (1024 * 1024):.1f} / "
                                f"{expected_bytes / (1024 * 1024):.1f} MB (%{pct:.1f}) · {speed_kbs:.1f} KB/s",
                                flush=True,
                            )
                            last_log_t = now
            break
        except (requests.exceptions.RequestException, ConnectionError) as exc:
            print(f"Bağlantı kesildi ({exc}); 5 sn sonra kaldığı yerden tekrar denenecek...", flush=True)
            if attempt == max_retries:
                raise
            time.sleep(5)

    final_size = TEMP_FILE.stat().st_size if TEMP_FILE.exists() else 0
    if expected_bytes > 0 and final_size != expected_bytes:
        raise IOError(f"Eksik indirme! Beklenen: {expected_bytes} bayt, indirilen: {final_size} bayt")

    TEMP_FILE.replace(TARGET_FILE)
    elapsed = time.time() - t0
    print(f"Başarılı! {final_size / (1024 * 1024):.1f} MB dosya {elapsed:.1f} saniyede tamamlandı: {TARGET_FILE}")

if __name__ == "__main__":
    download_turkey_pbf()

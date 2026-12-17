import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo

BACKEND_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = BACKEND_DIR / "scripts"
DATA_DIR = BACKEND_DIR / "data"
LOGS_DIR = DATA_DIR / "logs"

LOCK_FILE = DATA_DIR / "update.lock"
STATUS_FILE = DATA_DIR / "update_status.json"
LOG_FILE = LOGS_DIR / "monthly_update.log"

STALE_LOCK_MAX_AGE_SEC = 6 * 3600

PIPELINE_STEPS = [
    ("osm_download", "Türkiye OSM PBF İndirme", "fetch_turkey_osm_pbf.py", 7200),
    ("pois_db", "Mekan (POI) R-Tree Veritabanı Derleme", "build_turkey_pois_db.py", 3600),
    ("scales", "3 Kademeli Ölçek & Dolmuş Kalibrasyonu", "analyze_turkey_scales.py", 1800),
    ("demographics", "TÜİK & HGM Demografi Veritabanı Derleme", "build_turkey_demographics_db.py", 1800),
]

def _istanbul_now() -> datetime:
    """İstanbul yerel saatini (Europe/Istanbul) döndürür."""
    try:
        return datetime.now(ZoneInfo("Europe/Istanbul"))
    except Exception:
        return datetime.now(timezone.utc)

def append_log(message: str) -> None:
    """Zaman damgalı Türkçe işlem kaydını monthly_update.log dosyasına ekler ve ekrana yazar."""
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    ts = _istanbul_now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {message}"
    print(line, flush=True)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass

def write_status_atomic(payload: Dict) -> None:
    """Güncelleme durum özetini (update_status.json) atomik şekilde diske yazar."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp_path = STATUS_FILE.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp_path, STATUS_FILE)

def _is_pid_running(pid: int) -> bool:
    """Kayıtlı PID'nin hâlâ çalışıp çalışmadığını güvenli biçimde kontrol eder."""
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except OSError:
        return False
    return True

def acquire_lock() -> bool:
    """
    Aynı anda iki güncelleme sürecinin çakışmasını önlemek için kilit dosyası alır.
    6 saatten eski veya ölü PID'ye ait bayat kilitler otomatik temizlenir.
    """
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if LOCK_FILE.exists():
        try:
            age_sec = time.time() - LOCK_FILE.stat().st_mtime
            lock_data = json.loads(LOCK_FILE.read_text(encoding="utf-8"))
            locked_pid = int(lock_data.get("pid") or 0)
            if age_sec < STALE_LOCK_MAX_AGE_SEC and (locked_pid == 0 or _is_pid_running(locked_pid)):
                append_log(
                    f"Başka bir güncelleme süreci aktif (PID={locked_pid}, yaş={int(age_sec)} sn); bu çalıştırma atlandı."
                )
                return False
            append_log(f"Bayat kilit dosyası temizleniyor (PID={locked_pid}, yaş={int(age_sec)} sn).")
        except Exception:
            age_sec = time.time() - LOCK_FILE.stat().st_mtime if LOCK_FILE.exists() else 999999
            if age_sec < STALE_LOCK_MAX_AGE_SEC:
                append_log("Aktif kilit dosyası algılandı; bu çalıştırma atlandı.")
                return False

    tmp_lock = LOCK_FILE.with_suffix(".lock.tmp")
    lock_payload = {
        "pid": os.getpid(),
        "started_at": _istanbul_now().isoformat(),
    }
    tmp_lock.write_text(json.dumps(lock_payload, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp_lock, LOCK_FILE)
    return True

def release_lock() -> None:
    """İşlem bittiğinde (hata alsa bile) kilit dosyasını kaldırır."""
    try:
        if LOCK_FILE.exists():
            LOCK_FILE.unlink()
    except Exception:
        pass

def _run_step(
    key: str,
    title: str,
    script_name: str,
    timeout_sec: int,
    dry_run: bool = False,
) -> Dict:
    """Tek bir veri güncelleme scriptini UTF-8 ortamında çalıştırır ve sonucunu döndürür."""
    script_path = SCRIPTS_DIR / script_name
    t0 = time.time()

    if not script_path.exists():
        msg = f"Script bulunamadı: {script_path}"
        append_log(f"[HATA] {title}: {msg}")
        return {
            "key": key,
            "name": title,
            "script": script_name,
            "status": "failed",
            "duration_sec": 0.0,
            "returncode": -1,
            "error_tail": msg,
        }

    if dry_run:
        append_log(f"[DRY-RUN] {title} ({script_name}) doğrulandı.")
        return {
            "key": key,
            "name": title,
            "script": script_name,
            "status": "dry_run_ok",
            "duration_sec": round(time.time() - t0, 3),
            "returncode": 0,
            "error_tail": "",
        }

    append_log(f"Başlıyor: {title} ({script_name})...")
    child_env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    try:
        proc = subprocess.run(
            [sys.executable, str(script_path)],
            cwd=str(BACKEND_DIR),
            env=child_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec,
        )
        duration = round(time.time() - t0, 2)
        if proc.returncode == 0:
            append_log(f"Tamamlandı: {title} ({duration:.1f} sn).")
            return {
                "key": key,
                "name": title,
                "script": script_name,
                "status": "ok",
                "duration_sec": duration,
                "returncode": 0,
                "error_tail": "",
            }

        combined_err = (proc.stderr or proc.stdout or "").strip()
        err_tail = combined_err[-600:] if combined_err else f"Çıkış kodu: {proc.returncode}"
        append_log(f"[HATA] {title} başarısız (kod={proc.returncode}, {duration:.1f} sn): {err_tail[-240:]}")
        return {
            "key": key,
            "name": title,
            "script": script_name,
            "status": "failed",
            "duration_sec": duration,
            "returncode": proc.returncode,
            "error_tail": err_tail,
        }
    except subprocess.TimeoutExpired:
        duration = round(time.time() - t0, 2)
        msg = f"Zaman aşımı ({timeout_sec} sn)"
        append_log(f"[HATA] {title}: {msg}")
        return {
            "key": key,
            "name": title,
            "script": script_name,
            "status": "timeout",
            "duration_sec": duration,
            "returncode": -2,
            "error_tail": msg,
        }
    except Exception as exc:
        duration = round(time.time() - t0, 2)
        msg = str(exc)
        append_log(f"[HATA] {title}: {msg}")
        return {
            "key": key,
            "name": title,
            "script": script_name,
            "status": "error",
            "duration_sec": duration,
            "returncode": -3,
            "error_tail": msg,
        }

def run_monthly_pipeline(dry_run: bool = False) -> int:
    """
    Aylık otomatik güncelleme hattını çalıştırır:
      1) OSM PBF indir -> 2) turkey_pois.db derle -> 3) turkey_scales.json kalibre et
      4) turkey_demographics.db güncelle (bağımsız)
    """
    if not acquire_lock():
        return 0

    started_dt = _istanbul_now()
    t_start = time.time()
    mode = "dry_run" if dry_run else "live"
    append_log(f"=== Aylık veri güncelleme hattı başlatıldı (mod={mode}) ===")

    step_results: List[Dict] = []
    try:
        r_osm = _run_step(*PIPELINE_STEPS[0], dry_run=dry_run)
        step_results.append(r_osm)
        osm_ok = r_osm["status"] in {"ok", "dry_run_ok"}

        if osm_ok:
            r_pois = _run_step(*PIPELINE_STEPS[1], dry_run=dry_run)
        else:
            r_pois = {
                "key": PIPELINE_STEPS[1][0],
                "name": PIPELINE_STEPS[1][1],
                "script": PIPELINE_STEPS[1][2],
                "status": "skipped",
                "duration_sec": 0.0,
                "returncode": None,
                "error_tail": "OSM indirme başarısız olduğu için mevcut canlı veritabanı korundu.",
            }
            append_log("Atlandı: Mekan (POI) R-Tree Veritabanı Derleme (OSM indirme başarısız).")
        step_results.append(r_pois)
        pois_ok = r_pois["status"] in {"ok", "dry_run_ok"}

        if pois_ok:
            r_scales = _run_step(*PIPELINE_STEPS[2], dry_run=dry_run)
        else:
            r_scales = {
                "key": PIPELINE_STEPS[2][0],
                "name": PIPELINE_STEPS[2][1],
                "script": PIPELINE_STEPS[2][2],
                "status": "skipped",
                "duration_sec": 0.0,
                "returncode": None,
                "error_tail": "POI derleme çalışmadığı için mevcut ölçek kalibrasyonu korundu.",
            }
            append_log("Atlandı: 3 Kademeli Ölçek Kalibrasyonu.")
        step_results.append(r_scales)

        r_demo = _run_step(*PIPELINE_STEPS[3], dry_run=dry_run)
        step_results.append(r_demo)

        finished_dt = _istanbul_now()
        total_dur = round(time.time() - t_start, 2)
        all_ok = all(r["status"] in {"ok", "dry_run_ok"} for r in step_results)
        any_ok = any(r["status"] in {"ok", "dry_run_ok"} for r in step_results)

        if dry_run and all_ok:
            overall_status = "dry_run"
        elif all_ok:
            overall_status = "success"
        elif any_ok:
            overall_status = "partial_error"
        else:
            overall_status = "failed"

        status_payload = {
            "status": overall_status,
            "mode": mode,
            "started_at": started_dt.isoformat(),
            "finished_at": finished_dt.isoformat(),
            "duration_sec": total_dur,
            "steps": step_results,
        }
        write_status_atomic(status_payload)
        append_log(f"=== Güncelleme tamamlandı: durum={overall_status}, süre={total_dur:.1f} sn ===")
        return 0 if all_ok else 1
    finally:
        release_lock()

def main() -> None:
    parser = argparse.ArgumentParser(description="MahalleMetre aylık otomatik veri güncelleme aracı.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Büyük indirme ve derlemeleri çalıştırmadan kilit, log ve script yollarını test eder.",
    )
    args = parser.parse_args()
    sys.exit(run_monthly_pipeline(dry_run=args.dry_run))

if __name__ == "__main__":
    main()

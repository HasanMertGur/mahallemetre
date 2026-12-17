from datetime import datetime, timedelta, timezone
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import threading
from typing import Dict, Optional
from zoneinfo import ZoneInfo

from app.services.geo_admin import reload_districts_index
from app.services.scoring import reload_scales_data

logger = logging.getLogger("mahallemetre.scheduler")

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
UPDATE_SCRIPT = BACKEND_DIR / "scripts" / "run_monthly_update.py"
STATUS_FILE = BACKEND_DIR / "data" / "update_status.json"

SCHEDULE_DESCRIPTION = "Her ayın 4'ü saat 04:00 (Europe/Istanbul)"

_LOCK = threading.Lock()
_STOP_EVENT = threading.Event()
_SCHEDULER_THREAD: Optional[threading.Thread] = None
_RUNNING_NOW = False

def _get_istanbul_tz():
    """Türkiye saat dilimini (Europe/Istanbul) döndürür; yoksa sabit UTC+3 yedeği verir."""
    try:
        return ZoneInfo("Europe/Istanbul")
    except Exception:
        return timezone(timedelta(hours=3))

def compute_next_run(now: Optional[datetime] = None) -> datetime:
    """
    Verilen andan sonraki ilk 'ayın 4'ü saat 04:00:00 (Europe/Istanbul)' zamanını hesaplar.
    Şu an ayın 4'ü saat 04:00 veya sonrasındaysak sonraki ayın 4'üne (Aralık ise Ocak'a) geçer.
    """
    tz = _get_istanbul_tz()
    ref = now.astimezone(tz) if now is not None else datetime.now(tz)
    candidate = ref.replace(day=4, hour=4, minute=0, second=0, microsecond=0)
    if candidate <= ref:
        if ref.month == 12:
            candidate = candidate.replace(year=ref.year + 1, month=1, day=4)
        else:
            candidate = candidate.replace(month=ref.month + 1, day=4)
    return candidate

def _run_update_and_reload() -> None:
    """Alt süreçte veri güncellemesini çalıştırır ve bitince çalışan sunucudaki önbellekleri yeniler."""
    global _RUNNING_NOW
    if not UPDATE_SCRIPT.exists():
        logger.warning("Aylık güncelleme scripti bulunamadı: %s", UPDATE_SCRIPT)
        return

    with _LOCK:
        _RUNNING_NOW = True
    try:
        logger.info("Zamanlanmış aylık veri güncellemesi başlatılıyor (%s)...", UPDATE_SCRIPT.name)
        child_env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        proc = subprocess.run(
            [sys.executable, str(UPDATE_SCRIPT)],
            cwd=str(BACKEND_DIR),
            env=child_env,
        )
        scales_ok = reload_scales_data()
        districts_cnt = reload_districts_index()
        logger.info(
            "Aylık güncelleme tamamlandı (kod=%s) | Ölçekler yenilendi=%s, İlçe sınırı=%s.",
            proc.returncode,
            scales_ok,
            districts_cnt,
        )
    except Exception as exc:
        logger.exception("Zamanlanmış aylık güncelleme sırasında hata oluştu: %s", exc)
    finally:
        with _LOCK:
            _RUNNING_NOW = False

def _scheduler_loop() -> None:
    """Kapanış sinyaline duyarlı (60 sn adımlı) arka plan zamanlayıcı döngüsü."""
    tz = _get_istanbul_tz()
    next_run = compute_next_run()
    logger.info("Aylık otomatik veri zamanlayıcısı hazır. Bir sonraki çalışma: %s", next_run.isoformat())

    while not _STOP_EVENT.is_set():
        now = datetime.now(tz)
        remaining = (next_run - now).total_seconds()
        if remaining <= 0:
            _run_update_and_reload()
            next_run = compute_next_run()
            logger.info("Sonraki aylık veri güncellemesi planlandı: %s", next_run.isoformat())
            continue

        _STOP_EVENT.wait(timeout=min(60.0, remaining))

def start_monthly_scheduler() -> bool:
    """Uygulama açılışında aylık veri zamanlayıcısını güvenli ve tekil (idempotent) olarak başlatır."""
    global _SCHEDULER_THREAD
    if os.environ.get("DISABLE_AUTO_UPDATER") == "1":
        logger.info("DISABLE_AUTO_UPDATER=1 nedeniyle yerleşik zamanlayıcı devre dışı bırakıldı.")
        return False

    with _LOCK:
        if _SCHEDULER_THREAD is not None and _SCHEDULER_THREAD.is_alive():
            return True
        _STOP_EVENT.clear()
        _SCHEDULER_THREAD = threading.Thread(
            target=_scheduler_loop,
            name="mahallemetre-monthly-updater",
            daemon=True,
        )
        _SCHEDULER_THREAD.start()
        return True

def stop_monthly_scheduler() -> None:
    """Uygulama kapanırken veya reload sırasında zamanlayıcı iş parçacığını temizce durdurur."""
    global _SCHEDULER_THREAD
    _STOP_EVENT.set()
    with _LOCK:
        t = _SCHEDULER_THREAD
        _SCHEDULER_THREAD = None
    if t is not None and t.is_alive():
        t.join(timeout=2.0)

def get_scheduler_status() -> Dict:
    """Zamanlayıcının çalışma durumunu ve en son veri güncelleme özetini salt-okunur olarak döndürür."""
    disabled = os.environ.get("DISABLE_AUTO_UPDATER") == "1"
    with _LOCK:
        thread_alive = _SCHEDULER_THREAD is not None and _SCHEDULER_THREAD.is_alive()
        running_now = _RUNNING_NOW

    last_update: Optional[Dict] = None
    if STATUS_FILE.exists():
        try:
            last_update = json.loads(STATUS_FILE.read_text(encoding="utf-8"))
        except Exception:
            last_update = None

    return {
        "enabled": (not disabled) and thread_alive,
        "schedule": SCHEDULE_DESCRIPTION,
        "timezone": "Europe/Istanbul",
        "next_run_istanbul": None if disabled else compute_next_run().isoformat(),
        "running_now": running_now,
        "last_update": last_update,
    }

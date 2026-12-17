from datetime import datetime, timezone
from email.message import EmailMessage
import json
import os
from pathlib import Path
import smtplib
import time
from typing import Dict, List, Tuple

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
ENV_FILE = BACKEND_DIR / ".env"
FEEDBACK_LOG_FILE = BACKEND_DIR / "data" / "feedback_messages.jsonl"

RATE_LIMIT_WINDOW_SEC = 60.0
MAX_REQUESTS_PER_WINDOW = 5
IP_REQUEST_TIMESTAMPS: Dict[str, List[float]] = {}

FEEDBACK_TYPE_LABELS: Dict[str, str] = {
    "missing": "Eksik Mekan",
    "wrong_category": "Yanlış Kategori",
    "closed": "Kapanmış / Taşınmış Mekan",
    "suggestion": "Görüş / Öneri",
    "complaint": "Şikayet / Hata",
    "other": "Diğer",
}

def load_smtp_settings() -> Dict[str, str]:
    """
    Ek kütüphane (python-dotenv) gerektirmeden backend/.env dosyasını ve sistem ortam değişkenlerini okur.
    Şifreler kesinlikle kaynak koda gömülmez; yalnızca çalışma anında .env'den alınır.
    """
    settings: Dict[str, str] = {}
    if ENV_FILE.exists():
        try:
            for raw_line in ENV_FILE.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                settings[key.strip()] = val.strip().strip('"').strip("'")
        except Exception:
            pass

    for env_key in ["SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD", "FEEDBACK_TO_EMAIL"]:
        if os.environ.get(env_key):
            settings[env_key] = os.environ[env_key].strip()

    return settings

def check_rate_limit(client_ip: str) -> Tuple[bool, int]:
    """Dakika başına IP bazlı basit hız sınırı kontrolü yapar; aşılırsa kalan saniyeyi döndürür."""
    now = time.time()
    if len(IP_REQUEST_TIMESTAMPS) > 256:
        expired_ips = [
            ip
            for ip, tss in IP_REQUEST_TIMESTAMPS.items()
            if not tss or (now - tss[-1]) >= RATE_LIMIT_WINDOW_SEC
        ]
        for ip in expired_ips:
            IP_REQUEST_TIMESTAMPS.pop(ip, None)

    recent = [ts for ts in IP_REQUEST_TIMESTAMPS.get(client_ip, []) if now - ts < RATE_LIMIT_WINDOW_SEC]
    if len(recent) >= MAX_REQUESTS_PER_WINDOW:
        retry_after = max(1, int(RATE_LIMIT_WINDOW_SEC - (now - recent[0])))
        IP_REQUEST_TIMESTAMPS[client_ip] = recent
        return False, retry_after

    recent.append(now)
    IP_REQUEST_TIMESTAMPS[client_ip] = recent
    return True, 0

def save_feedback_locally(record: Dict) -> bool:
    """Mail sunucusu ayarlı olmasa veya hata verse bile gelen bildirimi asla kaybetmemek için JSONL dosyasına yazar."""
    try:
        FEEDBACK_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(FEEDBACK_LOG_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        return True
    except Exception:
        return False

def send_feedback_email(record: Dict) -> Tuple[bool, str]:
    """
    .env dosyasında SMTP_USER ve SMTP_PASSWORD tanımlıysa bildirimi senin e-posta adresine gönderir.
    Reply-To alanına kullanıcının e-postasını eklediği için tek tıkla kullanıcıya yanıt verebilirsin.
    """
    cfg = load_smtp_settings()
    smtp_user = cfg.get("SMTP_USER", "")
    smtp_password = cfg.get("SMTP_PASSWORD", "")
    smtp_host = cfg.get("SMTP_HOST", "smtp.gmail.com")
    try:
        smtp_port = int(cfg.get("SMTP_PORT", "587") or 587)
    except ValueError:
        smtp_port = 587
    to_email = cfg.get("FEEDBACK_TO_EMAIL", "") or smtp_user

    if not smtp_user or not smtp_password:
        return False, "smtp_not_configured"

    type_label = FEEDBACK_TYPE_LABELS.get(record["feedback_type"], record["feedback_type"])
    loc_text = " ".join(str(record.get("location") or "Belirtilmedi").splitlines()).strip() or "Belirtilmedi"
    reply_email = " ".join(str(record["email"]).splitlines()).strip()

    msg = EmailMessage()
    msg["Subject"] = f"[MahalleMetre · {type_label}] {loc_text}"
    msg["From"] = smtp_user
    msg["To"] = to_email
    msg["Reply-To"] = reply_email

    coords_text = (
        f"{record['lat']:.5f}, {record['lon']:.5f}"
        if record.get("lat") is not None and record.get("lon") is not None
        else "Belirtilmedi"
    )

    msg.set_content(
        "\n".join(
            [
                "MahalleMetre üzerinden yeni bir kullanıcı bildirimi / mesajı geldi:",
                "",
                f"Tür          : {type_label}",
                f"Gönderen Mail: {record['email']}",
                f"Konum        : {loc_text}",
                f"Koordinat    : {coords_text}",
                f"Tarih (UTC)  : {record['created_at']}",
                "",
                "Mesaj:",
                "----------------------------------------",
                record["message"],
                "----------------------------------------",
            ]
        )
    )

    try:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
            server.starttls()
            server.login(smtp_user, smtp_password)
            server.send_message(msg)
        return True, "sent"
    except Exception as exc:
        return False, str(exc)

def submit_feedback(payload: Dict, client_ip: str) -> Tuple[int, Dict]:
    """Bildirimi hız sınırından geçirir, yerel dosyaya yedekler ve SMTP açıksa mail ile iletir."""
    allowed, retry_after = check_rate_limit(client_ip)
    if not allowed:
        return 429, {
            "ok": False,
            "message": f"Çok sık bildirim gönderildi. Lütfen {retry_after} saniye sonra tekrar dene.",
        }

    record = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "email": payload["email"].strip(),
        "feedback_type": payload["feedback_type"],
        "message": payload["message"].strip(),
        "location": (payload.get("location") or "").strip(),
        "lat": payload.get("lat"),
        "lon": payload.get("lon"),
        "client_ip": client_ip,
    }

    saved = save_feedback_locally(record)
    emailed, email_reason = send_feedback_email(record)

    if emailed:
        user_msg = "Mesajın e-posta olarak iletildi ve kaydedildi. Teşekkürler!"
    elif email_reason == "smtp_not_configured":
        user_msg = "Mesajın sunucuya kaydedildi (SMTP mail ayarı henüz yapılmadı). Teşekkürler!"
    else:
        user_msg = "Mesajın sunucuya güvenli şekilde kaydedildi. Teşekkürler!"

    return 200, {
        "ok": True,
        "saved": saved,
        "emailed": emailed,
        "message": user_msg,
    }

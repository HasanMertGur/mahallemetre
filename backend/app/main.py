from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.schemas.neighborhood import (
    CommuteRequest,
    CompareRequest,
    DemographicsRequest,
    FeedbackRequest,
    PdfReportRequest,
    ScoreRequest,
)
from app.services.commute import get_commute_report
from app.services.demographics import TURKEY_DEMO_DB_FILE, get_demographics_report
from app.services.feedback import submit_feedback
from app.services.pdf_report import build_report_pdf, safe_filename_slug
from app.services.scheduler import (
    get_scheduler_status,
    start_monthly_scheduler,
    stop_monthly_scheduler,
)
from app.services.scoring import calculate_location_score
from app.services.spatial import (
    TURKEY_DB_FILE,
    get_total_pois_count,
)

@asynccontextmanager
async def lifespan(_app: FastAPI):
    start_monthly_scheduler()
    try:
        yield
    finally:
        stop_monthly_scheduler()

app = FastAPI(
    title="MahalleMetre API",
    description="MahalleMetre — Türkiye geneli (81 il, 973 ilçe) açık veri tabanlı kişiselleştirilebilir konum ve yaşanabilirlik motoru.",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],  
    allow_headers=["*"],

)

@app.middleware("http")
async def disable_frontend_cache(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if request.url.path == "/" or request.url.path.startswith(("/js/", "/css/")):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return response

@app.get("/api/health")
def health_check():
    return {
        "status": "ok",
        "coverage": "Türkiye (81 İl · 973 İlçe)",
        "total_pois_loaded": get_total_pois_count(),
        "db_mode": "sqlite_rtree" if TURKEY_DB_FILE.exists() else "json_fallback",
        "demographics_db_ready": TURKEY_DEMO_DB_FILE.exists(),
    }

@app.get("/api/update-status")
def update_status():
    return get_scheduler_status()

@app.post("/api/score")
def get_location_report(payload: ScoreRequest):
    weights_dict = payload.weights.model_dump() if payload.weights else None

    report = calculate_location_score(
        lat=payload.lat,
        lon=payload.lon,
        radius_meters=payload.radius_meters,
        weights=weights_dict,
        scale_scope=payload.scale_scope,
        province=payload.province,
        district=payload.district,
        include_map_pois=True,
    )

    report["label"] = (payload.label or "").strip() or "Seçilen Konum"
    return report

@app.post("/api/compare")
def compare_locations(payload: CompareRequest):
    weights_dict = payload.weights.model_dump() if payload.weights else None
    results = []

    for loc in payload.locations:
        report = calculate_location_score(
            lat=loc.lat,
            lon=loc.lon,
            radius_meters=payload.radius_meters,
            weights=weights_dict,
            scale_scope=payload.scale_scope,
        )
        report["label"] = loc.label.strip() or "Konum"
        results.append(report)

    ranked = sorted(results, key=lambda r: r["overall_score"], reverse=True)
    winner = ranked[0]
    runner_up = ranked[1]
    diff = winner["overall_score"] - runner_up["overall_score"]
    tied_winners = [r["label"] for r in ranked if r["overall_score"] == winner["overall_score"]]

    if len(tied_winners) >= 2:
        joined_tied = f"{', '.join(tied_winners[:-1])} ve {tied_winners[-1]}"
        comparison_summary = (
            f"Önceliklerine göre {joined_tied} konumları "
            f"{winner['overall_score']}/100 puanla başa baş görünüyor."
        )
    else:
        comparison_summary = (
            f"Seçtiğin önceliklere göre {winner['label']} ({winner['overall_score']}/100), "
            f"{runner_up['label']} konumunun ({runner_up['overall_score']}/100) "
            f"{diff} puan önünde görünüyor."
        )

    return {
        "radius_meters": payload.radius_meters,
        "comparison_summary": comparison_summary,
        "locations": results,
    }

@app.post("/api/demographics")
def get_location_demographics(payload: DemographicsRequest):
    return get_demographics_report(
        neighborhood=payload.neighborhood,
        district=payload.district,
        province=payload.province,
        label=payload.label,
        lat=payload.lat,
        lon=payload.lon,
    )

@app.post("/api/commute")
def get_location_commute(payload: CommuteRequest):
    return get_commute_report(
        lat=payload.lat,
        lon=payload.lon,
        city_key=payload.city_key,
        province=payload.province,
        dest_lat=payload.dest_lat,
        dest_lon=payload.dest_lon,
        dest_label=payload.dest_label,
    )

@app.post("/api/feedback")
def create_feedback(payload: FeedbackRequest, request: Request):
    client_ip = request.client.host if request.client else "unknown"
    if client_ip in {"127.0.0.1", "::1"}:
        cf_ip = (request.headers.get("CF-Connecting-IP") or "").strip()
        xff = (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        client_ip = cf_ip or xff or client_ip
    status_code, result = submit_feedback(payload.model_dump(), client_ip)
    if status_code >= 400:
        raise HTTPException(status_code=status_code, detail=result["message"])
    return result

@app.post("/api/report/pdf")
def export_report_pdf(payload: PdfReportRequest):
    weights_dict = payload.weights.model_dump() if payload.weights else None
    label = (payload.label or "").strip() or f"Seçilen Nokta ({payload.lat:.4f}, {payload.lon:.4f})"

    score_report = calculate_location_score(
        lat=payload.lat,
        lon=payload.lon,
        radius_meters=payload.radius_meters,
        weights=weights_dict,
        scale_scope=payload.scale_scope,
        province=payload.province,
        district=payload.district,
    )
    demographics = get_demographics_report(
        neighborhood=payload.neighborhood,
        district=payload.district,
        province=payload.province,
        label=label,
        lat=payload.lat,
        lon=payload.lon,
    )
    commute = get_commute_report(
        lat=payload.lat,
        lon=payload.lon,
        city_key=payload.city_key,
        province=payload.province,
        dest_lat=payload.dest_lat,
        dest_lon=payload.dest_lon,
        dest_label=payload.dest_label,
    )

    pdf_bytes = build_report_pdf(
        score_report=score_report,
        demographics=demographics,
        commute=commute,
        label=label,
    )
    filename = safe_filename_slug(label)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

# Tüm /api/* uçlarının önceliğini korumak için statik dosyalar en sonda bağlanır
FRONTEND_DIR = Path(__file__).resolve().parent.parent.parent / "frontend"
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")

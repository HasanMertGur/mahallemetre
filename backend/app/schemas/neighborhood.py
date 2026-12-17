from typing import List, Literal, Optional
from pydantic import BaseModel, Field, field_validator

def _trim_opt_str(v: object, max_len: int) -> Optional[str]:
    """İsteğe bağlı metin alanlarını kırpar ve uzun adres dizgilerinin 422 hatası vermesini önler."""
    if v is None:
        return None
    s = str(v).strip()
    return s[:max_len] if len(s) > max_len else s

class WeightsInput(BaseModel):
    transit: float = Field(default=5.0, ge=1.0, le=10.0)
    health: float = Field(default=5.0, ge=1.0, le=10.0)
    daily: float = Field(default=5.0, ge=1.0, le=10.0)
    green: float = Field(default=5.0, ge=1.0, le=10.0)
    sports: float = Field(default=5.0, ge=1.0, le=10.0)
    education: float = Field(default=5.0, ge=1.0, le=10.0)
    social: float = Field(default=5.0, ge=1.0, le=10.0)

class ScoreRequest(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)
    radius_meters: float = Field(default=600.0, ge=100.0, le=3000.0)
    weights: Optional[WeightsInput] = None
    label: Optional[str] = Field(default=None, max_length=240)
    scale_scope: Literal["turkey", "province", "district"] = "turkey"
    province: Optional[str] = Field(default=None, max_length=120)
    district: Optional[str] = Field(default=None, max_length=240)

    @field_validator("label", "district", mode="before")
    @classmethod
    def trim_score_labels(cls, v: object) -> Optional[str]:
        return _trim_opt_str(v, 240)

    @field_validator("province", mode="before")
    @classmethod
    def trim_score_province(cls, v: object) -> Optional[str]:
        return _trim_opt_str(v, 120)

class CompareLocationItem(BaseModel):
    label: str = Field(..., min_length=1, max_length=240)
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)

    @field_validator("label", mode="before")
    @classmethod
    def trim_compare_label(cls, v: object) -> object:
        if isinstance(v, str):
            trimmed = v.strip()
            return trimmed[:240]
        return v

class CompareRequest(BaseModel):
    locations: List[CompareLocationItem] = Field(..., min_length=2, max_length=4)
    radius_meters: float = Field(default=600.0, ge=100.0, le=3000.0)
    weights: Optional[WeightsInput] = None
    scale_scope: Literal["turkey", "province", "district"] = "turkey"

class DemographicsRequest(BaseModel):
    neighborhood: Optional[str] = Field(default=None, max_length=240)
    district: Optional[str] = Field(default=None, max_length=240)
    province: Optional[str] = Field(default=None, max_length=120)
    label: Optional[str] = Field(default=None, max_length=240)
    lat: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    lon: Optional[float] = Field(default=None, ge=-180.0, le=180.0)

    @field_validator("neighborhood", "district", "label", mode="before")
    @classmethod
    def trim_demo_texts(cls, v: object) -> Optional[str]:
        return _trim_opt_str(v, 240)

    @field_validator("province", mode="before")
    @classmethod
    def trim_demo_province(cls, v: object) -> Optional[str]:
        return _trim_opt_str(v, 120)

class CommuteRequest(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)
    city_key: Optional[str] = Field(default=None, max_length=40)
    province: Optional[str] = Field(default=None, max_length=120)
    dest_lat: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    dest_lon: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    dest_label: Optional[str] = Field(default=None, max_length=240)

    @field_validator("dest_label", mode="before")
    @classmethod
    def trim_commute_dest(cls, v: object) -> Optional[str]:
        return _trim_opt_str(v, 240)

class FeedbackRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=150, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    feedback_type: Literal[
        "missing",
        "wrong_category",
        "closed",
        "suggestion",
        "complaint",
        "other",
    ] = "missing"
    message: str = Field(..., min_length=5, max_length=2000)
    location: Optional[str] = Field(default="", max_length=240)
    lat: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    lon: Optional[float] = Field(default=None, ge=-180.0, le=180.0)

    @field_validator("email", mode="before")
    @classmethod
    def clean_email(cls, v: object) -> object:
        return v.strip() if isinstance(v, str) else v

    @field_validator("location", mode="before")
    @classmethod
    def trim_feedback_loc(cls, v: object) -> Optional[str]:
        return _trim_opt_str(v, 240)

    @field_validator("message")
    @classmethod
    def reject_blank_message(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 5:
            raise ValueError("Mesaj en az 5 anlamlı karakter içermelidir.")
        return cleaned

class PdfReportRequest(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)
    radius_meters: float = Field(default=600.0, ge=100.0, le=3000.0)
    weights: Optional[WeightsInput] = None
    scale_scope: Literal["turkey", "province", "district"] = "turkey"
    label: Optional[str] = Field(default=None, max_length=240)
    neighborhood: Optional[str] = Field(default=None, max_length=240)
    district: Optional[str] = Field(default=None, max_length=240)
    province: Optional[str] = Field(default=None, max_length=120)
    city_key: Optional[str] = Field(default=None, max_length=40)
    dest_lat: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    dest_lon: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    dest_label: Optional[str] = Field(default=None, max_length=240)

    @field_validator("label", "neighborhood", "district", "dest_label", mode="before")
    @classmethod
    def trim_pdf_texts(cls, v: object) -> Optional[str]:
        return _trim_opt_str(v, 240)

    @field_validator("province", mode="before")
    @classmethod
    def trim_pdf_province(cls, v: object) -> Optional[str]:
        return _trim_opt_str(v, 120)
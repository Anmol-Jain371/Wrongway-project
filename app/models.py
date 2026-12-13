"""Request and response models.

Language and category values are restricted here rather than in the UI so a
hand-rolled request cannot store nonsense.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

Language = Literal["en-IN", "kn-IN", "hi-IN", "ta-IN", "te-IN", "mr-IN"]
Category = Literal[
    "wrong_way",
    "wrong_side_parking",
    "signal_violation",
    "dangerous_driving",
    "other",
]
Vehicle = Literal["two_wheeler", "car", "auto", "bus", "truck", "unknown"]
LocationSource = Literal["gps", "manual_pin", "typed"]
InputChannel = Literal["web_speech", "server_asr", "typed", "preset", "edge_sensor"]


class ReportIn(BaseModel):
    description: str = Field(min_length=1, max_length=2000)
    language: Language = "en-IN"
    category: Category | None = None
    vehicles: list[Vehicle] = Field(default_factory=list)
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    accuracy_m: float | None = Field(default=None, ge=0, le=100000)
    location_source: LocationSource = "gps"
    location_label: str | None = Field(default=None, max_length=120)
    observed_bearing_deg: float | None = Field(default=None, ge=0, le=360)
    input_channel: InputChannel = "typed"

    @field_validator("description")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("description must not be empty")
        return cleaned

    @field_validator("location_label")
    @classmethod
    def _clean_label(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class ExtractIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    language: Language = "en-IN"


class WitnessIn(BaseModel):
    """A second citizen confirming a report they saw too.

    `voter` is the older browser-side token and is still accepted so a client
    that has not fetched a device token can confirm. When the request carries a
    server-signed `X-Wrongway-Device` header, that identity wins.
    """

    voter: str | None = Field(default=None, min_length=8, max_length=64,
                             pattern=r"^[A-Za-z0-9_-]+$")


class ExtractionOut(BaseModel):
    category: Category
    category_label: str
    vehicles: list[Vehicle]
    location_label: str | None
    method: str = "rule_based"
    anchor: dict | None = None


class TelemetrySampleIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    speed_mps: float = Field(ge=0, le=80)
    heading_deg: float = Field(ge=0, le=360)
    accuracy_m: float | None = Field(default=None, ge=0, le=100000)
    timestamp_ms: float = Field(ge=0)
    yaw_rate_dps: float | None = Field(default=None, ge=-720, le=720)
    optical_flow_opposing: bool = False


class TelemetryIngestIn(BaseModel):
    samples: list[TelemetrySampleIn] = Field(min_length=1, max_length=60)
    vehicle_hint: Vehicle = "two_wheeler"
    language: Language = "en-IN"
    is_simulated: bool = False
    auto_submit: bool = True
    peer_witness_tokens: list[str] = Field(default_factory=list, max_length=10)


class TelemetryBundleIn(BaseModel):
    bundle_id: str = Field(min_length=4, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    events: list[TelemetryIngestIn] = Field(min_length=1, max_length=25)


class TamperCheckIn(BaseModel):
    public_id: str = Field(min_length=4, max_length=48)
    fake_description: str | None = Field(default=None, max_length=500)

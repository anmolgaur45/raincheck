from typing import NamedTuple

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from raincheck.config import TIMEZONE

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
AIR_QUALITY_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"

FORECAST_HOURLY = [
    "temperature_2m",
    "apparent_temperature",
    "relative_humidity_2m",
    "precipitation_probability",
    "precipitation",
    "weather_code",
    "wind_speed_10m",
    "uv_index",
    "cloud_cover",
    "visibility",
]

AIR_QUALITY_HOURLY = ["pm2_5", "pm10", "us_aqi", "dust"]

ARCHIVE_HOURLY = [
    "temperature_2m",
    "apparent_temperature",
    "precipitation",
    "relative_humidity_2m",
    "wind_speed_10m",
    "cloud_cover",
]


class ApiResponse(NamedTuple):
    request_url: str
    body: str


def _build_session() -> requests.Session:
    # Retrying a 400 is pointless, Open-Meteo returns it for a malformed query
    # and it will stay malformed. Only rate limits and server faults are worth
    # a second attempt.
    retry = Retry(
        total=5,
        backoff_factor=1.0,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset(["GET"]),
    )
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


SESSION = _build_session()


def _get(url: str, params: dict) -> ApiResponse:
    resp = SESSION.get(url, params=params, timeout=90)
    resp.raise_for_status()
    return ApiResponse(resp.url, resp.text)


def fetch_forecast(lat: float, lon: float, days: int = 16) -> ApiResponse:
    return _get(
        FORECAST_URL,
        {
            "latitude": lat,
            "longitude": lon,
            "hourly": ",".join(FORECAST_HOURLY),
            "forecast_days": days,
            "timezone": TIMEZONE,
        },
    )


def fetch_air_quality(lat: float, lon: float, days: int = 7) -> ApiResponse:
    return _get(
        AIR_QUALITY_URL,
        {
            "latitude": lat,
            "longitude": lon,
            "hourly": ",".join(AIR_QUALITY_HOURLY),
            "forecast_days": days,
            "timezone": TIMEZONE,
        },
    )


def fetch_archive(lat: float, lon: float, start_date: str, end_date: str) -> ApiResponse:
    return _get(
        ARCHIVE_URL,
        {
            "latitude": lat,
            "longitude": lon,
            "start_date": start_date,
            "end_date": end_date,
            "hourly": ",".join(ARCHIVE_HOURLY),
            "timezone": TIMEZONE,
        },
    )

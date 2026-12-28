
import requests

from datetime import date
from core.config import setting


API_URL = "https://api.football-data.org/v4"

LEAGUES = {
    "PL": "Premier League",
    "PD": "La Liga",
    "SA": "Serie A",
    "BL1": "Bundesliga",
    "FL1": "Ligue 1",
}



def fetch_competition_matches(
    competition_code,
    date_from=None,
    date_to=None,
):
    token = setting("FOOTBALL_DATA_TOKEN").strip()

    if not token:
        raise RuntimeError(
            "Chybí FOOTBALL_DATA_TOKEN ve Streamlit Secrets."
        )

    if competition_code not in LEAGUES:
        raise ValueError("Nepodporovaná fotbalová liga.")

    params = {
        "season": 2026,
    }

    if date_from:
        params["dateFrom"] = date_from.isoformat()

    if date_to:
        params["dateTo"] = date_to.isoformat()

    response = requests.get(
        f"{API_URL}/competitions/{competition_code}/matches",
        headers={"X-Auth-Token": token},
        params=params,
        timeout=30,
    )

    if response.status_code == 429:
        raise RuntimeError(
            "Byl překročen limit požadavků fotbalového API."
        )

    if response.status_code == 403:
        raise RuntimeError(
            "API odmítlo přístup. Zkontroluj tarif a API token."
        )

    response.raise_for_status()

    return response.json().get("matches", [])


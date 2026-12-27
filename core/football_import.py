
from sqlalchemy import select

from core.db import SessionLocal
from core.models import League, Season, Team
from core.football_data import LEAGUES, API_URL
from core.config import setting
import requests


def preview_team_mapping(season_name="2026/2027"):
    token = setting("FOOTBALL_DATA_TOKEN").strip()

    if not token:
        raise RuntimeError("Chybí FOOTBALL_DATA_TOKEN.")

    results = []

    with SessionLocal() as db:
        for code, league_name in LEAGUES.items():

            league = db.scalar(
                select(League).where(
                    League.name == league_name
                )
            )

            if league is None:
                results.append({
                    "Liga": league_name,
                    "Stav": "Liga nenalezena",
                    "API týmů": 0,
                    "Týmů v databázi": 0,
                    "Shoda": 0,
                })
                continue

            season = db.scalar(
                select(Season).where(
                    Season.league_id == league.id,
                    Season.name == season_name
                )
            )

            if season is None:
                results.append({
                    "Liga": league_name,
                    "Stav": "Sezóna nenalezena",
                    "API týmů": 0,
                    "Týmů v databázi": 0,
                    "Shoda": 0,
                })
                continue

            response = requests.get(
                f"{API_URL}/competitions/{code}/teams",
                headers={"X-Auth-Token": token},
                params={"season": 2026},
                timeout=30,
            )
            response.raise_for_status()

            api_teams = response.json().get("teams", [])

            db_teams = db.scalars(
                select(Team).where(
                    Team.season_id == season.id
                )
            ).all()

            db_names = {
                team.name.strip().casefold()
                for team in db_teams
            }

            matched = sum(
                1 for team in api_teams
                if team.get("name", "").strip().casefold() in db_names
            )

            results.append({
                "Liga": league_name,
                "Stav": "Kontrola dokončena",
                "API týmů": len(api_teams),
                "Týmů v databázi": len(db_teams),
                "Shoda": matched,
            })

    return results

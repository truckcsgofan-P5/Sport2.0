
import requests

from datetime import date

from sqlalchemy import select

from core.db import SessionLocal
from core.models import League, Season, Team, Match
from core.football_data import (
    API_URL,
    LEAGUES,
    fetch_competition_matches,
)


SEASON_NAME = "2026/2027"


def fetch_season_matches(date_from=None, date_to=None):
    """
    Stáhne dostupné zápasy všech pěti podporovaných lig.
    Zatím pouze čte data z API.
    """

    api_data = {}

    for code, league_name in LEAGUES.items():
        matches = fetch_competition_matches(
            competition_code=code,
            date_from=date_from,
            date_to=date_to,
        )

        api_data[code] = matches

    return api_data


def preview_match_import(season_name=SEASON_NAME):
    """
    Bezpečný náhled zápasů z API.
    Nic nezapisuje ani nemění v databázi.
    """

    api_data = fetch_season_matches()

    results = []
    errors = []

    with SessionLocal() as db:
        for code, league_name in LEAGUES.items():

            league = db.scalar(
                select(League).where(
                    League.name == league_name
                )
            )

            if league is None:
                errors.append(
                    f"{league_name}: liga nebyla nalezena."
                )
                continue

            season = db.scalar(
                select(Season).where(
                    Season.league_id == league.id,
                    Season.name == season_name,
                )
            )

            if season is None:
                errors.append(
                    f"{league_name}: sezóna nebyla nalezena."
                )
                continue

            teams = db.scalars(
                select(Team).where(
                    Team.season_id == season.id
                )
            ).all()

            teams_by_external_id = {
                team.external_id: team
                for team in teams
                if team.external_id is not None
            }

            api_matches = api_data.get(code, [])

            matched = 0
            unmatched = 0

            for api_match in api_matches:
                home_id = (
                    api_match.get("homeTeam") or {}
                ).get("id")

                away_id = (
                    api_match.get("awayTeam") or {}
                ).get("id")

                if (
                    home_id in teams_by_external_id
                    and away_id in teams_by_external_id
                ):
                    matched += 1
                else:
                    unmatched += 1

            results.append({
                "Liga": league_name,
                "Zápasů z API": len(api_matches),
                "Spárované zápasy": matched,
                "Nespárované zápasy": unmatched,
                "Týmů s externím ID": len(
                    teams_by_external_id
                ),
            })

    return {
        "status": "error" if errors else "ready",
        "season": season_name,
        "leagues": results,
        "errors": errors,
    }
    

def classify_match_import(season_name=SEASON_NAME):
    """
    Rozdělí zápasy z API na nové, existující a chybně spárované.
    Nic nezapisuje do databáze.
    """

    api_data = fetch_season_matches()

    results = []
    errors = []

    with SessionLocal() as db:
        for code, league_name in LEAGUES.items():

            league = db.scalar(
                select(League).where(
                    League.name == league_name
                )
            )

            if league is None:
                errors.append(
                    f"{league_name}: liga nebyla nalezena."
                )
                continue

            season = db.scalar(
                select(Season).where(
                    Season.league_id == league.id,
                    Season.name == season_name,
                )
            )

            if season is None:
                errors.append(
                    f"{league_name}: sezóna nebyla nalezena."
                )
                continue

            teams = db.scalars(
                select(Team).where(
                    Team.season_id == season.id
                )
            ).all()

            teams_by_external_id = {
                team.external_id: team
                for team in teams
                if team.external_id is not None
            }

            existing_matches = db.scalars(
                select(Match).where(
                    Match.season_id == season.id
                )
            ).all()

            existing_by_external_id = {
                match.external_id: match
                for match in existing_matches
                if match.external_id is not None
            }

            new_count = 0
            existing_count = 0
            unmatched_count = 0

            for api_match in api_data.get(code, []):

                api_id = api_match.get("id")

                home_id = (
                    api_match.get("homeTeam") or {}
                ).get("id")

                away_id = (
                    api_match.get("awayTeam") or {}
                ).get("id")

                if not isinstance(api_id, int):
                    unmatched_count += 1
                    continue

                if (
                    home_id not in teams_by_external_id
                    or away_id not in teams_by_external_id
                ):
                    unmatched_count += 1
                    continue

                if api_id in existing_by_external_id:
                    existing_count += 1
                else:
                    new_count += 1

            results.append({
                "Liga": league_name,
                "Nové zápasy": new_count,
                "Již uložené": existing_count,
                "Nespárované": unmatched_count,
            })

    return {
        "status": "error" if errors else "ready",
        "season": season_name,
        "leagues": results,
        "errors": errors,
    }



from sqlalchemy import select

from core.db import SessionLocal
from core.models import League, Season, Team, Match
from core.football_data import LEAGUES, fetch_competition_matches


SEASON_NAME = "2026/2027"


def fetch_season_matches(date_from=None, date_to=None):
    """Načte zápasy všech podporovaných lig z API."""

    api_data = {}

    for code, league_name in LEAGUES.items():
        api_data[code] = fetch_competition_matches(
            competition_code=code,
            date_from=date_from,
            date_to=date_to,
        )

    return api_data


def classify_match_import(season_name=SEASON_NAME):
    """
    Bezpečná kontrola zápasů z API.

    Nic nezapisuje ani nemění v databázi.
    Kontroluje také globální duplicity external_id.
    """

    api_data = fetch_season_matches()

    results = []
    errors = []

    with SessionLocal() as db:

        # Globální kontrola ID zápasů v celé databázi.
        all_matches = db.scalars(select(Match)).all()

        global_matches_by_external_id = {
            match.external_id: match
            for match in all_matches
            if match.external_id is not None
        }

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

            new_count = 0
            existing_count = 0
            unmatched_count = 0
            conflict_count = 0
            duplicate_api_count = 0

            seen_api_ids = set()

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

                if api_id in seen_api_ids:
                    duplicate_api_count += 1
                    continue

                seen_api_ids.add(api_id)

                home_team = teams_by_external_id.get(home_id)
                away_team = teams_by_external_id.get(away_id)

                if home_team is None or away_team is None:
                    unmatched_count += 1
                    continue

                if home_team.id == away_team.id:
                    conflict_count += 1
                    continue

                existing = global_matches_by_external_id.get(api_id)

                if existing is None:
                    new_count += 1
                    continue

                if (
                    existing.season_id != season.id
                    or existing.home_team_id != home_team.id
                    or existing.away_team_id != away_team.id
                ):
                    conflict_count += 1
                    continue

                existing_count += 1

            results.append({
                "Liga": league_name,
                "Nové zápasy": new_count,
                "Již uložené": existing_count,
                "Nespárované": unmatched_count,
                "Konflikty": conflict_count,
                "Duplicitní ID v API": duplicate_api_count,
                "Týmů s externím ID": len(teams_by_external_id),
            })

    return {
        "status": "error" if errors else "ready",
        "season": season_name,
        "leagues": results,
        "errors": errors,
    }

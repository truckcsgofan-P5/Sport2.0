
import requests

from sqlalchemy import select

from core.db import SessionLocal
from core.models import League, Season, Team
from core.football_data import LEAGUES, API_URL
from core.config import setting


def normalize_name(name):
    return " ".join((name or "").strip().casefold().split())


TEAM_NAME_ALIASES = {
    "arsenal fc": "arsenal",
    "aston villa fc": "aston villa",
    "chelsea fc": "chelsea",
    "everton fc": "everton",
    "fulham fc": "fulham",
    "liverpool fc": "liverpool",
    "manchester city fc": "manchester city",
    "manchester united fc": "manchester united",
    "newcastle united fc": "newcastle",
    "sunderland afc": "sunderland",
    "tottenham hotspur fc": "tottenham",
    "hull city afc": "hull",
    "leeds united fc": "leeds",
    "ipswich town fc": "ipswich",
    "nottingham forest fc": "nottingham",
    "crystal palace fc": "crystal palace",
    "brighton & hove albion fc": "brighton",
    "brentford fc": "brentford",
    "afc bournemouth": "bournemouth",
    "coventry city fc": "coventry",
    
        # La Liga
    "athletic club": "ath. bilbao",
    "club atlético de madrid": "atletico madrid",
    "ca osasuna": "osasuna",
    "rcd espanyol de barcelona": "espanyol",
    "fc barcelona": "barcelona",
    "getafe cf": "getafe",
    "málaga cf": "málaga",
    "real madrid cf": "real madrid",
    "rayo vallecano de madrid": "vallecano",
    "levante ud": "levante",
    "real betis balompié": "betis",
    "real sociedad de fútbol": "real sociedad",
    "villarreal cf": "villarreal",
    "valencia cf": "valencia",
    "deportivo alavés": "alavés",
    "elche cf": "elche",
    "rc celta de vigo": "celta vigo",
    "sevilla fc": "sevilla",
    "rc deportivo la coruña": "a coruňa",
    "real racing club de santander": "racing santander",
}


def preview_team_mapping(season_name="2026/2027"):
    token = setting("FOOTBALL_DATA_TOKEN").strip()

    if not token:
        raise RuntimeError("Chybí FOOTBALL_DATA_TOKEN.")

    results = []

    with SessionLocal() as db:
        for code, league_name in LEAGUES.items():

            league = db.scalar(
                select(League).where(League.name == league_name)
            )

            if league is None:
                results.append({
                    "Liga": league_name,
                    "Stav": "Liga nenalezena",
                })
                continue

            season = db.scalar(
                select(Season).where(
                    Season.league_id == league.id,
                    Season.name == season_name,
                )
            )

            if season is None:
                results.append({
                    "Liga": league_name,
                    "Stav": "Sezóna nenalezena",
                })
                continue

            try:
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
                    normalize_name(team.name): team
                    for team in db_teams
                }

                db_external_ids = {
                    team.external_id: team
                    for team in db_teams
                    if team.external_id is not None
                }

                matched = []
                unmatched_api = []

                matched_db_ids = set()

                for api_team in api_teams:
                    api_id = api_team.get("id")
                    api_name = api_team.get("name", "")

                    
                    db_team = db_external_ids.get(api_id)

                    if db_team is None:
                        api_key = normalize_name(api_name)
                        local_key = TEAM_NAME_ALIASES.get(api_key, api_key)
                        db_team = db_names.get(local_key)

                    if db_team is not None:
                        matched.append(api_name)
                        matched_db_ids.add(db_team.id)
                    else:
                        unmatched_api.append(api_name)

                unmatched_db = [
                    team.name
                    for team in db_teams
                    if team.id not in matched_db_ids
                ]

                results.append({
                    "Liga": league_name,
                    "Stav": "Kontrola dokončena",
                    "API týmů": len(api_teams),
                    "Týmů v databázi": len(db_teams),
                    "Shoda": len(matched),
                    "Nespárované API týmy": ", ".join(unmatched_api),
                    "Nespárované DB týmy": ", ".join(unmatched_db),
                })

            except requests.RequestException as exc:
                results.append({
                    "Liga": league_name,
                    "Stav": f"Chyba API: {str(exc)}",
                })

    return results

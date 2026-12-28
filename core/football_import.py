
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
    
        # Serie A
    "ac milan": "ac milán",
    "acf fiorentina": "fiorentina",
    "as roma": "as řím",
    "atalanta bc": "atalanta",
    "bologna fc 1909": "bologna",
    "cagliari calcio": "cagliari",
    "genoa cfc": "fc janov",
    "fc internazionale milano": "inter",
    "juventus fc": "juventus",
    "ss lazio": "lazio",
    "parma calcio 1913": "parma",
    "ssc napoli": "neapol",
    "udinese calcio": "udinese",
    "venezia fc": "venezia",
    "frosinone calcio": "frosinone",
    "us sassuolo calcio": "sassuolo",
    "torino fc": "turín fc",
    "us lecce": "lecce",
    "ac monza": "monza",
    "como 1907": "como",
    
    #Německá
    "1. fc köln": "kolín n. r.",
    "tsg 1899 hoffenheim": "hoffenheim",
    "bayer 04 leverkusen": "leverkusen",
    "borussia dortmund": "dortmund",
    "fc bayern münchen": "bayern",
    "fc schalke 04": "schalke",
    "hamburger sv": "hamburg",
    "vfb stuttgart": "stuttgart",
    "sv werder bremen": "brémy",
    "1. fsv mainz 05": "mohuč",
    "fc augsburg": "augsburg",
    "sc freiburg": "freiburg",
    "borussia mönchengladbach": "mönchengladbach",
    "eintracht frankfurt": "frankfurt",
    "1. fc union berlin": "union berlín",
    "sc paderborn 07": "paderborn",
    "sv 07 elversberg": "elversberg",
    "rb leipzig": "rb lipsko",
    
    # FRANCE

    "ogc nice": "nice",
    "stade rennais fc 1901": "rennes",
    "rc strasbourg alsace": "štrasburg",

    "racing club de lens": "lens",

    "aj auxerre": "auxerre",

    "es troyes ac": "troyes",

    "olympique de marseille": "marseille",

    "as monaco fc": "monako",

    "lille osc": "lille",

    "olympique lyonnais": "lyon",

    "paris saint-germain fc": "psg",

    "stade brestois 29": "brest",

    "fc lorient": "lorient",

    "angers sco": "angers",

    "le mans fc": "le mans",

    "toulouse fc": "toulouse",

    "le havre ac": "le havre",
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
    

def save_team_external_ids(season_name="2026/2027"):
    """
    Bezpečně doplní external_id týmům ve všech pěti ligách.

    Nemění Team.id, názvy týmů, zápasy ani statistiky.
    Pokud není všech pět lig kompletně a jednoznačně spárováno,
    neuloží vůbec nic.
    """

    token = setting("FOOTBALL_DATA_TOKEN").strip()

    if not token:
        raise RuntimeError("Chybí FOOTBALL_DATA_TOKEN.")

    # 1. Načtení týmů z API ještě před zahájením databázové transakce.
    api_data = {}

    for code, league_name in LEAGUES.items():
        response = requests.get(
            f"{API_URL}/competitions/{code}/teams",
            headers={"X-Auth-Token": token},
            params={"season": 2026},
            timeout=30,
        )

        if response.status_code == 429:
            raise RuntimeError("Překročen limit football-data.org API.")

        if response.status_code == 403:
            raise RuntimeError("API odmítlo přístup. Zkontroluj token a tarif.")

        response.raise_for_status()

        teams = response.json().get("teams", [])

        if not teams:
            raise RuntimeError(
                f"API nevrátilo žádné týmy pro ligu {league_name}."
            )

        api_data[code] = teams

    results = []

    # 2. Kontrola všech lig v jedné transakci.
    with SessionLocal.begin() as db:

        plans = []
        errors = []

        for code, league_name in LEAGUES.items():

            league = db.scalar(
                select(League).where(League.name == league_name)
            )

            if league is None:
                errors.append(f"{league_name}: liga nenalezena.")
                continue

            season = db.scalar(
                select(Season).where(
                    Season.league_id == league.id,
                    Season.name == season_name,
                )
            )

            if season is None:
                errors.append(f"{league_name}: sezóna nenalezena.")
                continue

            db_name_keys = [normalize_name(team.name) for team in db_teams]

            if len(db_name_keys) != len(set(db_name_keys)):
                errors.append(
                    f"{league_name}: databáze obsahuje duplicitní názvy týmů."
                )
                continue

            db_names = {
                normalize_name(team.name): team
                for team in db_teams
            }

            db_external_ids = {
                team.external_id: team
                for team in db_teams
                if team.external_id is not None
            }

            api_teams = api_data[code]

            matched_db_ids = set()
            matched_external_ids = set()
            league_plan = []

            for api_team in api_teams:

                api_id = api_team.get("id")
                api_name = api_team.get("name", "")

                if not isinstance(api_id, int):
                    errors.append(
                        f"{league_name}: neplatné ID týmu {api_name}."
                    )
                    continue

                if api_id in matched_external_ids:
                    errors.append(
                        f"{league_name}: duplicitní API ID {api_id}."
                    )
                    continue

                matched_external_ids.add(api_id)

                api_key = normalize_name(api_name)
                local_key = TEAM_NAME_ALIASES.get(api_key, api_key)

                expected_team = db_names.get(local_key)

                if expected_team is None:
                    errors.append(
                        f"{league_name}: tým '{api_name}' nemá shodu v databázi."
                    )
                    continue

                existing_team = db_external_ids.get(api_id)

                if existing_team is not None and existing_team.id != expected_team.id:
                    errors.append(
                        f"{league_name}: ID {api_id} už patří jinému týmu "
                        f"'{existing_team.name}'."
                    )
                    continue

                if (
                    expected_team.external_id is not None
                    and expected_team.external_id != api_id
                ):
                    errors.append(
                        f"{league_name}: tým '{expected_team.name}' už má "
                        f"jiné external_id ({expected_team.external_id})."
                    )
                    continue

                if expected_team.id in matched_db_ids:
                    errors.append(
                        f"{league_name}: více API týmů odpovídá týmu "
                        f"'{expected_team.name}'."
                    )
                    continue

                matched_db_ids.add(expected_team.id)

                league_plan.append((expected_team, api_id))

            unmatched_db = [
                team.name
                for team in db_teams
                if team.id not in matched_db_ids
            ]

            if unmatched_db:
                errors.append(
                    f"{league_name}: nespárované DB týmy: "
                    + ", ".join(unmatched_db)
                )

            if len(api_teams) != len(db_teams):
                errors.append(
                    f"{league_name}: počet týmů v API ({len(api_teams)}) "
                    f"nesouhlasí s databází ({len(db_teams)})."
                )

            plans.extend(league_plan)

            results.append({
                "Liga": league_name,
                "API týmů": len(api_teams),
                "DB týmů": len(db_teams),
                "Shoda": len(league_plan),
            })

        # 3. Při jakémkoliv problému se neprovede žádný zápis.
        if errors:
            raise RuntimeError(
                "Externí ID nebyla uložena. Kontrola nebyla úspěšná:\n"
                + "\n".join(errors)
            )

        # 4. Teprve po úspěšné kontrole všech pěti lig uložíme ID.
        for team, api_id in plans:
            team.external_id = api_id

    return {
        "status": "success",
        "season": season_name,
        "updated": len(plans),
        "leagues": results,
    }


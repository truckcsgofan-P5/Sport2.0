from datetime import date, datetime, timedelta

from sqlalchemy import select

from core.db import SessionLocal
from core.models import League, Season, Team, Match
from core.football_data import LEAGUES, fetch_competition_matches
from datetime import datetime
from zoneinfo import ZoneInfo

SEASON_NAME = "2026/2027"


def fetch_season_matches(date_from=None, date_to=None):
    """Načte zápasy všech podporovaných lig z API."""

    api_data = {}

    for code in LEAGUES:
        api_data[code] = fetch_competition_matches(
            competition_code=code,
            date_from=date_from,
            date_to=date_to,
        )

    return api_data


def get_api_date(api_match):

    value = api_match.get("utcDate")

    if not value:

        return None

    try:

        dt = datetime.fromisoformat(

            value.replace("Z", "+00:00")

        )

        return dt.astimezone(

            ZoneInfo("Europe/Prague")

        ).date()

    except (ValueError, TypeError):

        return None


def classify_match_import(season_name=SEASON_NAME):
    """
    Pouze čtecí kontrola importu.

    Rozpozná:
    - zápasy s externím ID,
    - ručně uložené zápasy se stejnými týmy a datem,
    - možné shody s rozdílem data jeden den,
    - skutečně chybějící zápasy.

    Nic nezapisuje ani nemění.
    """

    api_data = fetch_season_matches()

    results = []
    errors = []
    
    api_samples = {

        "odehrany": None,

        "neodehrany": None,

    }

    with SessionLocal() as db:

        all_matches = db.scalars(
            select(Match)
        ).all()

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

            # Ruční zápasy bez externího ID.
            manual_matches = [
                match
                for match in all_matches
                if match.season_id == season.id
                and match.external_id is None
            ]

            manual_by_fixture = {}

            for match in manual_matches:
                key = (
                    match.home_team_id,
                    match.away_team_id,
                    match.match_date,
                )

                manual_by_fixture.setdefault(
                    key, []
                ).append(match)

            new_count = 0
            existing_count = 0
            manual_exact_count = 0
            date_review_count = 0
            ambiguous_count = 0
            unmatched_count = 0
            conflict_count = 0
            duplicate_api_count = 0

            seen_api_ids = set()
            used_manual_ids = set()

            for api_match in api_data.get(code, []):

                status = api_match.get("status")

                if (
                    status == "FINISHED"
                    and api_samples["odehrany"] is None
                ):
                    api_samples["odehrany"] = {
                        "status": status,
                        "score": api_match.get("score"),
                    }

                elif (
                    status != "FINISHED"
                    and api_samples["neodehrany"] is None
                ):
                    api_samples["neodehrany"] = {
                        "status": status,
                        "score": api_match.get("score"),
                    }

                api_id = api_match.get("id")
                
                

                if not isinstance(api_id, int):
                    unmatched_count += 1
                    continue

                if api_id in seen_api_ids:
                    duplicate_api_count += 1
                    continue

                seen_api_ids.add(api_id)

                home_id = (
                    api_match.get("homeTeam") or {}
                ).get("id")

                away_id = (
                    api_match.get("awayTeam") or {}
                ).get("id")

                home_team = teams_by_external_id.get(home_id)
                away_team = teams_by_external_id.get(away_id)

                if home_team is None or away_team is None:
                    unmatched_count += 1
                    continue

                if home_team.id == away_team.id:
                    conflict_count += 1
                    continue

                existing = global_matches_by_external_id.get(
                    api_id
                )

                if existing is not None:

                    if (
                        existing.season_id != season.id
                        or existing.home_team_id != home_team.id
                        or existing.away_team_id != away_team.id
                    ):
                        conflict_count += 1
                    else:
                        existing_count += 1

                    continue

                api_date = get_api_date(api_match)

                if api_date is None:
                    unmatched_count += 1
                    continue

                fixture_key = (
                    home_team.id,
                    away_team.id,
                    api_date,
                )

                exact_candidates = [
                    match
                    for match in manual_by_fixture.get(
                        fixture_key, []
                    )
                    if match.id not in used_manual_ids
                ]

                if len(exact_candidates) == 1:
                    manual_exact_count += 1
                    used_manual_ids.add(
                        exact_candidates[0].id
                    )
                    continue

                if len(exact_candidates) > 1:
                    ambiguous_count += 1
                    continue

                nearby_candidates = []

                for offset in (-1, 1):
                    nearby_date = api_date + timedelta(
                        days=offset
                    )

                    nearby_key = (
                        home_team.id,
                        away_team.id,
                        nearby_date,
                    )

                    nearby_candidates.extend([
                        match
                        for match in manual_by_fixture.get(
                            nearby_key, []
                        )
                        if match.id not in used_manual_ids
                    ])

                if len(nearby_candidates) == 1:
                    date_review_count += 1
                    used_manual_ids.add(
                        nearby_candidates[0].id
                    )
                    continue

                if len(nearby_candidates) > 1:
                    ambiguous_count += 1
                    continue

                new_count += 1

            results.append({
                "Liga": league_name,
                "Nové zápasy": new_count,
                "Již uložené s ID": existing_count,
                "Ruční přesná shoda": manual_exact_count,
                "Možná shoda ±1 den": date_review_count,
                "Nejednoznačné shody": ambiguous_count,
                "Nespárované": unmatched_count,
                "Konflikty": conflict_count,
                "Duplicitní ID v API": duplicate_api_count,
                "Ruční zápasy v databázi": len(manual_matches),
                "Týmů s externím ID": len(teams_by_external_id),
            })

    return {
        "status": "error" if errors else "ready",
        "season": season_name,
        "leagues": results,
        "errors": errors,
        "api_samples": api_samples,
    }


def diagnose_manual_matches(season_name=SEASON_NAME):
    """
    Kontroluje ruční zápasy před 28. 11. 2026.
    Porovnává týmy a hledá odpovídající zápasy v API.
    Pouze čte databázi. Nic nemění.
    """

    cutoff_date = "2026-11-28"
    api_data = fetch_season_matches()

    report = []
    errors = []
    used_api_ids = set()

    with SessionLocal() as db:

        # API zápasy, které už jsou propojené s databází
        linked_ids = {
            value
            for value in db.scalars(
                select(Match.external_id).where(
                    Match.external_id.is_not(None)
                )
            ).all()
        }

        used_api_ids.update(linked_ids)

        for code, league_name in LEAGUES.items():

            league = db.scalar(
                select(League).where(League.name == league_name)
            )

            if league is None:
                errors.append(
                    f"{league_name}: liga nebyla nalezena."
                )
                continue

            season = db.scalar(
                select(Season).where(
                    Season.league_id == league.id,
                    Season.name == season_name
                )
            )

            if season is None:
                errors.append(
                    f"{league_name}: sezóna nebyla nalezena."
                )
                continue

            teams = db.scalars(
                select(Team).where(Team.season_id == season.id)
            ).all()

            teams_by_external_id = {
                team.external_id: team
                for team in teams
                if team.external_id is not None
            }

            teams_by_id = {team.id: team for team in teams}

            api_fixtures = []

            for api_match in api_data.get(code, []):

                api_id = api_match.get("id")

                if api_id is None or api_id in used_api_ids:
                    continue

                home_id = (
                    api_match.get("homeTeam") or {}
                ).get("id")

                away_id = (
                    api_match.get("awayTeam") or {}
                ).get("id")

                home = teams_by_external_id.get(home_id)
                away = teams_by_external_id.get(away_id)
                api_date = get_api_date(api_match)

                if not home or not away or not api_date:
                    continue

                api_fixtures.append({
                    "api_id": api_id,
                    "home_id": home.id,
                    "away_id": away.id,
                    "home_name": home.name,
                    "away_name": away.name,
                    "date": api_date,
                })

            manual_matches = db.scalars(
                select(Match).where(
                    Match.season_id == season.id,
                    Match.external_id.is_(None)
                )
            ).all()

            for match in manual_matches:

                # Od 28. 11. 2026 včetně již nekontrolujeme
                if str(match.match_date) >= cutoff_date:
                    continue

                home = teams_by_id.get(match.home_team_id)
                away = teams_by_id.get(match.away_team_id)

                if not home or not away:
                    continue

                same_teams = []
                reversed_teams = []

                for fixture in api_fixtures:

                    if fixture["api_id"] in used_api_ids:
                        continue

                    if (
                        fixture["home_id"] == match.home_team_id
                        and fixture["away_id"] == match.away_team_id
                    ):
                        same_teams.append(fixture)

                    elif (
                        fixture["home_id"] == match.away_team_id
                        and fixture["away_id"] == match.home_team_id
                    ):
                        reversed_teams.append(fixture)

                candidates = same_teams or reversed_teams

                if not candidates:
                    report.append({
                        "Liga": league_name,
                        "ID zápasu": match.id,
                        "Domácí": home.name,
                        "Hosté": away.name,
                        "Uložené datum": str(match.match_date),
                        "API datum": None,
                        "Rozdíl dní": None,
                        "API ID": None,
                        "Typ shody": "Nenalezeno",
                    })
                    continue

                candidates.sort(
                    key=lambda item: abs(
                        (item["date"] - match.match_date).days
                    )
                )

                best = candidates[0]
                used_api_ids.add(best["api_id"])

                report.append({
                    "Liga": league_name,
                    "ID zápasu": match.id,
                    "Domácí": home.name,
                    "Hosté": away.name,
                    "Uložené datum": str(match.match_date),
                    "API datum": str(best["date"]),
                    "Rozdíl dní": (
                        best["date"] - match.match_date
                    ).days,
                    "API ID": best["api_id"],
                    "Typ shody": (
                        "Prohozené týmy"
                        if reversed_teams and not same_teams
                        else "Stejné týmy"
                    ),
                })

    report.sort(
        key=lambda item: (
            item["Liga"],
            item["Uložené datum"],
            item["ID zápasu"]
        )
    )

    return {
        "status": "error" if errors else "ready",
        "season": season_name,
        "matches": report,
        "errors": errors,
    }


def preview_match_date_corrections(season_name=SEASON_NAME):
    """
    Pouze náhled opravy dat ručních zápasů.
    Mění pouze výstupní přehled, databázi nezapisuje.
    """

    cutoff_date = date(2026, 11, 28)
    api_data = fetch_season_matches()

    report = []
    errors = []

    with SessionLocal() as db:

        linked_ids = {
            value
            for value in db.scalars(
                select(Match.external_id).where(
                    Match.external_id.is_not(None)
                )
            ).all()
        }

        for code, league_name in LEAGUES.items():

            league = db.scalar(
                select(League).where(
                    League.name == league_name
                )
            )

            if league is None:
                errors.append(f"{league_name}: liga nebyla nalezena.")
                continue

            season = db.scalar(
                select(Season).where(
                    Season.league_id == league.id,
                    Season.name == season_name
                )
            )

            if season is None:
                errors.append(f"{league_name}: sezóna nebyla nalezena.")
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

            teams_by_id = {team.id: team for team in teams}

            manual_matches = db.scalars(
                select(Match).where(
                    Match.season_id == season.id,
                    Match.external_id.is_(None),
                    Match.match_date < cutoff_date,
                )
            ).all()

            api_by_pair = {}

            for api_match in api_data.get(code, []):

                api_id = api_match.get("id")

                if api_id is None or api_id in linked_ids:
                    continue

                home_external_id = (
                    api_match.get("homeTeam") or {}
                ).get("id")

                away_external_id = (
                    api_match.get("awayTeam") or {}
                ).get("id")

                home = teams_by_external_id.get(home_external_id)
                away = teams_by_external_id.get(away_external_id)
                api_date = get_api_date(api_match)

                if not home or not away or not api_date:
                    continue

                pair = (home.id, away.id)

                api_by_pair.setdefault(pair, []).append({
                    "api_id": api_id,
                    "date": api_date,
                    "home_team_id": home.id,
                    "away_team_id": away.id,
                    "season_id": season.id,
                    "league_id": league.id,
                })

            manual_by_pair = {}

            for match in manual_matches:
                pair = (match.home_team_id, match.away_team_id)
                manual_by_pair.setdefault(pair, []).append(match)

            for pair, matches in manual_by_pair.items():

                fixtures = api_by_pair.get(pair, [])

                # Více ručních nebo API zápasů se stejnou dvojicí
                # znamená nejednoznačnou shodu.
                if len(matches) != 1 or len(fixtures) != 1:

                    for match in matches:
                        home = teams_by_id.get(match.home_team_id)
                        away = teams_by_id.get(match.away_team_id)

                        report.append({
                            "Liga": league_name,
                            "ID zápasu": match.id,
                            "Domácí": home.name if home else "?",
                            "Hosté": away.name if away else "?",
                            "Původní datum": str(match.match_date),
                            "Nové datum": None,
                            "Rozdíl dní": None,
                            "API ID": None,
                            "Stav": "Nejednoznačné – ruční kontrola",
                        })

                    continue

                match = matches[0]
                fixture = fixtures[0]

                home = teams_by_id.get(match.home_team_id)
                away = teams_by_id.get(match.away_team_id)

                difference = (
                    fixture["date"] - match.match_date
                ).days

                report.append({
                    "Liga": league_name,
                    "ID zápasu": match.id,
                    "Domácí": home.name if home else "?",
                    "Hosté": away.name if away else "?",
                    "Původní datum": str(match.match_date),
                    "Nové datum": str(fixture["date"]),
                    "Rozdíl dní": difference,
                    "API ID": fixture["api_id"],
                    "API domácí tým ID": fixture["home_team_id"],
                    "API hostující tým ID": fixture["away_team_id"],
                    "API season ID": fixture["season_id"],
                    "API liga ID": fixture["league_id"],
                    "Stav": (
                        "Datum k opravě"
                        if difference != 0
                        else "Datum již souhlasí"
                    ),
                })

    report.sort(
        key=lambda item: (
            item["Liga"],
            item["Původní datum"],
            item["ID zápasu"]
        )
    )

    return {
        "status": "error" if errors else "ready",
        "season": season_name,
        "matches": report,
        "errors": errors,
    }
    

def apply_match_date_corrections(season_name=SEASON_NAME):
    """
    Opraví pouze datum 527 jednoznačně spárovaných ručních zápasů.
    Před zápisem znovu ověří původní data a jedinečnost API ID.
    Ostatní údaje zápasů nemění.
    """

    from datetime import date

    cutoff_date = date(2026, 11, 28)

    preview = preview_match_date_corrections(season_name)

    if preview["status"] != "ready" or preview["errors"]:
        raise RuntimeError(
            "Náhled obsahuje chyby. Oprava nebyla provedena."
        )

    rows_to_update = [
        row for row in preview["matches"]
        if row["Stav"] == "Datum k opravě"
    ]
    
    if len(rows_to_update) != 527:
        raise RuntimeError(
            f"Očekáváno 527 oprav, nalezeno {len(rows_to_update)}. "
            "Oprava byla zastavena."
        )

    api_ids = [row["API ID"] for row in rows_to_update]

    if any(api_id is None for api_id in api_ids):
        raise RuntimeError("Některý zápas nemá API ID.")

    if len(api_ids) != len(set(api_ids)):
        raise RuntimeError(
            "API ID se opakuje. Oprava byla zastavena."
        )

    updated = 0

    with SessionLocal() as db:
        # Nejdříve ověřit všechny zápasy. Teprve potom cokoli změnit.
        matches_to_update = []

        for row in rows_to_update:
            match = db.get(Match, row["ID zápasu"])

            if match is None:
                raise RuntimeError(
                    f"Zápas ID {row['ID zápasu']} nebyl nalezen."
                )
            
            season = db.get(Season, match.season_id)

            if (
                match.home_team_id != row["API domácí tým ID"]
                or match.away_team_id != row["API hostující tým ID"]
                or match.season_id != row["API season ID"]
                or season is None
                or season.league_id != row["API liga ID"]
            ):
                raise RuntimeError(
                    f"Zápas ID {match.id} neodpovídá identitě "
                    "zápasu z náhledu. Oprava byla zastavena."
                ) 

            original_date = date.fromisoformat(row["Původní datum"])
            new_date = date.fromisoformat(row["Nové datum"])

            if (
                match.external_id is not None
                or match.match_date != original_date
                or match.match_date >= cutoff_date
            ):
                raise RuntimeError(
                    f"Zápas ID {match.id} se od náhledu změnil. "
                    "Oprava byla zastavena."
                )

            matches_to_update.append((match, new_date))

        # Změní se pouze sloupec match_date.
        for match, new_date in matches_to_update:
            match.match_date = new_date
            updated += 1
        if updated != 527:
            db.rollback()
            raise RuntimeError(
                f"Očekáváno 527 změn, provedeno {updated}. "
                "Transakce byla vrácena."
            )

        db.commit()
        

    return {
        "status": "success",
        "updated": updated,
        "message": "Opravena byla pouze data zápasů.",
    }


def get_api_match_result(api_match):
    """
    Bezpečně zpracuje stav a výsledek zápasu.

    Podporuje:
    - FINISHED
    - TIMED, SCHEDULED
    - IN_PLAY, PAUSED, EXTRA_TIME, PENALTY_SHOOTOUT
    """

    status = api_match.get("status")
    score = api_match.get("score") or {}
    full_time = score.get("fullTime") or {}

    if status == "FINISHED":

        home_score = full_time.get("home")
        away_score = full_time.get("away")

        if (
            not isinstance(home_score, int)
            or not isinstance(away_score, int)
        ):
            return None

        return {
            "played": True,
            "home_score": home_score,
            "away_score": away_score,
        }

    if status in (
        "TIMED",
        "SCHEDULED",
        "IN_PLAY",
        "PAUSED",
        "EXTRA_TIME",
        "PENALTY_SHOOTOUT",
    ):

        return {
            "played": False,
            "home_score": None,
            "away_score": None,
        }

    return None

    
def preview_match_sync(season_name=SEASON_NAME):
    """
    Pouze náhled synchronizace zápasů z API.

    Rozpozná:
    - nové zápasy,
    - již propojené zápasy,
    - ruční zápasy se stejnými týmy a datem,
    - možné ruční shody s rozdílem data jeden den,
    - změny data a výsledku,
    - konflikty.

    Databázi nijak nemění.
    """

    api_data = fetch_season_matches()

    report = []
    errors = []

    with SessionLocal() as db:

        all_matches = db.scalars(
            select(Match)
        ).all()

        matches_by_external_id = {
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

            manual_matches = [
                match
                for match in all_matches
                if match.season_id == season.id
                and match.external_id is None
            ]

            manual_by_fixture = {}

            for match in manual_matches:

                key = (
                    match.home_team_id,
                    match.away_team_id,
                    match.match_date,
                )

                manual_by_fixture.setdefault(
                    key, []
                ).append(match)

            used_manual_ids = set()
            seen_api_ids = set()

            league_report = {
                "Liga": league_name,
                "Nové zápasy": 0,
                "Beze změny": 0,
                "Změna data": 0,
                "Změna výsledku": 0,
                "Změna data a výsledku": 0,
                "Ruční přesná shoda": 0,
                "Možná ruční shoda ±1 den": 0,
                "Nejednoznačné ruční shody": 0,
                "Nepodporovaný stav": 0,
                "Stavy API": {},
                "Nespárované": 0,
                "Konflikty": 0,
            }

            for api_match in api_data.get(code, []):

                api_id = api_match.get("id")

                if not isinstance(api_id, int):
                    league_report["Nespárované"] += 1
                    continue

                if api_id in seen_api_ids:
                    league_report["Konflikty"] += 1
                    continue

                seen_api_ids.add(api_id)

                home_external_id = (
                    api_match.get("homeTeam") or {}
                ).get("id")

                away_external_id = (
                    api_match.get("awayTeam") or {}
                ).get("id")

                home_team = teams_by_external_id.get(
                    home_external_id
                )

                away_team = teams_by_external_id.get(
                    away_external_id
                )

                if home_team is None or away_team is None:
                    league_report["Nespárované"] += 1
                    continue

                if home_team.id == away_team.id:
                    league_report["Konflikty"] += 1
                    continue

                api_date = get_api_date(api_match)

                if api_date is None:
                    league_report["Nespárované"] += 1
                    continue

                existing = matches_by_external_id.get(api_id)

                if existing is not None:

                    if (
                        existing.season_id != season.id
                        or existing.home_team_id != home_team.id
                        or existing.away_team_id != away_team.id
                    ):
                        league_report["Konflikty"] += 1
                        continue

                    result = get_api_match_result(api_match)

                    if result is None:
                        league_report["Nepodporovaný stav"] += 1

                        status = api_match.get("status") or "NEZNÁMÝ"

                        league_report["Stavy API"][status] = (
                            league_report["Stavy API"].get(status, 0) + 1
                        )
                        continue

                    date_changed = (
                        existing.match_date != api_date
                    )

                    result_changed = (
                        existing.played != result["played"]
                        or existing.home_score != result["home_score"]
                        or existing.away_score != result["away_score"]
                    )

                    if date_changed and result_changed:
                        league_report["Změna data a výsledku"] += 1

                    elif date_changed:
                        league_report["Změna data"] += 1

                    elif result_changed:
                        league_report["Změna výsledku"] += 1

                    else:
                        league_report["Beze změny"] += 1

                    continue

                fixture_key = (
                    home_team.id,
                    away_team.id,
                    api_date,
                )

                exact_candidates = [
                    match
                    for match in manual_by_fixture.get(
                        fixture_key, []
                    )
                    if match.id not in used_manual_ids
                ]

                if len(exact_candidates) == 1:

                    used_manual_ids.add(
                        exact_candidates[0].id
                    )

                    league_report["Ruční přesná shoda"] += 1
                    continue

                if len(exact_candidates) > 1:
                    league_report["Nejednoznačné ruční shody"] += 1
                    continue

                nearby_candidates = []

                for offset in (-1, 1):

                    nearby_date = (
                        api_date + timedelta(days=offset)
                    )

                    nearby_key = (
                        home_team.id,
                        away_team.id,
                        nearby_date,
                    )

                    nearby_candidates.extend([
                        match
                        for match in manual_by_fixture.get(
                            nearby_key, []
                        )
                        if match.id not in used_manual_ids
                    ])

                if len(nearby_candidates) == 1:

                    used_manual_ids.add(
                        nearby_candidates[0].id
                    )

                    league_report["Možná ruční shoda ±1 den"] += 1
                    continue

                if len(nearby_candidates) > 1:
                    league_report["Nejednoznačné ruční shody"] += 1
                    continue

                result = get_api_match_result(api_match)

                if result is None:
                    league_report["Nepodporovaný stav"] += 1

                    status = api_match.get("status") or "NEZNÁMÝ"

                    league_report["Stavy API"][status] = (
                        league_report["Stavy API"].get(status, 0) + 1
                    )

                    continue

                league_report["Nové zápasy"] += 1

            report.append(league_report)

    return {
        "status": "error" if errors else "ready",
        "season": season_name,
        "leagues": report,
        "errors": errors,
    }
    
    
    
def apply_match_sync(
    season_name=SEASON_NAME,
    expected_new_count=None,
):
    """
    Provede bezpečnou synchronizaci zápasů z API.

    - Vkládá nové zápasy.
    - Aktualizuje pouze zápasy propojené přes external_id.
    - Ruční zápasy nikdy nemění.
    - Při nesrovnalostech zápis zastaví.
    """

    api_data = fetch_season_matches()

    errors = []
    new_matches = []
    updates = []

    with SessionLocal() as db:

        all_matches = db.scalars(
            select(Match)
        ).all()

        matches_by_external_id = {
            match.external_id: match
            for match in all_matches
            if match.external_id is not None
        }

        seen_api_ids = set()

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

            manual_matches = [
                match
                for match in all_matches
                if match.season_id == season.id
                and match.external_id is None
            ]

            manual_by_fixture = {}

            for match in manual_matches:

                key = (
                    match.home_team_id,
                    match.away_team_id,
                    match.match_date,
                )

                manual_by_fixture.setdefault(
                    key, []
                ).append(match)

            used_manual_ids = set()

            for api_match in api_data.get(code, []):

                api_id = api_match.get("id")

                if not isinstance(api_id, int):
                    errors.append(
                        f"{league_name}: neplatné API ID."
                    )
                    continue

                if api_id in seen_api_ids:
                    errors.append(
                        f"Duplicitní API ID: {api_id}"
                    )
                    continue

                seen_api_ids.add(api_id)

                home_external_id = (
                    api_match.get("homeTeam") or {}
                ).get("id")

                away_external_id = (
                    api_match.get("awayTeam") or {}
                ).get("id")

                home_team = teams_by_external_id.get(
                    home_external_id
                )

                away_team = teams_by_external_id.get(
                    away_external_id
                )

                if home_team is None or away_team is None:
                    errors.append(
                        f"{league_name}: "
                        f"nepodařilo se spárovat týmy "
                        f"u zápasu API {api_id}."
                    )
                    continue

                if home_team.id == away_team.id:
                    errors.append(
                        f"{league_name}: oba týmy jsou stejné "
                        f"u API {api_id}."
                    )
                    continue

                api_date = get_api_date(api_match)

                if api_date is None:
                    errors.append(
                        f"{league_name}: neplatné datum "
                        f"u API {api_id}."
                    )
                    continue

                result = get_api_match_result(api_match)

                if result is None:
                    errors.append(
                        f"{league_name}: nepodporovaný stav "
                        f"u API {api_id}: "
                        f"{api_match.get('status')}."
                    )
                    continue

                existing = matches_by_external_id.get(api_id)

                if existing is not None:

                    if (
                        existing.season_id != season.id
                        or existing.home_team_id != home_team.id
                        or existing.away_team_id != away_team.id
                    ):
                        errors.append(
                            f"Konflikt propojeného zápasu "
                            f"API {api_id}."
                        )
                        continue

                    updates.append({
                        "match": existing,
                        "date": api_date,
                        "result": result,
                    })

                    continue

                fixture_key = (
                    home_team.id,
                    away_team.id,
                    api_date,
                )

                exact_candidates = [
                    match
                    for match in manual_by_fixture.get(
                        fixture_key, []
                    )
                    if match.id not in used_manual_ids
                ]

                if len(exact_candidates) > 1:
                    errors.append(
                        f"Více ručních shod pro API {api_id}."
                    )
                    continue

                if len(exact_candidates) == 1:
                    used_manual_ids.add(
                        exact_candidates[0].id
                    )
                    continue

                nearby_candidates = []

                for offset in (-1, 1):

                    nearby_date = (
                        api_date + timedelta(days=offset)
                    )

                    nearby_key = (
                        home_team.id,
                        away_team.id,
                        nearby_date,
                    )

                    nearby_candidates.extend([
                        match
                        for match in manual_by_fixture.get(
                            nearby_key, []
                        )
                        if match.id not in used_manual_ids
                    ])

                if len(nearby_candidates) > 1:
                    errors.append(
                        f"Nejednoznačná ruční shoda "
                        f"pro API {api_id}."
                    )
                    continue

                if len(nearby_candidates) == 1:
                    used_manual_ids.add(
                        nearby_candidates[0].id
                    )
                    continue

                new_matches.append(
                    Match(
                        season_id=season.id,
                        match_date=api_date,
                        home_team_id=home_team.id,
                        away_team_id=away_team.id,
                        played=result["played"],
                        home_score=result["home_score"],
                        away_score=result["away_score"],
                        external_id=api_id,
                    )
                )

        # Bezpečnostní kontroly před zápisem

        if errors:
            return {
                "status": "error",
                "errors": errors,
                "inserted": 0,
                "updated": 0,
            }

        if (
            expected_new_count is not None
            and len(new_matches) != expected_new_count
        ):
            return {
                "status": "error",
                "errors": [
                    f"Očekáváno nových zápasů: "
                    f"{expected_new_count}, "
                    f"nalezeno: {len(new_matches)}. "
                    f"Databáze nebyla změněna."
                ],
                "inserted": 0,
                "updated": 0,
            }

        try:

            for item in updates:

                match = item["match"]
                result = item["result"]

                match.match_date = item["date"]
                match.played = result["played"]
                match.home_score = result["home_score"]
                match.away_score = result["away_score"]

            db.add_all(new_matches)

            db.commit()

            return {
                "status": "success",
                "inserted": len(new_matches),
                "updated": len(updates),
                "errors": [],
            }

        except Exception as exc:

            db.rollback()

            return {
                "status": "error",
                "inserted": 0,
                "updated": 0,
                "errors": [
                    f"Synchronizace selhala: {exc}"
                ],
            }

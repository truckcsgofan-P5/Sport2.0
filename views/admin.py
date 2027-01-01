
import streamlit as st
from sqlalchemy import select, delete

from core.db import SessionLocal
from core.models import User, LoginSession, Season
from core.security import hash_password
from core.migration import import_legacy_json
from core.football_data import fetch_competition_matches, LEAGUES
from core.football_import import preview_team_mapping
from analytics.predictions import generate_season_predictions
from core.match_import import (
    classify_match_import,
    preview_match_sync,
    apply_match_sync,
)


def render():
    st.title("Administrace")

    from core.permissions import require_admin
    require_admin()

    st.subheader("Uživatelé")

    with st.form("create_user"):
        username = st.text_input("Nové uživatelské jméno")
        password = st.text_input("Dočasné heslo", type="password")
        role = st.selectbox("Role", ["editor", "viewer", "admin"])
        create = st.form_submit_button("Vytvořit uživatele")

    if create:
        with SessionLocal() as db:
            if not username.strip() or len(password) < 12:
                st.error(
                    "Uživatelské jméno je povinné a heslo musí mít alespoň 12 znaků."
                )
            elif db.scalar(
                select(User).where(User.username == username.strip())
            ):
                st.error("Uživatel už existuje.")
            else:
                db.add(User(
                    username=username.strip(),
                    password_hash=hash_password(password),
                    role=role
                ))
                db.commit()
                st.success("Uživatel vytvořen.")
                st.rerun()

    with SessionLocal() as db:
        users = db.scalars(
            select(User).order_by(User.username)
        ).all()

        user_rows = [
            {"Uživatel": u.username, "Role": u.role, "Aktivní": u.active}
            for u in users
        ]
        usernames = [u.username for u in users]

    st.dataframe(
        user_rows,
        use_container_width=True,
        hide_index=True
    )

    st.divider()
    st.subheader("Aktivace a deaktivace člena")

    if usernames:
        with st.form("toggle_user_status"):
            selected_status_user = st.selectbox(
                "Vyber člena",
                usernames,
                key="status_user"
            )
            new_status = st.radio(
                "Nový stav",
                ["Aktivní", "Deaktivovaný"],
                horizontal=True
            )
            change_status = st.form_submit_button("Uložit stav")

        if change_status:
            with SessionLocal() as db:
                user = db.scalar(
                    select(User).where(
                        User.username == selected_status_user
                    )
                )

                if user is None:
                    st.error("Uživatel nebyl nalezen.")
                else:
                    should_be_active = new_status == "Aktivní"

                    if user.username == st.session_state.get("username") and not should_be_active:
                        st.error("Nemůžeš deaktivovat vlastní účet.")
                    else:
                        user.active = should_be_active

                        if not should_be_active:
                            db.execute(
                                delete(LoginSession).where(
                                    LoginSession.user_id == user.id
                                )
                            )

                        db.commit()

                        if should_be_active:
                            st.success(
                                f"Uživatel {selected_status_user} byl aktivován."
                            )
                        else:
                            st.success(
                                f"Uživatel {selected_status_user} byl deaktivován "
                                "a jeho zapamatovaná přihlášení byla zrušena."
                            )

                        st.rerun()
    else:
        st.info("Zatím nejsou vytvořeni žádní uživatelé.")

    st.divider()
    st.subheader("Změna hesla člena")

    if usernames:
        with st.form("reset_user_password"):
            selected_user = st.selectbox(
                "Vyber člena",
                usernames,
                key="password_user"
            )
            new_password = st.text_input("Nové heslo", type="password")
            confirm_password = st.text_input(
                "Potvrzení nového hesla",
                type="password"
            )

            change_password = st.form_submit_button("Změnit heslo")

        if change_password:
            if len(new_password) < 12:
                st.error("Nové heslo musí mít alespoň 12 znaků.")
            elif new_password != confirm_password:
                st.error("Zadaná hesla se neshodují.")
            else:
                with SessionLocal() as db:
                    user = db.scalar(
                        select(User).where(User.username == selected_user)
                    )

                    if user is None:
                        st.error("Uživatel nebyl nalezen.")
                    else:
                        user.password_hash = hash_password(new_password)

                        db.execute(
                            delete(LoginSession).where(
                                LoginSession.user_id == user.id
                            )
                        )

                        db.commit()

                        st.success(
                            f"Heslo uživatele {selected_user} bylo změněno. "
                            "Všechna zapamatovaná přihlášení byla zrušena."
                        )
                        st.rerun()
    else:
        st.info("Zatím nejsou vytvořeni žádní uživatelé.")

    st.divider()
    st.subheader("Import původních dat")

    st.write(
        "Importuje `sports_data.json` z kořenové složky projektu. "
        "Existující záznamy nepřepisuje a duplicitní zápasy podle "
        "sezóny, data a domácího/hostujícího týmu přeskočí."
    )

    if st.button("Spustit import sports_data.json"):
        try:
            result = import_legacy_json()

            if result["status"] == "missing":
                st.warning("Soubor sports_data.json nebyl nalezen.")
            else:
                st.success("Import dokončen.")
                st.json(result)

        except Exception as exc:
            st.error(f"Import selhal: {exc}")
            
    
    st.divider()
    st.subheader("Test fotbalového API")

    st.write(
        "Ověří dostupnost pěti evropských lig "
        "na football-data.org. Test nic nezapisuje do databáze."
    )

    if st.button("Otestovat připojení k fotbalovému API"):
        results = []
        progress = st.progress(0)

        for index, (code, name) in enumerate(LEAGUES.items()):
            try:
                matches = fetch_competition_matches(code)

                results.append({
                    "Liga": name,
                    "Stav": "OK",
                    "Počet zápasů": len(matches),
                    "Chyba": ""
                })

            except Exception as exc:
                results.append({
                    "Liga": name,
                    "Stav": "CHYBA",
                    "Počet zápasů": 0,
                    "Chyba": str(exc)
                })

            progress.progress((index + 1) / len(LEAGUES))

        st.dataframe(
            results,
            use_container_width=True,
            hide_index=True
        )

        if all(item["Stav"] == "OK" for item in results):
            st.success("Připojení ke všem pěti ligám funguje.")
        else:
            st.warning("Některé ligy se nepodařilo načíst.")

    st.divider()
    st.warning("DIAGNOSTIKA: Kód kontroly týmů se načetl.")
    st.subheader("Kontrola týmů – sezóna 2026/2027")

    st.write(
        "Porovná názvy týmů z football-data.org "
        "s týmy uloženými v databázi. "
        "Tato kontrola nic nemění ani neukládá."
    )

    if st.button("Zkontrolovat shodu týmů"):
        try:
            with st.spinner("Kontroluji všech pět lig..."):
                results = preview_team_mapping()

            st.dataframe(
                results,
                use_container_width=True,
                hide_index=True
            )

            if all(
                item.get("Stav") == "Kontrola dokončena"
                and item.get("Shoda") == item.get("API týmů")
                and item.get("Shoda") == item.get("Týmů v databázi")
                for item in results
            ):
                st.success("Všech pět lig má úplnou shodu týmů.")
            else:
                st.warning(
                    "Některé týmy se neshodují. "
                    "Před importem zápasů je potřeba zkontrolovat rozdíly."
                )

        except Exception as exc:
            st.error(f"Kontrola se nezdařila: {exc}")
            
        
    st.divider()
    st.subheader("Kontrola importu zápasů – 2026/2027")

    st.write(
        "Porovná zápasy z football-data.org se zápasy uloženými "
        "v databázi. Kontrola nic nezapisuje ani nemění."
    )

    if st.button("Zkontrolovat zápasy z API"):
        try:
            with st.spinner("Načítám a porovnávám zápasy pěti lig..."):
                result = classify_match_import()
                
            st.subheader("Kontrola dat z API")

            st.write("Ukázka odehraného zápasu:")
            st.json(result.get("api_samples", {}).get("odehrany"))

            st.write("Ukázka neodehraného zápasu:")
            st.json(result.get("api_samples", {}).get("neodehrany"))

            if result["errors"]:
                st.error("Některé kontroly nebylo možné dokončit.")
                for error in result["errors"]:
                    st.warning(error)

            if result["leagues"]:
                st.dataframe(
                    result["leagues"],
                    use_container_width=True,
                    hide_index=True
                )

                totals = {
                    key: sum(
                        row.get(key, 0)
                        for row in result["leagues"]
                    )
                    for key in [
                        "Nové zápasy",
                        "Již uložené",
                        "Nespárované",
                        "Konflikty",
                        "Duplicitní ID v API",
                    ]
                }

                st.subheader("Celkový přehled")
                st.json(totals)

                if (
                    result["status"] == "ready"
                    and totals["Nespárované"] == 0
                    and totals["Konflikty"] == 0
                    and totals["Duplicitní ID v API"] == 0
                ):
                    st.success(
                        "Kontrola dokončena. Nejsou nalezeny "
                        "nespárované zápasy ani konflikty."
                    )
                else:
                    st.warning(
                        "Před importem je potřeba prověřit "
                        "uvedené nesrovnalosti."
                    )

        except Exception as exc:
            st.error(f"Kontrola importu selhala: {exc}")
            
    st.divider()
    st.subheader("Náhled synchronizace zápasů – 2026/2027")

    st.write(
        "Porovná aktuální zápasy z API s databází. "
        "Zobrazí nové zápasy, změny výsledků a termínů "
        "a ruční zápasy, které se nemají přepisovat. "
        "Tato kontrola nic nezapisuje."
    )

    if st.button("Zobrazit náhled synchronizace"):
        try:
            with st.spinner(
                "Porovnávám zápasy všech pěti lig..."
            ):
                result = preview_match_sync()

            if result["errors"]:
                st.error("Některé kontroly nebylo možné dokončit.")

                for error in result["errors"]:
                    st.warning(error)

            if result["leagues"]:
                st.dataframe(
                    result["leagues"],
                    use_container_width=True,
                    hide_index=True
                )

                totals = {
                    key: sum(
                        row.get(key, 0)
                        for row in result["leagues"]
                    )
                    for key in result["leagues"][0]
                    if key not in ("Liga", "Stavy API")
                }

                st.subheader("Celkový přehled")
                st.json(totals)

                if result["status"] == "ready":
                    st.success(
                        "Náhled synchronizace dokončen. "
                        "Databáze nebyla změněna."
                    )

        except Exception as exc:
            st.error(
                f"Náhled synchronizace selhal: {exc}"
            )
            
    st.divider()
    st.subheader("Spuštění synchronizace zápasů")

    st.warning(
        "Synchronizace vloží nové zápasy a aktualizuje "
        "již propojené zápasy. Ruční zápasy zachová."
    )

    confirm_sync = st.checkbox(
        "Potvrzuji spuštění synchronizace sezóny 2026/2027."
    )

    if st.button(
        "Spustit synchronizaci",
        disabled=not confirm_sync
    ):
        try:
            with st.spinner(
                "Synchronizuji zápasy všech pěti lig..."
            ):
                result = apply_match_sync(
                    expected_new_count=1086
                )

            if result["status"] == "success":
                st.success("Synchronizace úspěšně dokončena.")

                st.write(
                    f"Nově vloženo: {result['inserted']}"
                )

                st.write(
                    f"Aktualizováno: {result['updated']}"
                )

            else:
                st.error("Synchronizace nebyla provedena.")

                for error in result["errors"]:
                    st.warning(error)

        except Exception as exc:
            st.error(
                f"Synchronizace selhala: {exc}"
            )
            

    st.divider()
    st.subheader("Diagnostika ručních zápasů – 2026/2027")

    st.write(
        "Vyhledá ručně uložené zápasy bez externího ID "
        "a porovná je se zápasy z API podle týmů bez ohledu "
        "na datum. Zobrazí také rozdíl mezi uloženým datem "
        "a datem z API. Kontrola nic nemění v databázi."
    )

    if st.button("Spustit diagnostiku ručních zápasů"):
        try:
            with st.spinner(
                "Porovnávám ruční zápasy se všemi pěti ligami..."
            ):
                result = diagnose_manual_matches()

            if result["errors"]:
                st.error("Některé kontroly nebylo možné dokončit.")
                for error in result["errors"]:
                    st.warning(error)

            if result["matches"]:
                st.dataframe(
                    result["matches"],
                    use_container_width=True,
                    hide_index=True
                )

                st.subheader("Souhrn diagnostiky")

                rows = result["matches"]

                summary = {
                    "Celkem ručních zápasů": len(rows),
                    "Stejné týmy": sum(
                        row["Typ shody"] == "Stejné týmy"
                        for row in rows
                    ),
                    "Prohozené týmy": sum(
                        row["Typ shody"] == "Prohozené týmy"
                        for row in rows
                    ),
                    "Nenalezeno": sum(
                        row["Typ shody"] == "Nenalezeno"
                        for row in rows
                    ),
                }

                st.json(summary)

                st.info(
                    "Diagnostika pouze čte data. "
                    "Žádné zápasy, výsledky ani predikce nebyly změněny."
                )

            else:
                st.warning("Nebyly nalezeny žádné ruční zápasy.")

        except Exception as exc:
            st.error(
                f"Diagnostika ručních zápasů selhala: {exc}"
            )
            
    st.divider()
    st.subheader("Náhled opravy dat zápasů – 2026/2027")

    st.write(
        "Zobrazí ruční zápasy před 28. 11. 2026 "
        "a navržená data z API. Databázi nijak nemění."
    )

    if st.button("Zobrazit náhled opravy dat"):
        try:
            with st.spinner("Porovnávám ruční zápasy s API..."):
                result = preview_match_date_corrections()

            if result["errors"]:
                st.error("Některé ligy se nepodařilo načíst:")
                for error in result["errors"]:
                    st.write(f"- {error}")

            rows = result["matches"]

            if rows:
                st.dataframe(
                    rows,
                    use_container_width=True,
                    hide_index=True,
                )

                st.write({
                    "Celkem kontrolovaných": len(rows),
                    "Datum k opravě": sum(
                        r["Stav"] == "Datum k opravě" for r in rows
                    ),
                    "Datum již souhlasí": sum(
                        r["Stav"] == "Datum již souhlasí" for r in rows
                    ),
                    "Nejednoznačné": sum(
                        r["Stav"] == "Nejednoznačné – ruční kontrola"
                        for r in rows
                    ),
                })

                st.info("Náhled nic nezměnil v databázi.")
            else:
                st.warning(
                    "Nebyly nalezeny žádné ruční zápasy "
                    "před 28. 11. 2026."
                )

        except Exception as exc:
            st.error(f"Náhled opravy selhal: {exc}")


    st.divider()
    st.subheader("Oprava dat ručních zápasů – 2026/2027")

    st.warning(
        "Tato operace změní pouze datum zápasů před 28. 11. 2026. "
        "Výsledky, týmy, predikce a ostatní údaje zůstanou beze změny."
    )

    confirm_date_fix = st.checkbox(
        "Potvrzuji opravu dat 527 ručních zápasů.",
        key="confirm_date_fix_2026"
    )

    if st.button(
        "Opravit data zápasů",
        type="primary",
        disabled=not confirm_date_fix
    ):
        try:
            with st.spinner("Ověřuji a opravuji data zápasů..."):
                result = apply_match_date_corrections()

            if result["status"] == "success":
                st.success(
                    f"Hotovo. Opraveno {result['updated']} dat zápasů."
                )
                st.json(result)
            else:
                st.error("Oprava nebyla dokončena.")

        except Exception as exc:
            st.error(f"Oprava dat selhala: {exc}")

    
    st.divider()
    st.subheader("Hromadné predikce zápasů")

    st.write(
        "Vypočítá predikce všech neodehraných zápasů "
        "sezóny 2026/2027 ve všech ligách a uloží je do databáze."
    )

    confirm_predictions = st.checkbox(
        "Potvrzuji výpočet predikcí sezóny 2026/2027."
    )

    if st.button(
        "Vypočítat predikce celé sezóny",
        disabled=not confirm_predictions
    ):
        try:
            with st.spinner("Počítám predikce zápasů..."):

                with SessionLocal() as db:
                    season_ids = list(db.scalars(
                        select(Season.id).where(
                            Season.name == "2026/2027"
                        )
                    ))

                if not season_ids:
                    st.error("Sezóna 2026/2027 nebyla nalezena.")
                    st.stop()

                total_created = 0
                total_updated = 0
                total_matches = 0

                for season_id in season_ids:
                    result = generate_season_predictions(season_id)

                    total_created += result.get("created", 0)
                    total_updated += result.get("updated", 0)
                    total_matches += result.get("total", 0)

                st.success("Hromadné predikce dokončeny.")

                st.write(f"Nové predikce: {total_created}")
                st.write(f"Aktualizované predikce: {total_updated}")
                st.write(f"Celkem zápasů: {total_matches}")

        except Exception as exc:
            st.error(
                f"Výpočet predikcí selhal: {exc}"
            )

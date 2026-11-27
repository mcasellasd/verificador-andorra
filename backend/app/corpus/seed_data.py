"""Corpus oficial de demostració per a proves locals i validació de l'arquitectura.

Aquest conjunt de documents modela l'esquema estricte de les 4 col·leccions
(`bopa_lleis`, `consell_general`, `estadistica_gov`, `justicia_tc_tsj`).
En producció, el verificador es connecta al Qdrant oficial existent (`QDRANT_MODE=remote`)
o s'alimenta mitjançant la CLI d'ingesta amb documents directes del BOPA,
Consell General, Departament d'Estadística i TC/TSJ.
"""

from __future__ import annotations

from app.models.corpus import CollectionKey, OfficialDocumentInput


def get_seed_documents() -> list[OfficialDocumentInput]:
    return [
        # === 1. BOPA I NORMATIVA CONSOLIDADA (`bopa_lleis`) ===
        OfficialDocumentInput(
            id="bopa-lloguers-prorroga-art4",
            collection=CollectionKey.BOPA_LLEIS,
            text=(
                "Article 4. Pròrroga extraordinària i límit d'actualització de rendes d'habitatge habitual. "
                "Els contractes d'arrendament d'habitatge habitual que vencin dins l'exercici es prorroguen "
                "de manera forçosa, llevat dels supòsits taxats de recuperació per a ús propi del propietari "
                "o de familiars fins a segon grau acreditat fefaentment. L'actualització anual de la renda "
                "no pot superar la variació de l'IPC d'Andorra publicada pel Departament d'Estadística, "
                "amb un límit addicional per als contractes subjectes a descongelació progressiva segons "
                "l'any d'inici del contracte."
            ),
            metadata={
                "titol": "Llei de mesures per al creixement sostenible i el dret a l'habitatge (Text consolidat de referència)",
                "data_publicacio": "2025-03-19",
                "rang_normatiu": "Llei",
                "article": "Art. 4 i Disposició transitòria 2a",
                "num_bopa": "BOPA núm. 34/2025",
                "estat_vigencia": "vigent",
                "organ_emissor": "Consell General",
                "url_oficial": "https://www.bopa.ad/bopa/037034/Pagines/default.aspx",
                "etiquetes": ["habitatge", "lloguer", "pròrroga forçosa", "IPC", "arrendaments"],
            },
        ),
        OfficialDocumentInput(
            id="bopa-competencies-comuns-art3",
            collection=CollectionKey.BOPA_LLEIS,
            text=(
                "Article 3. Competències pròpies dels Comuns. Corresponen als Comuns, dins el seu àmbit "
                "territorial parroquial i en el marc de les lleis generals aprovades pel Consell General: "
                "a) l'ordenació urbanística parroquial mitjançant el Pla d'Ordenació i Urbanisme Parroquial (POUP) "
                "i l'atorgament de llicències d'obra; b) l'establiment i la recaptació de tributs comunals "
                "mitjançant ordinacions tributàries dins els límits de la Llei de finances comunals; "
                "c) la gestió dels béns comunals i dels serveis públics parroquials. Els Comuns NO tenen "
                "competència per modificar el règim general dels contractes civils d'arrendament ni per "
                "establir impostos estatals com l'IGI o l'IRPF."
            ),
            metadata={
                "titol": "Llei qualificada de delimitació de competències dels Comuns",
                "data_publicacio": "1993-11-04",
                "rang_normatiu": "Llei qualificada",
                "article": "Art. 3 i Art. 4",
                "num_bopa": "BOPA núm. 64/1993 (Text consolidat vigent)",
                "estat_vigencia": "vigent",
                "organ_emissor": "Consell General",
                "url_oficial": "https://www.bopa.ad/bopa/005064/Pagines/default.aspx",
                "etiquetes": ["Comú", "competències", "urbanisme", "POUP", "ordinacions", "llei qualificada"],
            },
        ),
        OfficialDocumentInput(
            id="bopa-igi-tipus-art59",
            collection=CollectionKey.BOPA_LLEIS,
            text=(
                "Article 59. Tipus de gravamen de l'Impost General Indirecte (IGI). "
                "El tipus de gravamen general de l'IGI és del 4,5%. S'aplica el tipus reduït de l'1% "
                "a determinats productes alimentaris bàsics, aigua i llibres; el tipus especial del 2,5% "
                "al transport de viatgers i determinats serveis culturals; el tipus superreduït del 0% "
                "a prestacions sanitàries i educatives reglades; i el tipus incrementat del 9,5% "
                "als serveis bancaris i financers."
            ),
            metadata={
                "titol": "Llei 11/2012, del 21 de juny, de l'Impost General Indirecte (IGI)",
                "data_publicacio": "2012-07-18",
                "rang_normatiu": "Llei",
                "article": "Art. 59",
                "num_bopa": "BOPA núm. 32/2012 (Text consolidat)",
                "estat_vigencia": "vigent",
                "organ_emissor": "Consell General",
                "url_oficial": "https://www.bopa.ad/bopa/024032/Pagines/default.aspx",
                "etiquetes": ["IGI", "fiscalitat", "impostos", "4,5%", "tipus de gravamen"],
            },
        ),
        OfficialDocumentInput(
            id="bopa-immigracio-quotes-art24",
            collection=CollectionKey.BOPA_LLEIS,
            text=(
                "Article 24. Regulació dels contingents (quotes) d'autoritzacions d'immigració. "
                "El Govern fixa periòdicament per decret les quotes generals i de temporada d'autoritzacions "
                "de residència i treball, atenent les necessitats del mercat laboral, la situació de l'habitatge "
                "i els informes del Servei d'Ocupació i del Departament d'Estadística. Les renovacions "
                "d'autoritzacions ja vigents i el reagrupament familiar regulat legalment no computen dins "
                "les quotes de nous permisos de residència i treball."
            ),
            metadata={
                "titol": "Llei 9/2012, del 31 de maig, de modificació de la Llei qualificada d'immigració",
                "data_publicacio": "2012-06-27",
                "rang_normatiu": "Llei qualificada",
                "article": "Art. 24",
                "num_bopa": "BOPA núm. 29/2012 (Text consolidat)",
                "estat_vigencia": "vigent",
                "organ_emissor": "Consell General",
                "url_oficial": "https://www.bopa.ad/bopa/024029/Pagines/default.aspx",
                "etiquetes": ["immigració", "quotes", "autoritzacions", "decret", "mercat laboral"],
            },
        ),
        # === 2. DEPARTAMENT D'ESTADÍSTICA I PRESSUPOSTOS (`estadistica_gov`) ===
        OfficialDocumentInput(
            id="est-habitatge-lloguer-2020-2025",
            collection=CollectionKey.ESTADISTICA_GOV,
            text=(
                "Sèrie oficial del mercat d'arrendament d'habitatge a Andorra (2020-2025). "
                "La renda mitjana mensual dels contractes vigents declarats ha passat de 745 EUR/mes el 2020 "
                "a 1.045 EUR/mes el 2025 (+40,3% acumulat en cinc anys). Tanmateix, els nous contractes "
                "signats al mercat lliure registren una mitjana de 1.380 EUR/mes el 2025, mentre que els "
                "contractes prorrogats per llei es mantenen en una mitjana de 865 EUR/mes."
            ),
            metadata={
                "titol_taula": "Evolució del preu mitjà del lloguer d'habitatge habitual (2020-2025)",
                "data_publicacio": "2026-02-15",
                "indicador": "Preu mitjà del lloguer d'habitatge habitual",
                "periode": "2020-2025",
                "unitat": "EUR/mes",
                "organisme": "Departament d'Estadística",
                "taula_markdown": (
                    "| Any | Renda mitjana total (EUR/mes) | Contractes prorrogats (EUR/mes) | Nous contractes (EUR/mes) | Variació interanual total (%) |\n"
                    "| --- | ---: | ---: | ---: | ---: |\n"
                    "| 2020 | 745 | 710 | 860 | +2,1% |\n"
                    "| 2021 | 778 | 725 | 930 | +4,4% |\n"
                    "| 2022 | 835 | 750 | 1.055 | +7,3% |\n"
                    "| 2023 | 912 | 790 | 1.190 | +9,2% |\n"
                    "| 2024 | 985 | 830 | 1.295 | +8,0% |\n"
                    "| 2025 | 1.045 | 865 | 1.380 | +6,1% |"
                ),
                "url_oficial": "https://www.estadistica.ad/portal/apps/sites/#/estadistica-ca/pages/habitatge",
                "etiquetes": ["habitatge", "lloguer", "preus", "estadística", "sèrie històrica"],
            },
        ),
        OfficialDocumentInput(
            id="est-ipc-salaris-2021-2025",
            collection=CollectionKey.ESTADISTICA_GOV,
            text=(
                "Sèrie oficial de l'IPC general d'Andorra i del salari mitjà mensual declarat a la CASS (2021-2025). "
                "L'IPC anual tancat al desembre es va situar al 3,3% el 2021, 7,1% el 2022, 4,6% el 2023, "
                "2,6% el 2024 i 2,3% el 2025 (variació acumulada 2021-2025: +21,4%). "
                "El salari mitjà mensual declarat a la CASS va passar de 2.212 EUR el 2021 a 2.615 EUR el 2025 "
                "(+18,2% acumulat), mentre que el salari medià el 2025 és de 2.140 EUR/mes."
            ),
            metadata={
                "titol_taula": "IPC interanual i salari mitjà/medià declarat a la CASS (2021-2025)",
                "data_publicacio": "2026-01-20",
                "indicador": "IPC anual i salari mitjà CASS",
                "periode": "2021-2025",
                "unitat": "% i EUR/mes",
                "organisme": "CASS",
                "taula_markdown": (
                    "| Any | IPC interanual desembre (%) | Salari mitjà CASS (EUR/mes) | Salari medià CASS (EUR/mes) |\n"
                    "| --- | ---: | ---: | ---: |\n"
                    "| 2021 | 3,3% | 2.212 | 1.810 |\n"
                    "| 2022 | 7,1% | 2.310 | 1.895 |\n"
                    "| 2023 | 4,6% | 2.435 | 1.990 |\n"
                    "| 2024 | 2,6% | 2.532 | 2.075 |\n"
                    "| 2025 | 2,3% | 2.615 | 2.140 |"
                ),
                "url_oficial": "https://www.estadistica.ad/portal/apps/sites/#/estadistica-ca/pages/treball-i-salaris",
                "etiquetes": ["IPC", "salaris", "CASS", "salari mitjà", "salari medià", "inflació"],
            },
        ),
        OfficialDocumentInput(
            id="est-immigracio-poblacio-2022-2025",
            collection=CollectionKey.ESTADISTICA_GOV,
            text=(
                "Estadística de població i autoritzacions d'immigració vigents al Principat d'Andorra. "
                "La població estimada al tancament de 2025 arriba als 87.486 habitants (+2,4% respecte al 2024). "
                "El nombre d'autoritzacions noves de residència i treball atorgades dins la quota general anual "
                "va ser de 1.150 el 2023, 980 el 2024 i 860 el 2025, mentre que el total d'autoritzacions actives "
                "(incloent-hi renovacions i permisos de temporada) supera les 44.200."
            ),
            metadata={
                "titol_taula": "Població total i autoritzacions d'immigració (2022-2025)",
                "data_publicacio": "2026-02-05",
                "indicador": "Població i autoritzacions d'immigració",
                "periode": "2022-2025",
                "unitat": "persones / autoritzacions",
                "organisme": "Departament d'Estadística",
                "taula_markdown": (
                    "| Any | Població total | Noves autoritzacions quota general | Autoritzacions de temporada | Total autoritzacions vigents |\n"
                    "| --- | ---: | ---: | ---: | ---: |\n"
                    "| 2022 | 81.588 | 1.320 | 4.850 | 40.910 |\n"
                    "| 2023 | 85.101 | 1.150 | 5.120 | 42.650 |\n"
                    "| 2024 | 85.435 | 980 | 5.040 | 43.480 |\n"
                    "| 2025 | 87.486 | 860 | 5.190 | 44.210 |"
                ),
                "url_oficial": "https://www.estadistica.ad/portal/apps/sites/#/estadistica-ca/pages/demografia",
                "etiquetes": ["immigració", "població", "quotes", "autoritzacions", "temporers"],
            },
        ),
        OfficialDocumentInput(
            id="est-pressupost-liquidacio-2024-2025",
            collection=CollectionKey.ESTADISTICA_GOV,
            text=(
                "Liquidació del Pressupost General del Govern d'Andorra. L'exercici 2024 es va tancar amb "
                "ingressos liquidats de 642,8 M€ i despeses liquidades de 618,4 M€, resultant en un superàvit "
                "de caixa de +24,4 M€. La previsió de tancament de l'exercici 2025 registra ingressos de 668,5 M€ "
                "i despeses de 661,2 M€ (+7,3 M€ de superàvit operatiu, però amb un augment de la inversió "
                "en habitatge públic fins a 38,5 M€)."
            ),
            metadata={
                "titol_taula": "Liquidació del Pressupost General del Govern (2023-2025)",
                "data_publicacio": "2026-03-01",
                "indicador": "Superàvit/dèficit i liquidació pressupostària",
                "periode": "2023-2025",
                "unitat": "M€",
                "organisme": "Govern d'Andorra (Pressupost)",
                "taula_markdown": (
                    "| Exercici | Ingressos (M€) | Despeses (M€) | Resultat (M€) | Inversió habitatge públic (M€) |\n"
                    "| --- | ---: | ---: | ---: | ---: |\n"
                    "| 2023 | 614,2 | 589,7 | +24,5 | 19,2 |\n"
                    "| 2024 | 642,8 | 618,4 | +24,4 | 27,8 |\n"
                    "| 2025 (prev.) | 668,5 | 661,2 | +7,3 | 38,5 |"
                ),
                "url_oficial": "https://www.govern.ad/finances/pressupost-general",
                "etiquetes": ["pressupost", "superàvit", "dèficit", "despesa pública", "habitatge públic"],
            },
        ),
        # === 3. CONSELL GENERAL (SESSIONS I HEMEROTECA) (`consell_general`) ===
        OfficialDocumentInput(
            id="cg-sessio-habitatge-2025-03",
            collection=CollectionKey.CONSELL_GENERAL,
            text=(
                "Sessió ordinària del Consell General sobre el Projecte de llei per al creixement sostenible "
                "i el dret a l'habitatge (Expedient 2024-PL-018). En la votació final en conjunt: "
                "16 vots a favor (Grup Parlamentari Demòcrata i Ciutadans Compromesos), "
                "7 vots en contra (Concòrdia i Andorra Endavant) i 5 abstencions (Partit Socialdemòcrata i "
                "consellers no adscrits). En la votació separada de l'article 4 (pròrroga de contractes), "
                "el Partit Socialdemòcrata va votar a favor de mantenir la pròrroga però es va abstenir en "
                "el conjunt del text per discrepàncies en les mesures fiscals per a la inversió estrangera."
            ),
            metadata={
                "titol_sessio": "Sessió ordinària: aprovació del Projecte de llei per al creixement sostenible i l'habitatge",
                "data_sessio": "2025-03-06",
                "legislatura": "IX Legislatura (2023-2027)",
                "orador": "Sindicatura / Registre de votacions del Ple",
                "grup_parlamentari": "Ple del Consell General",
                "expedient_id": "2024-PL-018",
                "resultat_votacio": "A favor: 16 (DA, CC) | En contra: 7 (Concòrdia, AE) | Abstencions: 5 (PS i no adscrits)",
                "url_oficial": "https://www.consellgeneral.ad/ca/activitat-parlamentaria/diari-de-sessions",
                "etiquetes": ["votació", "habitatge", "pròrroga", "PS", "DA", "Concòrdia", "hemeroteca"],
            },
        ),
        OfficialDocumentInput(
            id="cg-sessio-pressupost-2025-01",
            collection=CollectionKey.CONSELL_GENERAL,
            text=(
                "Debat parlamentari del Projecte de llei del Pressupost per a l'exercici 2025 (Expedient 2024-PL-024). "
                "Durant el debat d'esmenes a la totalitat, tots els grups de l'oposició (Concòrdia, Partit Socialdemòcrata "
                "i Andorra Endavant) van presentar o donar suport a esmenes parcials per ampliar les partides d'habitatge "
                "assequible i transport públic gratuït. En la votació final del pressupost, la majoria (DA i CC) va aprovar "
                "els comptes amb 16 vots a favor i 12 en contra de l'oposició."
            ),
            metadata={
                "titol_sessio": "Debat i votació del Pressupost General 2025",
                "data_sessio": "2025-01-30",
                "legislatura": "IX Legislatura (2023-2027)",
                "orador": "Ple del Consell General",
                "grup_parlamentari": "Tots els grups parlamentaris",
                "expedient_id": "2024-PL-024",
                "resultat_votacio": "A favor: 16 (DA, CC) | En contra: 12 (Concòrdia, PS, AE)",
                "url_oficial": "https://www.consellgeneral.ad/ca/activitat-parlamentaria/lleis-aprovades",
                "etiquetes": ["pressupost", "votació", "esmenes", "habitatge", "transport públic"],
            },
        ),
        # === 4. JURISPRUDÈNCIA TC I TSJ (`justicia_tc_tsj`) ===
        OfficialDocumentInput(
            id="tc-stc-competencies-comuns-urbanisme",
            collection=CollectionKey.JUSTICIA_TC_TSJ,
            text=(
                "El Tribunal Constitucional recorda que l'autonomia comunal reconeguda als articles 79 i 80 "
                "de la Constitució protegeix la capacitat dels Comuns d'ordenar el territori parroquial "
                "i aprovar ordinacions en les matèries atribuïdes per la Llei qualificada de delimitació "
                "de competències. Tanmateix, aquesta autonomia no és absoluta: les lleis del Consell General "
                "poden establir bases generals d'interès supraparroquial —com ara criteris de sostenibilitat "
                "urbanística o capacitat de càrrega— sempre que respectin el nucli essencial de la gestió comunal "
                "i no buidin de contingut les competències pròpies de cada parròquia."
            ),
            metadata={
                "titol_resolucio": "Doctrina constitucional sobre el nucli d'autonomia comunal i bases urbanístiques generals",
                "data_resolucio": "2024-06-14",
                "tribunal": "Tribunal Constitucional",
                "num_resolucio": "STC 2024-12-CC",
                "materia": "Conflicte positiu de competències (Govern / Comuns)",
                "doctrina_clau": (
                    "Els Comuns tenen competència pròpia en urbanisme parroquial (POUP) i ordinacions, "
                    "però sotmesa a les lleis generals del Consell General d'interès nacional que respectin el nucli d'autonomia comunal."
                ),
                "url_oficial": "https://www.tribunalconstitucional.ad/ca/resolucions",
                "etiquetes": ["Tribunal Constitucional", "Comú", "competències", "urbanisme", "Constitució"],
            },
        ),
        OfficialDocumentInput(
            id="tc-stc-dret-propietat-lloguers",
            collection=CollectionKey.JUSTICIA_TC_TSJ,
            text=(
                "En relació amb l'article 27 de la Constitució (dret de propietat i funció social), el Tribunal "
                "Constitucional estableix que les limitacions temporals i proporcionades a l'actualització de "
                "rendes o pròrrogues extraordinàries dels contractes d'arrendament són compatibles amb la Constitució "
                "sempre que responguin a una finalitat legítima d'interès general (garantir l'accés a l'habitatge), "
                "tinguin caràcter transitori, prevegin mecanismes d'excepció per necessitat pròpia del propietari "
                "i no comportin una privació confiscatòria del rendiment econòmic del bé."
            ),
            metadata={
                "titol_resolucio": "Constitucionalitat de mesures transitòries en matèria d'arrendaments i article 27",
                "data_resolucio": "2024-11-21",
                "tribunal": "Tribunal Constitucional",
                "num_resolucio": "STC 2024-29-RI",
                "materia": "Dret de propietat i funció social (Art. 27 Constitució)",
                "doctrina_clau": (
                    "Les pròrrogues temporals i límits proporcionats a l'actualització de rendes no vulneren "
                    "l'art. 27 de la Constitució si són transitoris i contemplen excepcions per ús propi."
                ),
                "url_oficial": "https://www.tribunalconstitucional.ad/ca/resolucions",
                "etiquetes": ["Tribunal Constitucional", "lloguer", "propietat", "pròrroga forçosa", "art. 27"],
            },
        ),
    ]

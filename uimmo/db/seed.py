# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Rows every new client database starts with: the cost types.

The allocatable types follow the list of operating costs in section 2 of the German
Betriebskostenverordnung (``BetrKVNo``). ``Keywords`` are words that point to a cost type in
the purpose of a bank transfer or in the text of a receipt; they drive the suggestions and can
be edited in the app. Whether a cost may be passed on to a tenant in a given case is decided
by the lease, not by this table.
"""

RENT_KEYWORDS = 'miete,warmmiete,gesamtmiete,mietzahlung'
COLD_RENT_KEYWORDS = 'kaltmiete,grundmiete,nettomiete'

# (Code, Name, Kind, CostGroup, IsAllocatable, AllocationKey, MeterType, BetrKVNo, Keywords)
COST_TYPES = [
    # what a tenant transfers: the whole rent in one sum. Its parts below are for the tenant who
    # really pays them one by one; what was cold rent and what an advance is worked out from the lease.
    ('MIETE', 'Miete', 'income', 'rent', 0, 'direct', '', None, RENT_KEYWORDS),
    ('KALTMIETE', 'Kaltmiete', 'income', 'rent', 0, 'direct', '', None, COLD_RENT_KEYWORDS),
    ('MIETE_SONSTIGE', 'Sonstige Miete (Stellplatz, Zuschläge)', 'income', 'rent', 0, 'direct', '', None,
     'stellplatz,garagenmiete,garage'),
    ('BK_VORAUSZAHLUNG', 'Betriebskosten-Vorauszahlung', 'income', 'advance', 0, 'direct', '', None,
     'nebenkosten,betriebskosten,vorauszahlung,nk'),
    ('HK_VORAUSZAHLUNG', 'Heizkosten-Vorauszahlung', 'income', 'advance', 0, 'direct', '', None, 'heizkosten'),
    ('BK_ABRECHNUNG', 'Ergebnis Nebenkostenabrechnung', 'income', 'settlement', 0, 'direct', '', None,
     'nachzahlung,nebenkostenabrechnung,betriebskostenabrechnung,guthaben'),
    ('KAUTION', 'Kaution', 'neutral', 'deposit', 0, 'direct', '', None, 'kaution,mietsicherheit'),
    ('SONSTIGE_EINNAHME', 'Sonstige Einnahme', 'income', 'other', 0, 'direct', '', None, ''),

    ('GRUNDSTEUER', 'Grundsteuer', 'expense', 'operating', 1, 'living_area', '', 1, 'grundsteuer,grundbesitzabgaben'),
    ('WASSER', 'Wasserversorgung', 'expense', 'operating', 1, 'persons', 'water', 2,
     'wasser,trinkwasser,wasserversorgung,frischwasser'),
    ('ABWASSER', 'Entwässerung', 'expense', 'operating', 1, 'persons', 'water', 3,
     'abwasser,entwaesserung,schmutzwasser,niederschlagswasser,kanal'),
    ('HEIZUNG', 'Heizung', 'expense', 'operating', 1, 'living_area', 'heat', 4,
     'heizung,heizoel,fernwaerme,erdgas,gaslieferung,brennstoff,heizkosten,waerme'),
    ('WARMWASSER', 'Warmwasser', 'expense', 'operating', 1, 'persons', 'hot_water', 5, 'warmwasser'),
    ('AUFZUG', 'Aufzug', 'expense', 'operating', 1, 'living_area', '', 7, 'aufzug,fahrstuhl'),
    ('STRASSENREINIGUNG', 'Straßenreinigung', 'expense', 'operating', 1, 'living_area', '', 8,
     'strassenreinigung,winterdienst'),
    ('MUELL', 'Müllbeseitigung', 'expense', 'operating', 1, 'persons', '', 8,
     'muell,abfall,abfallgebuehren,muellabfuhr,entsorgung,restmuell'),
    ('GEBAEUDEREINIGUNG', 'Gebäudereinigung', 'expense', 'operating', 1, 'living_area', '', 9,
     'treppenhausreinigung,gebaeudereinigung,reinigung,ungeziefer'),
    ('GARTENPFLEGE', 'Gartenpflege', 'expense', 'operating', 1, 'living_area', '', 10,
     'gartenpflege,garten,gruenpflege,heckenschnitt'),
    ('ALLGEMEINSTROM', 'Beleuchtung / Allgemeinstrom', 'expense', 'operating', 1, 'living_area', '', 11,
     'allgemeinstrom,hausstrom,strom,beleuchtung'),
    ('SCHORNSTEINFEGER', 'Schornsteinreinigung', 'expense', 'operating', 1, 'living_area', '', 12,
     'schornsteinfeger,kaminkehrer,feuerstaettenschau,emissionsmessung'),
    ('VERSICHERUNG', 'Sach- und Haftpflichtversicherung', 'expense', 'operating', 1, 'living_area', '', 13,
     'gebaeudeversicherung,wohngebaeudeversicherung,haftpflicht,versicherung'),
    ('HAUSWART', 'Hauswart', 'expense', 'operating', 1, 'living_area', '', 14, 'hausmeister,hauswart'),
    ('ANTENNE', 'Antenne / Breitband', 'expense', 'operating', 1, 'units', '', 15, 'breitband,glasfaser,antenne'),
    ('WAESCHEPFLEGE', 'Einrichtungen für die Wäschepflege', 'expense', 'operating', 1, 'units', '', 16,
     'waschkueche'),
    ('SONSTIGE_BK', 'Sonstige Betriebskosten', 'expense', 'operating', 1, 'living_area', '', 17,
     'wartung,rauchwarnmelder,dachrinnenreinigung,legionellen'),

    ('INSTANDHALTUNG', 'Instandhaltung / Reparatur', 'expense', 'maintenance', 0, 'direct', '', None,
     'reparatur,instandsetzung,handwerker,sanitaer,elektro,maler,dachdecker'),
    ('VERWALTUNG', 'Verwaltungskosten', 'expense', 'admin', 0, 'direct', '', None,
     'verwaltergebuehr,hausverwaltung,verwaltung,steuerberater'),
    ('HAUSGELD', 'Hausgeld (WEG)', 'expense', 'weg', 0, 'direct', '', None, 'hausgeld,wohngeld'),
    ('RUECKLAGE', 'Erhaltungsrücklage (WEG)', 'expense', 'weg', 0, 'direct', '', None,
     'ruecklage,instandhaltungsruecklage,erhaltungsruecklage'),
    ('ZINSEN', 'Darlehenszinsen', 'expense', 'finance', 0, 'direct', '', None, 'zinsen,darlehen,annuitaet'),
    ('TILGUNG', 'Darlehenstilgung', 'neutral', 'finance', 0, 'direct', '', None, 'tilgung'),
    ('BANKGEBUEHREN', 'Kontoführung', 'expense', 'finance', 0, 'direct', '', None,
     'kontofuehrung,entgeltabschluss,kontoentgelt'),
    ('SONSTIGE_AUSGABE', 'Sonstige Ausgabe', 'expense', 'other', 0, 'direct', '', None, ''),
    ('UMBUCHUNG', 'Umbuchung zwischen eigenen Konten', 'neutral', 'transfer', 0, 'direct', '', None,
     'umbuchung,uebertrag'),
    ('PRIVAT', 'Privat (Entnahme / Einlage)', 'neutral', 'transfer', 0, 'direct', '', None, 'entnahme,einlage,privat'),
]


def cost_types(db) -> None:
    """Insert the cost types that are missing (matched by ``Code``)."""
    known = {r[0] for r in db.q('SELECT Code FROM CostTypes')}
    for order, row in enumerate(COST_TYPES, 1):
        code, name, kind, group, allocatable, key, meter, number, keywords = row
        if code in known:
            continue
        db.insert('CostTypes', {
            'Code': code, 'Name': name, 'Kind': kind, 'CostGroup': group, 'IsAllocatable': allocatable,
            'AllocationKey': key, 'MeterType': meter, 'BetrKVNo': number, 'Keywords': keywords,
            'SortOrder': order * 10})

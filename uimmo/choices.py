# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Fixed value lists: the code stored in the database and its German label.

A new value is added here and nowhere else; forms, filters and validation read these dicts.
Labels go through ``i18n.t`` where they are shown, so the keys here are the German texts.
"""

OWNERSHIP_TYPES = {
    'Sole': 'Alleineigentum',
    'Condominium': 'WEG (Gemeinschaft)',
    'Unit': 'Einheit',
}

OBJECT_TYPES = {
    'Building': 'Gebäude',
    'Land': 'Grundstück',
    'Apartment': 'Wohnung',
    'Commercial': 'Gewerbe',
    'Garage': 'Garage',
    'ParkingSpace': 'Stellplatz',
    'Other': 'Sonstiges',
}

SALUTATIONS = ('', 'Herr', 'Frau', 'Eheleute', 'Familie', 'Firma')

CONTACT_TYPES = {'Person': 'Person', 'Company': 'Firma / Behörde'}

ACCOUNT_TYPES = {
    'Rent': 'Mietenkonto',
    'Giro': 'Girokonto',
    'Deposit': 'Kautionskonto',
    'WegGiro': 'WEG-Girokonto',
    'WegReserve': 'WEG-Rücklagenkonto',
    'Cash': 'Kasse',
    'Other': 'Sonstiges',
}

DOCUMENT_TYPES = {
    'invoice': 'Rechnung allgemein',
    'notice': 'Bescheid (Steuer, Gebühren)',
    'water': 'Wasserabrechnung',
    'energy': 'Strom- / Gasabrechnung',
    'heating': 'Heizkostenabrechnung',
    'insurance': 'Versicherung',
    'operating_statement': 'Nebenkostenabrechnung',
    'weg_statement': 'Hausgeldabrechnung',
    'budget': 'Wirtschaftsplan',
    'lease': 'Mietvertrag',
    'handover': 'Übergabeprotokoll',
    'plans': 'Baupläne',
    'partition': 'Teilungserklärung',
    'land_register': 'Grundbuchauszug',
    'energy_certificate': 'Energieausweis',
    'bank_statement': 'Kontoauszug',
    'letter': 'Schriftverkehr',
    'other': 'Sonstiges',
}

BASE_TYPES = {'basic': 'Basisdokument', 'voucher': 'Beleg (buchungsrelevant)'}
# document types that make a new upload a voucher
VOUCHER_TYPES = frozenset({'invoice', 'notice', 'water', 'energy', 'heating', 'insurance', 'weg_statement'})

COST_BEARERS = {'': '–', 'tenant': 'Mieter', 'owner': 'Eigentümer', 'weg': 'WEG'}

DOCUMENT_STATUS = {'new': 'neu', 'read': 'gelesen', 'confirmed': 'bestätigt'}

PICTURE_TYPES = {'main': 'Hauptansicht', 'floorplan': 'Grundriss', 'siteplan': 'Lageplan', 'other': 'Sonstige'}

ALLOCATION_KEYS = {
    'living_area': 'Wohnfläche',
    'usable_area': 'Nutzfläche',
    'total_area': 'Wohn- und Nutzfläche',
    'units': 'Einheiten',
    'persons': 'Personen',
    'share': 'Miteigentumsanteil',
    'consumption': 'Verbrauch',
    'direct': 'Direktzuordnung',
}
ALLOCATION_UNITS = {'living_area': 'm²', 'usable_area': 'm²', 'total_area': 'm²', 'units': 'Einh.', 'persons': 'Personentage',
                    'share': 'Anteile', 'consumption': '', 'direct': ''}

METER_TYPES = {
    'water': ('Kaltwasser', 'm³'),
    'hot_water': ('Warmwasser', 'm³'),
    'heat': ('Wärme', 'kWh'),
    'electricity': ('Strom', 'kWh'),
    'gas': ('Gas', 'm³'),
}

COST_KINDS = {'income': 'Einnahme', 'expense': 'Ausgabe', 'neutral': 'Neutral'}

COST_GROUPS = {
    'rent': 'Miete',
    'advance': 'Vorauszahlungen',
    'operating': 'Betriebskosten',
    'maintenance': 'Instandhaltung',
    'admin': 'Verwaltung',
    'finance': 'Finanzierung',
    'weg': 'WEG',
    'deposit': 'Kaution',
    'settlement': 'Abrechnung',
    'transfer': 'Umbuchung / Privat',
    'other': 'Sonstiges',
}

TRANSACTION_STATUS = {'open': 'offen', 'booked': 'gebucht', 'ignored': 'ignoriert'}

SETTLEMENT_STATUS = {'draft': 'Entwurf', 'final': 'Abgeschlossen'}
ADVANCE_MODES = {'paid': 'gezahlte Vorauszahlungen', 'agreed': 'vereinbarte Vorauszahlungen'}

# What files and bank accounts can be attached to: entity type -> (table, German label)
LINK_TARGETS = {
    'Property': ('Properties', 'Objekt'),
    'Contact': ('Contacts', 'Kontakt'),
    'Lease': ('Leases', 'Mietvertrag'),
    'Transaction': ('BankTransactions', 'Kontobewegung'),
    'Settlement': ('Settlements', 'Abrechnung'),
}

ROLES = {'read': 'lesen', 'write': 'lesen und schreiben'}

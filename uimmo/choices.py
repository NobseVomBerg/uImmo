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

#: The document types in the three groups their form shows them in: code -> (heading, what it means, {type: label}).
#: A bill waits for its payment. A standing paper says what is paid again and again: payments can be put to it, but none
#: has to be. A file is only kept.
DOCUMENT_GROUPS = {
    'bill': ('Rechnungen und Zahlungsbelege', 'Daraus wird gebucht: mit Betrag, Kostenart und Kontobewegung.', {
        'invoice': 'Rechnung', 'receipt': 'Quittung / Kassenbon', 'notice': 'Bescheid (Steuer, Gebühren)',
        'insurance': 'Versicherungsbeitrag', 'water': 'Wasserabrechnung', 'energy': 'Strom- / Gasabrechnung',
        'heating': 'Heizkostenabrechnung', 'weg_statement': 'Hausgeldabrechnung'}),
    'standing': ('Verträge und eigene Abrechnungen', 'Sie sagen, was gezahlt wird. Die Zahlungen lassen sich zuordnen.', {
        'lease': 'Mietvertrag', 'contract': 'Sonstiger Vertrag', 'budget': 'Wirtschaftsplan',
        'operating_statement': 'Nebenkostenabrechnung'}),
    'file': ('Unterlagen', 'Nur zum Nachschlagen.', {
        'handover': 'Übergabeprotokoll', 'plans': 'Baupläne', 'partition': 'Teilungserklärung',
        'land_register': 'Grundbuchauszug', 'energy_certificate': 'Energieausweis', 'bank_statement': 'Kontoauszug',
        'letter': 'Schriftverkehr', 'other': 'Sonstiges'}),
}
DOCUMENT_TYPES = {code: label for _, _, types in DOCUMENT_GROUPS.values() for code, label in types.items()}
BILL_TYPES = frozenset(DOCUMENT_GROUPS['bill'][2])
PRICED_TYPES = BILL_TYPES | {'contract', 'budget', 'operating_statement'}       # name an amount, an issuer, a kind of cost


def document_group(codes: str) -> str:
    """The group of a document by its types ("lease,invoice"): a bill among them makes it one, then a standing paper."""
    chosen = set((codes or '').split(','))
    return next((group for group in ('bill', 'standing') if chosen & set(DOCUMENT_GROUPS[group][2])), 'file')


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

#: who uses a unit the owner has not let (``Leases.OwnUseKind``)
OWN_USES = {'private': 'privat', 'business': 'eigene Firma'}
#: what a unit is used for, in the order the overview of a year shows it (:mod:`uimmo.usage`)
USES = {'let': 'vermietet', 'private': 'privat', 'business': 'Firma'}

ADVANCE_MODES = {'paid': 'gezahlte Vorauszahlungen', 'agreed': 'vereinbarte Vorauszahlungen'}

# What files and bank accounts can be attached to: entity type -> (table, German label)
LINK_TARGETS = {
    'Property': ('Properties', 'Objekt'),
    'Contact': ('Contacts', 'Kontakt'),
    'Lease': ('Leases', 'Mietvertrag'),
    'Transaction': ('BankTransactions', 'Kontobewegung'),
    'Booking': ('Bookings', 'Buchung'),
    'Settlement': ('Settlements', 'Abrechnung'),
}

ROLES = {'read': 'lesen', 'write': 'lesen und schreiben'}

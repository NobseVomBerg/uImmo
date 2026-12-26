# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""What a suggestion is: one way to book a payment, how sure it is, and why (see :mod:`uimmo.suggest`)."""
import hashlib
import json
from dataclasses import dataclass, field

SAFE_SCORE = 85
_BOOKED = ('AmountCents', 'CostTypeID', 'PropertyID', 'LeaseID', 'PeriodFrom', 'PeriodTo')


@dataclass
class Suggestion:
    score: int                              # 0 to 99, as it is shown
    kind: str
    title: str
    reasons: list
    lines: list
    document_id: int = None
    key: str = ''
    details: dict = field(default_factory=dict)

    @property
    def safe(self) -> bool:
        return self.score >= SAFE_SCORE

    @property
    def kinds(self) -> str:
        """What it is booked as, by the names of the cost types: "Miete + Kaution"."""
        return ' + '.join(dict.fromkeys(line['CostTypeName'] for line in self.lines))

    @property
    def mark(self) -> str:
        """A short sign of what would be booked. A form carries it, so that nothing else is booked than was shown."""
        said = [[line[name] for name in _BOOKED] for line in self.lines]
        return hashlib.sha256(json.dumps(said).encode()).hexdigest()[:16]

    def doubt(self, reason: str, by: int = 5) -> None:
        """Take the safety away and say why. One that is not safe anyway stays as it is."""
        if self.safe:
            self.score = SAFE_SCORE - by
            self.reasons.append(reason)


def line(amount, cost_type, property_id=None, lease_id=None, contact_id=None, text='', period=None, labor=0, vat=0) -> dict:
    """A line of a booking as ``banking.book`` takes it, with the name of the cost type for the page."""
    return {'AmountCents': amount, 'CostTypeID': cost_type['ID'], 'CostTypeName': cost_type['Name'],
            'PropertyID': property_id, 'LeaseID': lease_id, 'ContactID': contact_id, 'Text': text,
            'PeriodFrom': period[0] if period else None, 'PeriodTo': period[1] if period else None,
            'LaborCents': labor, 'VatCents': vat}

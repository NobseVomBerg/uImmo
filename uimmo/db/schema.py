# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 unsix IT Engineering
# Kommerzielle Lizenz ohne AGPL-Pflichten verfügbar – Kontakt: office@unsix.com
"""Tables of a client database.

Naming: tables and columns in PascalCase, keys ``ID`` and ``<Table singular>ID``. Money is an
INTEGER in cents and its column ends in ``Cents``. Dates are TEXT ``YYYY-MM-DD``; an open end
is NULL. ``docs/datenmodell.md`` explains what each table is for.

A change to this file needs ``SCHEMA_STEP`` + 1 in ``uimmo/version.py`` (``PATCH`` back to 0)
and an entry in ``MIGRATIONS`` under the new ``SCHEMA_VERSION``. A fresh database runs ``SCHEMA`` and is stamped with the current version;
an older one runs the migrations it has not seen.
"""

SCHEMA = """
CREATE TABLE Settings (
    Key TEXT PRIMARY KEY,
    Value TEXT NOT NULL
);

CREATE TABLE Properties (
    ID INTEGER PRIMARY KEY,
    ParentID INTEGER REFERENCES Properties(ID) ON DELETE RESTRICT,
    OwnershipType TEXT NOT NULL CHECK (OwnershipType IN ('Sole', 'Condominium', 'Unit')),
    ObjectType TEXT NOT NULL DEFAULT 'Building',
    Abbreviation TEXT NOT NULL,
    Name TEXT NOT NULL DEFAULT '',
    Street TEXT NOT NULL DEFAULT '',
    PostalCode TEXT NOT NULL DEFAULT '',
    City TEXT NOT NULL DEFAULT '',
    Country TEXT NOT NULL DEFAULT 'Deutschland',
    Location TEXT NOT NULL DEFAULT '',
    LandArea REAL,
    LivingArea REAL,
    UsableArea REAL,
    Share INTEGER,
    ShareTotal INTEGER NOT NULL DEFAULT 10000,
    Rooms REAL,
    ConstructionYear INTEGER,
    Notes TEXT NOT NULL DEFAULT '',
    IsActive INTEGER NOT NULL DEFAULT 1,
    CreatedAt TEXT NOT NULL,
    CHECK ((OwnershipType = 'Unit') = (ParentID IS NOT NULL))
);
CREATE INDEX PropertiesParent ON Properties(ParentID);

CREATE TABLE Contacts (
    ID INTEGER PRIMARY KEY,
    ContactType TEXT NOT NULL DEFAULT 'Person' CHECK (ContactType IN ('Person', 'Company')),
    Salutation TEXT NOT NULL DEFAULT '',
    FirstName TEXT NOT NULL DEFAULT '',
    LastName TEXT NOT NULL DEFAULT '',
    Company TEXT NOT NULL DEFAULT '',
    AddressExtra TEXT NOT NULL DEFAULT '',
    Street TEXT NOT NULL DEFAULT '',
    PostalCode TEXT NOT NULL DEFAULT '',
    City TEXT NOT NULL DEFAULT '',
    Country TEXT NOT NULL DEFAULT 'Deutschland',
    Email TEXT NOT NULL DEFAULT '',
    Phone TEXT NOT NULL DEFAULT '',
    IsOwner INTEGER NOT NULL DEFAULT 0,
    IsTenant INTEGER NOT NULL DEFAULT 0,
    IsSupplier INTEGER NOT NULL DEFAULT 0,
    MatchText TEXT NOT NULL DEFAULT '',
    Notes TEXT NOT NULL DEFAULT '',
    CreatedAt TEXT NOT NULL
);

CREATE TABLE ContactBankAccounts (
    ID INTEGER PRIMARY KEY,
    ContactID INTEGER NOT NULL REFERENCES Contacts(ID) ON DELETE CASCADE,
    IBAN TEXT NOT NULL,
    Holder TEXT NOT NULL DEFAULT '',
    UNIQUE (ContactID, IBAN)
);
CREATE INDEX ContactBankAccountsIban ON ContactBankAccounts(IBAN);

CREATE TABLE Ownerships (
    ID INTEGER PRIMARY KEY,
    PropertyID INTEGER NOT NULL REFERENCES Properties(ID) ON DELETE CASCADE,
    ContactID INTEGER NOT NULL REFERENCES Contacts(ID) ON DELETE RESTRICT,
    ShareNumerator INTEGER NOT NULL DEFAULT 1,
    ShareDenominator INTEGER NOT NULL DEFAULT 1,
    FromDate TEXT,
    ToDate TEXT,
    Notes TEXT NOT NULL DEFAULT ''
);
CREATE INDEX OwnershipsProperty ON Ownerships(PropertyID);
CREATE INDEX OwnershipsContact ON Ownerships(ContactID);

CREATE TABLE Leases (
    ID INTEGER PRIMARY KEY,
    PropertyID INTEGER NOT NULL REFERENCES Properties(ID) ON DELETE RESTRICT,
    Reference TEXT NOT NULL DEFAULT '',
    StartDate TEXT NOT NULL,
    EndDate TEXT,
    DepositCents INTEGER NOT NULL DEFAULT 0,
    PaymentDay INTEGER NOT NULL DEFAULT 3,
    Notes TEXT NOT NULL DEFAULT '',
    CreatedAt TEXT NOT NULL,
    IsOwnUse INTEGER NOT NULL DEFAULT 0,
    OwnUseKind TEXT NOT NULL DEFAULT 'private'
);
CREATE INDEX LeasesProperty ON Leases(PropertyID);

CREATE TABLE LeaseTenants (
    LeaseID INTEGER NOT NULL REFERENCES Leases(ID) ON DELETE CASCADE,
    ContactID INTEGER NOT NULL REFERENCES Contacts(ID) ON DELETE RESTRICT,
    IsPrimary INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (LeaseID, ContactID)
);
CREATE INDEX LeaseTenantsContact ON LeaseTenants(ContactID);

CREATE TABLE LeaseTerms (
    ID INTEGER PRIMARY KEY,
    LeaseID INTEGER NOT NULL REFERENCES Leases(ID) ON DELETE CASCADE,
    ValidFrom TEXT NOT NULL,
    ColdRentCents INTEGER NOT NULL DEFAULT 0,
    OperatingAdvanceCents INTEGER NOT NULL DEFAULT 0,
    HeatingAdvanceCents INTEGER NOT NULL DEFAULT 0,
    OtherCents INTEGER NOT NULL DEFAULT 0,
    Persons INTEGER NOT NULL DEFAULT 1,
    Notes TEXT NOT NULL DEFAULT '',
    DocumentID INTEGER REFERENCES Documents(ID) ON DELETE SET NULL,
    UNIQUE (LeaseID, ValidFrom)
);

CREATE TABLE BankAccounts (
    ID INTEGER PRIMARY KEY,
    Name TEXT NOT NULL,
    IBAN TEXT NOT NULL DEFAULT '',
    BIC TEXT NOT NULL DEFAULT '',
    BankName TEXT NOT NULL DEFAULT '',
    Holder TEXT NOT NULL DEFAULT '',
    AccountType TEXT NOT NULL DEFAULT 'Giro',
    OpeningBalanceCents INTEGER NOT NULL DEFAULT 0,
    OpeningDate TEXT,
    Notes TEXT NOT NULL DEFAULT '',
    IsActive INTEGER NOT NULL DEFAULT 1,
    CreatedAt TEXT NOT NULL
);

CREATE TABLE BankAccountLinks (
    BankAccountID INTEGER NOT NULL REFERENCES BankAccounts(ID) ON DELETE CASCADE,
    EntityType TEXT NOT NULL,
    EntityID INTEGER NOT NULL,
    PRIMARY KEY (BankAccountID, EntityType, EntityID)
);
CREATE INDEX BankAccountLinksEntity ON BankAccountLinks(EntityType, EntityID);

CREATE TABLE Imports (
    ID INTEGER PRIMARY KEY,
    BankAccountID INTEGER NOT NULL REFERENCES BankAccounts(ID) ON DELETE CASCADE,
    FileName TEXT NOT NULL DEFAULT '',
    Format TEXT NOT NULL DEFAULT '',
    ImportedAt TEXT NOT NULL,
    ImportedBy TEXT NOT NULL DEFAULT '',
    RowCount INTEGER NOT NULL DEFAULT 0,
    DuplicateCount INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE BankTransactions (
    ID INTEGER PRIMARY KEY,
    BankAccountID INTEGER NOT NULL REFERENCES BankAccounts(ID) ON DELETE RESTRICT,
    ImportID INTEGER REFERENCES Imports(ID) ON DELETE SET NULL,
    BookingDate TEXT NOT NULL,
    ValueDate TEXT,
    AmountCents INTEGER NOT NULL,
    CounterpartyName TEXT NOT NULL DEFAULT '',
    CounterpartyIBAN TEXT NOT NULL DEFAULT '',
    Purpose TEXT NOT NULL DEFAULT '',
    EndToEndID TEXT NOT NULL DEFAULT '',
    MandateRef TEXT NOT NULL DEFAULT '',
    CreditorID TEXT NOT NULL DEFAULT '',
    BankRef TEXT NOT NULL DEFAULT '',
    DedupKey TEXT NOT NULL UNIQUE,
    Status TEXT NOT NULL DEFAULT 'open' CHECK (Status IN ('open', 'booked', 'ignored')),
    Notes TEXT NOT NULL DEFAULT '',
    CreatedAt TEXT NOT NULL
);
CREATE INDEX BankTransactionsDate ON BankTransactions(BookingDate);
CREATE INDEX BankTransactionsAccount ON BankTransactions(BankAccountID, BookingDate);
CREATE INDEX BankTransactionsIban ON BankTransactions(CounterpartyIBAN);

CREATE TABLE CostTypes (
    ID INTEGER PRIMARY KEY,
    Code TEXT NOT NULL UNIQUE,
    Name TEXT NOT NULL,
    Kind TEXT NOT NULL CHECK (Kind IN ('income', 'expense', 'neutral')),
    CostGroup TEXT NOT NULL DEFAULT 'other',
    IsAllocatable INTEGER NOT NULL DEFAULT 0,
    AllocationKey TEXT NOT NULL DEFAULT 'living_area',
    MeterType TEXT NOT NULL DEFAULT '',
    BetrKVNo INTEGER,
    Keywords TEXT NOT NULL DEFAULT '',
    SortOrder INTEGER NOT NULL DEFAULT 0,
    IsActive INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE PropertyCostKeys (
    PropertyID INTEGER NOT NULL REFERENCES Properties(ID) ON DELETE CASCADE,
    CostTypeID INTEGER NOT NULL REFERENCES CostTypes(ID) ON DELETE CASCADE,
    AllocationKey TEXT NOT NULL,
    MeterType TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (PropertyID, CostTypeID)
);

CREATE TABLE PropertyCostExclusions (
    PropertyID INTEGER NOT NULL REFERENCES Properties(ID) ON DELETE CASCADE,
    CostTypeID INTEGER NOT NULL REFERENCES CostTypes(ID) ON DELETE CASCADE,
    PRIMARY KEY (PropertyID, CostTypeID)
);

CREATE TABLE Bookings (
    ID INTEGER PRIMARY KEY,
    TransactionID INTEGER REFERENCES BankTransactions(ID) ON DELETE CASCADE,
    BookingDate TEXT NOT NULL,
    AmountCents INTEGER NOT NULL,
    CostTypeID INTEGER NOT NULL REFERENCES CostTypes(ID) ON DELETE RESTRICT,
    PropertyID INTEGER REFERENCES Properties(ID) ON DELETE RESTRICT,
    LeaseID INTEGER REFERENCES Leases(ID) ON DELETE RESTRICT,
    NoLease INTEGER NOT NULL DEFAULT 0,
    ContactID INTEGER REFERENCES Contacts(ID) ON DELETE SET NULL,
    Text TEXT NOT NULL DEFAULT '',
    PeriodFrom TEXT,
    PeriodTo TEXT,
    LaborCents INTEGER NOT NULL DEFAULT 0,
    VatCents INTEGER NOT NULL DEFAULT 0,
    Source TEXT NOT NULL DEFAULT 'manual',
    CreatedAt TEXT NOT NULL,
    CreatedBy TEXT NOT NULL DEFAULT ''
);
CREATE INDEX BookingsTransaction ON Bookings(TransactionID);
CREATE INDEX BookingsProperty ON Bookings(PropertyID, PeriodFrom);
CREATE INDEX BookingsLease ON Bookings(LeaseID, PeriodFrom);
CREATE INDEX BookingsCostType ON Bookings(CostTypeID);

CREATE TABLE BookingRules (
    ID INTEGER PRIMARY KEY,
    Name TEXT NOT NULL DEFAULT '',
    MatchIBAN TEXT NOT NULL DEFAULT '',
    MatchName TEXT NOT NULL DEFAULT '',
    MatchPurpose TEXT NOT NULL DEFAULT '',
    Direction TEXT NOT NULL DEFAULT 'any' CHECK (Direction IN ('in', 'out', 'any')),
    CostTypeID INTEGER NOT NULL REFERENCES CostTypes(ID) ON DELETE CASCADE,
    PropertyID INTEGER REFERENCES Properties(ID) ON DELETE CASCADE,
    LeaseID INTEGER REFERENCES Leases(ID) ON DELETE CASCADE,
    ContactID INTEGER REFERENCES Contacts(ID) ON DELETE SET NULL,
    HitCount INTEGER NOT NULL DEFAULT 0,
    IsLearned INTEGER NOT NULL DEFAULT 0,
    IsActive INTEGER NOT NULL DEFAULT 1,
    CreatedAt TEXT NOT NULL
);

CREATE TABLE Documents (
    ID INTEGER PRIMARY KEY,
    DocumentTypes TEXT NOT NULL DEFAULT 'other',
    CostBearer TEXT NOT NULL DEFAULT '',
    DocumentDate TEXT NOT NULL,
    FileName TEXT NOT NULL DEFAULT '',
    OriginalName TEXT NOT NULL DEFAULT '',
    MimeType TEXT NOT NULL DEFAULT '',
    SizeBytes INTEGER NOT NULL DEFAULT 0,
    Sha256 TEXT NOT NULL DEFAULT '',
    Description TEXT NOT NULL DEFAULT '',
    AmountCents INTEGER,
    InvoiceNumber TEXT NOT NULL DEFAULT '',
    CounterpartyName TEXT NOT NULL DEFAULT '',
    CounterpartyIBAN TEXT NOT NULL DEFAULT '',
    ContactID INTEGER REFERENCES Contacts(ID) ON DELETE SET NULL,
    CostTypeID INTEGER REFERENCES CostTypes(ID) ON DELETE SET NULL,
    PropertyID INTEGER REFERENCES Properties(ID) ON DELETE SET NULL,
    PeriodFrom TEXT,
    PeriodTo TEXT,
    LaborCents INTEGER NOT NULL DEFAULT 0,
    VatCents INTEGER NOT NULL DEFAULT 0,
    Status TEXT NOT NULL DEFAULT 'new' CHECK (Status IN ('new', 'read', 'confirmed')),
    ReadAt TEXT,
    ReadBy TEXT NOT NULL DEFAULT '',
    Reading TEXT NOT NULL DEFAULT '',
    UploadedAt TEXT NOT NULL,
    UploadedBy TEXT NOT NULL DEFAULT '',
    IsFiledOnly INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX DocumentsDate ON Documents(DocumentDate);
CREATE INDEX DocumentsSha ON Documents(Sha256);

CREATE TABLE DocumentTexts (
    DocumentID INTEGER PRIMARY KEY REFERENCES Documents(ID) ON DELETE CASCADE,
    Text TEXT NOT NULL
);

CREATE TABLE DocumentLinks (
    DocumentID INTEGER NOT NULL REFERENCES Documents(ID) ON DELETE CASCADE,
    EntityType TEXT NOT NULL,
    EntityID INTEGER NOT NULL,
    PRIMARY KEY (DocumentID, EntityType, EntityID)
);
CREATE INDEX DocumentLinksEntity ON DocumentLinks(EntityType, EntityID);

CREATE TABLE Pictures (
    ID INTEGER PRIMARY KEY,
    PictureType TEXT NOT NULL DEFAULT 'other',
    PictureDate TEXT NOT NULL,
    FileName TEXT NOT NULL DEFAULT '',
    OriginalName TEXT NOT NULL DEFAULT '',
    MimeType TEXT NOT NULL DEFAULT '',
    SizeBytes INTEGER NOT NULL DEFAULT 0,
    Sha256 TEXT NOT NULL DEFAULT '',
    Width INTEGER,
    Height INTEGER,
    Description TEXT NOT NULL DEFAULT '',
    UploadedAt TEXT NOT NULL,
    UploadedBy TEXT NOT NULL DEFAULT ''
);

CREATE TABLE PictureLinks (
    PictureID INTEGER NOT NULL REFERENCES Pictures(ID) ON DELETE CASCADE,
    EntityType TEXT NOT NULL,
    EntityID INTEGER NOT NULL,
    PRIMARY KEY (PictureID, EntityType, EntityID)
);
CREATE INDEX PictureLinksEntity ON PictureLinks(EntityType, EntityID);

CREATE TABLE Meters (
    ID INTEGER PRIMARY KEY,
    PropertyID INTEGER NOT NULL REFERENCES Properties(ID) ON DELETE CASCADE,
    MeterType TEXT NOT NULL,
    Number TEXT NOT NULL DEFAULT '',
    Notes TEXT NOT NULL DEFAULT '',
    IsActive INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX MetersProperty ON Meters(PropertyID);

CREATE TABLE MeterReadings (
    ID INTEGER PRIMARY KEY,
    MeterID INTEGER NOT NULL REFERENCES Meters(ID) ON DELETE CASCADE,
    ReadingDate TEXT NOT NULL,
    Value REAL NOT NULL,
    Notes TEXT NOT NULL DEFAULT '',
    UNIQUE (MeterID, ReadingDate)
);

CREATE TABLE Settlements (
    ID INTEGER PRIMARY KEY,
    Kind TEXT NOT NULL DEFAULT 'operating',
    PropertyID INTEGER NOT NULL REFERENCES Properties(ID) ON DELETE RESTRICT,
    PeriodFrom TEXT NOT NULL,
    PeriodTo TEXT NOT NULL,
    Title TEXT NOT NULL DEFAULT '',
    Status TEXT NOT NULL DEFAULT 'draft' CHECK (Status IN ('draft', 'final')),
    AdvanceMode TEXT NOT NULL DEFAULT 'paid' CHECK (AdvanceMode IN ('paid', 'agreed')),
    Notes TEXT NOT NULL DEFAULT '',
    Snapshot TEXT NOT NULL DEFAULT '',
    CreatedAt TEXT NOT NULL,
    FinalizedAt TEXT,
    NewAdvanceFrom TEXT
);

CREATE TABLE SettlementItems (
    ID INTEGER PRIMARY KEY,
    SettlementID INTEGER NOT NULL REFERENCES Settlements(ID) ON DELETE CASCADE,
    CostTypeID INTEGER NOT NULL REFERENCES CostTypes(ID) ON DELETE RESTRICT,
    UnitID INTEGER REFERENCES Properties(ID) ON DELETE RESTRICT,
    Label TEXT NOT NULL DEFAULT '',
    AmountCents INTEGER NOT NULL DEFAULT 0,
    BookedCents INTEGER NOT NULL DEFAULT 0,
    AllocationKey TEXT NOT NULL DEFAULT 'living_area',
    MeterType TEXT NOT NULL DEFAULT '',
    LaborCents INTEGER NOT NULL DEFAULT 0,
    IsIncluded INTEGER NOT NULL DEFAULT 1,
    IsManual INTEGER NOT NULL DEFAULT 0,
    SortOrder INTEGER NOT NULL DEFAULT 0,
    DocumentID INTEGER REFERENCES Documents(ID) ON DELETE SET NULL,
    SourceTotalCents INTEGER,
    SourceKey TEXT NOT NULL DEFAULT ''
);
CREATE INDEX SettlementItemsSettlement ON SettlementItems(SettlementID);

CREATE TABLE SettlementAdvances (
    SettlementID INTEGER NOT NULL REFERENCES Settlements(ID) ON DELETE CASCADE,
    LeaseID INTEGER NOT NULL REFERENCES Leases(ID) ON DELETE CASCADE,
    OperatingAdvanceCents INTEGER,
    HeatingAdvanceCents INTEGER,
    PRIMARY KEY (SettlementID, LeaseID)
);

CREATE TABLE SettlementResults (
    ID INTEGER PRIMARY KEY,
    SettlementID INTEGER NOT NULL REFERENCES Settlements(ID) ON DELETE CASCADE,
    UnitID INTEGER NOT NULL REFERENCES Properties(ID) ON DELETE RESTRICT,
    LeaseID INTEGER REFERENCES Leases(ID) ON DELETE RESTRICT,
    DocumentID INTEGER REFERENCES Documents(ID) ON DELETE SET NULL,
    OccupiedFrom TEXT NOT NULL,
    OccupiedTo TEXT NOT NULL,
    Days INTEGER NOT NULL DEFAULT 0,
    CostCents INTEGER NOT NULL DEFAULT 0,
    AdvanceCents INTEGER NOT NULL DEFAULT 0,
    BalanceCents INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX SettlementResultsSettlement ON SettlementResults(SettlementID);

CREATE TABLE ChangeLog (
    ID INTEGER PRIMARY KEY,
    ChangedAt TEXT NOT NULL,
    UserName TEXT NOT NULL DEFAULT '',
    Action TEXT NOT NULL,
    Entity TEXT NOT NULL,
    EntityID INTEGER,
    Details TEXT NOT NULL DEFAULT ''
);
"""

#: ``{SCHEMA_VERSION: SQL}`` - what turns a database of the schema version before into this one.
MIGRATIONS = {
    # 0.2: own use as an occupancy, units that take no part in a cost type, items taken from a statement
    2: """
ALTER TABLE Leases ADD COLUMN IsOwnUse INTEGER NOT NULL DEFAULT 0;
CREATE TABLE PropertyCostExclusions (
    PropertyID INTEGER NOT NULL REFERENCES Properties(ID) ON DELETE CASCADE,
    CostTypeID INTEGER NOT NULL REFERENCES CostTypes(ID) ON DELETE CASCADE,
    PRIMARY KEY (PropertyID, CostTypeID)
);
ALTER TABLE SettlementItems ADD COLUMN DocumentID INTEGER REFERENCES Documents(ID) ON DELETE SET NULL;
ALTER TABLE SettlementItems ADD COLUMN SourceTotalCents INTEGER;
ALTER TABLE SettlementItems ADD COLUMN SourceKey TEXT NOT NULL DEFAULT '';
""",
    # 0.3: a rent is booked in one line. The cost type for it comes before the others of its group; the plain
    # word "miete" moves to it, unless the user has changed the keywords of the cold rent. No booking is touched.
    3: """
INSERT INTO CostTypes (Code, Name, Kind, CostGroup, IsAllocatable, AllocationKey, MeterType, Keywords, SortOrder)
SELECT 'MIETE', 'Miete', 'income', 'rent', 0, 'direct', '', 'miete,warmmiete,gesamtmiete,mietzahlung',
       COALESCE((SELECT MIN(SortOrder) FROM CostTypes), 10) - 5
WHERE NOT EXISTS (SELECT 1 FROM CostTypes WHERE Code = 'MIETE');
UPDATE CostTypes SET Keywords = 'kaltmiete,grundmiete,nettomiete'
WHERE Code = 'KALTMIETE' AND Keywords = 'miete,kaltmiete,grundmiete';
""",
    # 0.4: a tenancy agreement leads to its lease; one the user only wants to keep is marked so. Those confirmed
    # before were never asked about and wait for their lease until the user decides.
    4: """
ALTER TABLE Documents ADD COLUMN IsFiledOnly INTEGER NOT NULL DEFAULT 0;
""",
    # 0.5: what a document is good for follows from its types. "BaseType" said it a second time and could contradict them.
    # What the user had made a bill by hand stays one. No amount, link or file is touched.
    5: """
UPDATE Documents SET DocumentTypes = 'invoice' WHERE BaseType = 'voucher' AND DocumentTypes IN ('', 'other');
UPDATE Documents SET DocumentTypes = 'invoice,' || DocumentTypes WHERE BaseType = 'voucher' AND NOT EXISTS (
SELECT 1 FROM (SELECT 'invoice' AS Code UNION SELECT 'notice' UNION SELECT 'water' UNION SELECT 'energy' UNION SELECT 'heating'
UNION SELECT 'insurance' UNION SELECT 'weg_statement' UNION SELECT 'operating_statement' UNION SELECT 'budget' UNION SELECT 'lease') k
WHERE instr(',' || Documents.DocumentTypes || ',', ',' || k.Code || ',') > 0);
ALTER TABLE Documents DROP COLUMN BaseType;
""",
    # 0.6: a rent knows the paper it came with - a statement that raised the advance, a letter that raised the rent
    6: """
ALTER TABLE LeaseTerms ADD COLUMN DocumentID INTEGER REFERENCES Documents(ID) ON DELETE SET NULL;
""",
    # 0.7: who uses what is not let (the owner or his firm), and the tax a cost contains, for the share of the firm.
    # Own use entered before was "the owner lives here himself": private.
    7: """
ALTER TABLE Leases ADD COLUMN OwnUseKind TEXT NOT NULL DEFAULT 'private';
ALTER TABLE Bookings ADD COLUMN VatCents INTEGER NOT NULL DEFAULT 0;
ALTER TABLE Documents ADD COLUMN VatCents INTEGER NOT NULL DEFAULT 0;
""",
    # 0.8: the letters of a statement name a new advance: from which day on, and for which leases. No amount means the one
    # that follows from the costs. No statement and no rent there is so far is touched.
    8: """
ALTER TABLE Settlements ADD COLUMN NewAdvanceFrom TEXT;
CREATE TABLE SettlementAdvances (
    SettlementID INTEGER NOT NULL REFERENCES Settlements(ID) ON DELETE CASCADE,
    LeaseID INTEGER NOT NULL REFERENCES Leases(ID) ON DELETE CASCADE,
    OperatingAdvanceCents INTEGER,
    HeatingAdvanceCents INTEGER,
    PRIMARY KEY (SettlementID, LeaseID)
);
""",
    # 0.9: the app finds the lease of a rent itself. A user who says there is none is not asked again. Bookings made before
    # were never asked about; the page of a lease shows those that are missing in its account. None of them is touched.
    9: """
ALTER TABLE Bookings ADD COLUMN NoLease INTEGER NOT NULL DEFAULT 0;
""",
}

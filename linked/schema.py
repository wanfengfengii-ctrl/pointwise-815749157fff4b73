LINKED_SCHEMA = '''
CREATE TABLE IF NOT EXISTS linked_claims (
    link_id TEXT PRIMARY KEY,
    booth_shift_id TEXT NOT NULL,
    item_ids TEXT NOT NULL,
    policy TEXT NOT NULL CHECK (policy IN ('named', 'at_pickup')),
    a_claim_id TEXT NOT NULL,
    b_claim_id TEXT NOT NULL,
    a_answers TEXT NOT NULL,
    b_answers TEXT NOT NULL,
    a_ticket_id TEXT NOT NULL UNIQUE,
    a_ticket TEXT NOT NULL,
    b_credential TEXT NOT NULL UNIQUE,
    a_choices TEXT NOT NULL,
    a_paths TEXT NOT NULL,
    b_paths TEXT NOT NULL,
    b_by_a TEXT NOT NULL,
    b_eligible TEXT NOT NULL,
    a_return_id TEXT UNIQUE,
    a_item_id TEXT,
    a_receipt TEXT,
    a_confirmed INTEGER NOT NULL DEFAULT 0 CHECK (a_confirmed IN (0, 1)),
    b_return_id TEXT UNIQUE,
    b_item_id TEXT,
    b_shift_id TEXT,
    b_receipt TEXT,
    complete INTEGER NOT NULL DEFAULT 0 CHECK (complete IN (0, 1)),
    CHECK ((a_return_id IS NULL) = (a_receipt IS NULL)),
    CHECK ((b_return_id IS NULL) = (b_receipt IS NULL)),
    CHECK (a_confirmed = 0 OR a_return_id IS NOT NULL)
);
CREATE TABLE IF NOT EXISTS linked_members (
    link_id TEXT NOT NULL REFERENCES linked_claims(link_id),
    item_id TEXT NOT NULL REFERENCES items(item_id),
    a_path TEXT,
    b_path TEXT,
    PRIMARY KEY (link_id, item_id)
);
CREATE INDEX IF NOT EXISTS linked_members_item ON linked_members(item_id);
CREATE TABLE IF NOT EXISTS linked_credentials (
    token TEXT PRIMARY KEY,
    link_id TEXT NOT NULL REFERENCES linked_claims(link_id),
    role TEXT NOT NULL CHECK (role IN ('a', 'b'))
);
'''

DELIVERY_LINK_COLUMNS = (
    ('link_id', 'TEXT'),
    ('role', 'TEXT'),
    ('receipt_id', 'TEXT'),
)


def migrate_desk(db):
    existing = {row['name'] for row in db.execute('PRAGMA table_info(deliveries)')}
    for name, kind in DELIVERY_LINK_COLUMNS:
        if name not in existing:
            db.execute(f'ALTER TABLE deliveries ADD COLUMN {name} {kind}')
    db.executescript(LINKED_SCHEMA)

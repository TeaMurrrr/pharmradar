CREATE TABLE cards (
 id INTEGER PRIMARY KEY,
 kind TEXT NOT NULL CHECK(kind IN ('drug','disease')),
 UNIQUE(id,kind)
);
-- Основное имя и алиасы используют один ключ поиска внутри типа карточки.
CREATE TABLE card_names (
 card_id INTEGER NOT NULL,
 kind TEXT NOT NULL,
 spelling TEXT NOT NULL,
 normalized TEXT NOT NULL,
 preferred INTEGER NOT NULL CHECK(preferred IN (0,1)),
 PRIMARY KEY(kind,normalized),
 FOREIGN KEY(card_id,kind) REFERENCES cards(id,kind)
);
CREATE UNIQUE INDEX card_primary_name ON card_names(card_id) WHERE preferred=1;
CREATE INDEX card_names_by_card ON card_names(card_id);

CREATE TABLE event_cards (
 version_id INTEGER NOT NULL REFERENCES versions(id),
 card_id INTEGER NOT NULL REFERENCES cards(id),
 role TEXT NOT NULL CHECK(role IN ('listed','intervention','condition')),
 PRIMARY KEY(version_id,card_id,role)
);
CREATE INDEX card_events ON event_cards(card_id,version_id);

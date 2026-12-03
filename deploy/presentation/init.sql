CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA presentation;
CREATE TABLE presentation.installation (
    id boolean PRIMARY KEY CHECK (id),
    knowledge_seeded boolean NOT NULL DEFAULT false,
    examples_seeded boolean NOT NULL DEFAULT false
);
INSERT INTO presentation.installation (id) VALUES (true);

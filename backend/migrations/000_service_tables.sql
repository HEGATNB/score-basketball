BEGIN;

CREATE TABLE IF NOT EXISTS predictions (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id),
    team1_id INTEGER,
    team2_id INTEGER,
    probability_team1 FLOAT,
    probability_team2 FLOAT,
    expected_score_team1 INTEGER,
    expected_score_team2 INTEGER,
    confidence FLOAT,
    model_version VARCHAR(50),
    features JSONB,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id SERIAL PRIMARY KEY,
    user_id INTEGER,
    action VARCHAR(50),
    entity VARCHAR(50),
    entity_id INTEGER,
    details TEXT,
    ip_address VARCHAR(45),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS backups (
    id SERIAL PRIMARY KEY,
    filename VARCHAR(255) NOT NULL,
    size INTEGER,
    type VARCHAR(50) DEFAULT 'manual',
    status VARCHAR(50) DEFAULT 'completed',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS model_metrics (
    id SERIAL PRIMARY KEY,
    model_version VARCHAR(50) NOT NULL,
    training_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    training_games_count INTEGER,
    accuracy FLOAT,
    loss FLOAT,
    validation_accuracy FLOAT,
    validation_loss FLOAT,
    features_count INTEGER,
    training_duration_seconds FLOAT,
    status VARCHAR(20) DEFAULT 'completed',
    error_message TEXT,
    metadata JSONB
);

COMMIT;

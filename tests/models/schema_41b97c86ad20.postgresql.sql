-- The schema `flask create-schema` builds at revision 41b97c86ad20, the
-- identity revision's parent: the DDL SQLAlchemy's create_all emits for
-- PostgreSQL from the models at 9dcea59. Upgraded through the chain by
-- tests/models/test_rekey_to_workspace_schema.py.

CREATE TABLE users (
	id SERIAL NOT NULL,
	spotify_id VARCHAR(255) NOT NULL,
	display_name VARCHAR(255),
	email VARCHAR(255),
	profile_image_url VARCHAR(1024),
	encrypted_refresh_token TEXT,
	last_login_at TIMESTAMP WITH TIME ZONE,
	login_count INTEGER NOT NULL,
	is_active BOOLEAN NOT NULL,
	country VARCHAR(10),
	spotify_product VARCHAR(50),
	spotify_uri VARCHAR(255),
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id)
);

CREATE UNIQUE INDEX ix_users_spotify_id ON users (spotify_id);

CREATE TABLE scraped_playlist_cache (
	id SERIAL NOT NULL,
	playlist_id VARCHAR(255) NOT NULL,
	track_uris_json TEXT NOT NULL,
	track_count INTEGER DEFAULT 0 NOT NULL,
	scraped_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	scrape_pathway VARCHAR(50),
	expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_scrape_cache_playlist_id UNIQUE (playlist_id)
);

CREATE INDEX ix_scrape_cache_playlist_expires ON scraped_playlist_cache (playlist_id, expires_at);

CREATE INDEX ix_scrape_cache_playlist_id ON scraped_playlist_cache (playlist_id);

CREATE TABLE user_settings (
	id SERIAL NOT NULL,
	user_id INTEGER NOT NULL,
	default_algorithm VARCHAR(64),
	default_algorithm_params JSON,
	theme VARCHAR(10) NOT NULL,
	notifications_enabled BOOLEAN NOT NULL,
	auto_snapshot_enabled BOOLEAN NOT NULL,
	max_snapshots_per_playlist INTEGER NOT NULL,
	dashboard_show_recent_activity BOOLEAN NOT NULL,
	extra JSON,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT ck_user_settings_theme CHECK (theme IN ('light', 'dark', 'system')),
	CONSTRAINT ck_user_settings_max_snapshots CHECK (max_snapshots_per_playlist >= 1 AND max_snapshots_per_playlist <= 50),
	FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE UNIQUE INDEX ix_user_settings_user_id ON user_settings (user_id);

CREATE TABLE workshop_sessions (
	id SERIAL NOT NULL,
	user_id INTEGER NOT NULL,
	playlist_id VARCHAR(255) NOT NULL,
	session_name VARCHAR(255) NOT NULL,
	track_uris_json TEXT NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE INDEX ix_workshop_sessions_playlist_id ON workshop_sessions (playlist_id);

CREATE INDEX ix_workshop_user_playlist ON workshop_sessions (user_id, playlist_id);

CREATE INDEX ix_workshop_sessions_user_id ON workshop_sessions (user_id);

CREATE TABLE upstream_sources (
	id SERIAL NOT NULL,
	user_id INTEGER NOT NULL,
	target_playlist_id VARCHAR(255) NOT NULL,
	source_playlist_id VARCHAR(255),
	source_url VARCHAR(1024),
	source_type VARCHAR(20) NOT NULL,
	source_name VARCHAR(255),
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	last_track_count INTEGER,
	search_query VARCHAR(500),
	last_resolved_at TIMESTAMP WITH TIME ZONE,
	last_resolve_pathway VARCHAR(30),
	last_resolve_status VARCHAR(20),
	raid_count INTEGER DEFAULT 5 NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT ck_upstream_source_type CHECK (source_type IN ('own', 'external', 'search_query')),
	CONSTRAINT ck_upstream_raid_count_range CHECK (raid_count >= 1 AND raid_count <= 100),
	FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE INDEX ix_upstream_sources_user_id ON upstream_sources (user_id);

CREATE INDEX ix_upstream_user_target ON upstream_sources (user_id, target_playlist_id);

CREATE INDEX ix_upstream_sources_target_playlist_id ON upstream_sources (target_playlist_id);

CREATE TABLE schedules (
	id SERIAL NOT NULL,
	user_id INTEGER NOT NULL,
	job_type VARCHAR(20) NOT NULL,
	target_playlist_id VARCHAR(255) NOT NULL,
	target_playlist_name VARCHAR(255),
	source_playlist_ids JSON,
	algorithm_name VARCHAR(64),
	algorithm_params JSON,
	schedule_type VARCHAR(10) NOT NULL,
	schedule_value VARCHAR(100) NOT NULL,
	advanced_cron BOOLEAN,
	is_enabled BOOLEAN NOT NULL,
	definition_changed_at TIMESTAMP WITH TIME ZONE,
	last_run_at TIMESTAMP WITH TIME ZONE,
	last_status VARCHAR(20),
	last_error TEXT,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	recovery_start_at TIMESTAMP WITH TIME ZONE,
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
	timezone VARCHAR(128),
	PRIMARY KEY (id),
	CONSTRAINT ck_schedules_job_type CHECK (job_type IN ('raid', 'shuffle', 'raid_and_shuffle', 'raid_and_drip', 'rotate', 'drip')),
	CONSTRAINT ck_schedules_schedule_type CHECK (schedule_type IN ('interval', 'cron')),
	FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE INDEX ix_schedules_is_enabled ON schedules (is_enabled);

CREATE INDEX ix_schedules_user_id ON schedules (user_id);

CREATE INDEX ix_schedules_user_target_type ON schedules (user_id, target_playlist_id, job_type);

CREATE INDEX ix_schedules_target_playlist_id ON schedules (target_playlist_id);

CREATE TABLE routine_activation_receipts (
	id SERIAL NOT NULL,
	user_id INTEGER NOT NULL,
	request_key VARCHAR(128) NOT NULL,
	payload_hash VARCHAR(64) NOT NULL,
	accepted_at TIMESTAMP WITH TIME ZONE NOT NULL,
	schedule_id INTEGER NOT NULL,
	schedule_created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_routine_receipt_user_key UNIQUE (user_id, request_key),
	FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE INDEX ix_routine_receipts_accepted_at ON routine_activation_receipts (accepted_at);

CREATE TABLE login_history (
	id SERIAL NOT NULL,
	user_id INTEGER NOT NULL,
	logged_in_at TIMESTAMP WITH TIME ZONE NOT NULL,
	logged_out_at TIMESTAMP WITH TIME ZONE,
	ip_address VARCHAR(45),
	user_agent VARCHAR(512),
	session_id VARCHAR(255),
	login_type VARCHAR(20) NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT ck_login_history_type CHECK (login_type IN ('oauth_initial', 'oauth_refresh', 'session_resume')),
	FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE INDEX ix_login_history_logged_in_at ON login_history (logged_in_at);

CREATE INDEX ix_login_history_user_id ON login_history (user_id);

CREATE TABLE activity_log (
	id SERIAL NOT NULL,
	user_id INTEGER NOT NULL,
	activity_type VARCHAR(50) NOT NULL,
	description VARCHAR(500) NOT NULL,
	playlist_id VARCHAR(255),
	playlist_name VARCHAR(255),
	metadata_json JSON,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE INDEX ix_activity_log_created_at ON activity_log (created_at);

CREATE INDEX ix_activity_user_created ON activity_log (user_id, created_at);

CREATE INDEX ix_activity_log_activity_type ON activity_log (activity_type);

CREATE INDEX ix_activity_log_user_id ON activity_log (user_id);

CREATE TABLE playlist_pairs (
	id SERIAL NOT NULL,
	user_id INTEGER NOT NULL,
	production_playlist_id VARCHAR(255) NOT NULL,
	production_playlist_name VARCHAR(255),
	archive_playlist_id VARCHAR(255) NOT NULL,
	archive_playlist_name VARCHAR(255),
	auto_archive_on_remove BOOLEAN NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_user_production_playlist UNIQUE (user_id, production_playlist_id),
	FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE INDEX ix_playlist_pairs_user_id ON playlist_pairs (user_id);

CREATE TABLE raid_playlist_links (
	id SERIAL NOT NULL,
	user_id INTEGER NOT NULL,
	target_playlist_id VARCHAR(255) NOT NULL,
	target_playlist_name VARCHAR(255),
	raid_playlist_id VARCHAR(255) NOT NULL,
	raid_playlist_name VARCHAR(255),
	drip_count INTEGER DEFAULT 3 NOT NULL,
	drip_enabled BOOLEAN DEFAULT false NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_raid_link_user_target UNIQUE (user_id, target_playlist_id),
	CONSTRAINT ck_raid_link_drip_count CHECK (drip_count >= 1 AND drip_count <= 50),
	FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE INDEX ix_raid_playlist_links_user_id ON raid_playlist_links (user_id);

CREATE TABLE playlist_preferences (
	id SERIAL NOT NULL,
	user_id INTEGER NOT NULL,
	spotify_playlist_id VARCHAR(255) NOT NULL,
	sort_order INTEGER NOT NULL,
	is_hidden BOOLEAN NOT NULL,
	is_pinned BOOLEAN NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_user_spotify_playlist UNIQUE (user_id, spotify_playlist_id),
	FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE INDEX ix_playlist_preferences_user_id ON playlist_preferences (user_id);

CREATE INDEX ix_playlist_preferences_spotify_playlist_id ON playlist_preferences (spotify_playlist_id);

CREATE TABLE track_locks (
	id SERIAL NOT NULL,
	user_id INTEGER NOT NULL,
	spotify_playlist_id VARCHAR(255) NOT NULL,
	track_uri VARCHAR(255) NOT NULL,
	position INTEGER NOT NULL,
	lock_tier VARCHAR(20) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	expires_at TIMESTAMP WITH TIME ZONE,
	PRIMARY KEY (id),
	CONSTRAINT uq_track_lock_user_playlist_track UNIQUE (user_id, spotify_playlist_id, track_uri),
	FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE INDEX ix_track_locks_user_id ON track_locks (user_id);

CREATE INDEX ix_track_lock_playlist ON track_locks (user_id, spotify_playlist_id);

CREATE TABLE pending_raid_tracks (
	id SERIAL NOT NULL,
	user_id INTEGER NOT NULL,
	target_playlist_id VARCHAR(255) NOT NULL,
	track_uri VARCHAR(255) NOT NULL,
	track_name VARCHAR(500) NOT NULL,
	track_artists VARCHAR(1000),
	track_album VARCHAR(500),
	track_image_url VARCHAR(1024),
	track_duration_ms INTEGER,
	source_playlist_id VARCHAR(255),
	source_name VARCHAR(255),
	status VARCHAR(20) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	resolved_at TIMESTAMP WITH TIME ZONE,
	PRIMARY KEY (id),
	CONSTRAINT uq_pending_raid_track UNIQUE (user_id, target_playlist_id, track_uri),
	CONSTRAINT ck_pending_raid_status CHECK (status IN ('pending', 'promoted', 'dismissed')),
	FOREIGN KEY(user_id) REFERENCES users (id)
);

CREATE INDEX ix_pending_raid_tracks_user_id ON pending_raid_tracks (user_id);

CREATE INDEX ix_pending_raid_user_playlist_status ON pending_raid_tracks (user_id, target_playlist_id, status);

CREATE TABLE deferred_schedule_fires (
	schedule_id INTEGER NOT NULL,
	scheduled_for TIMESTAMP WITH TIME ZONE NOT NULL,
	cadence VARCHAR(64) NOT NULL,
	blocking_operation_id INTEGER NOT NULL,
	PRIMARY KEY (schedule_id, scheduled_for),
	FOREIGN KEY(schedule_id) REFERENCES schedules (id) ON DELETE CASCADE
);

CREATE TABLE job_executions (
	id SERIAL NOT NULL,
	schedule_id INTEGER,
	started_at TIMESTAMP WITH TIME ZONE NOT NULL,
	completed_at TIMESTAMP WITH TIME ZONE,
	status VARCHAR(20) NOT NULL,
	tracks_added INTEGER,
	tracks_total INTEGER,
	error_message TEXT,
	result_json JSON,
	kind VARCHAR(80),
	user_id INTEGER,
	targets JSON,
	payload JSON,
	state VARCHAR(32),
	journal JSON,
	lease_owner VARCHAR(128),
	lease_expires_at TIMESTAMP WITH TIME ZONE,
	heartbeat_at TIMESTAMP WITH TIME ZONE,
	last_claimed_at TIMESTAMP WITH TIME ZONE,
	request_key VARCHAR(128),
	scheduled_for TIMESTAMP WITH TIME ZONE,
	PRIMARY KEY (id),
	FOREIGN KEY(schedule_id) REFERENCES schedules (id)
);

CREATE INDEX ix_job_executions_started_at ON job_executions (started_at);

CREATE INDEX ix_job_executions_blocking_targets ON job_executions USING gin (CAST(targets AS JSONB)) WHERE kind IS NOT NULL AND state IN ('queued', 'running', 'compensating', 'needs_attention');

CREATE UNIQUE INDEX uq_job_executions_schedule_fire ON job_executions (schedule_id, scheduled_for);

CREATE UNIQUE INDEX uq_job_executions_user_request ON job_executions (user_id, request_key);

CREATE INDEX ix_job_executions_schedule_id ON job_executions (schedule_id);

CREATE INDEX ix_job_executions_queue_lease ON job_executions (state, lease_expires_at);

CREATE INDEX ix_job_executions_status ON job_executions (status);

CREATE INDEX ix_job_executions_owner_turn ON job_executions (user_id, last_claimed_at) WHERE last_claimed_at IS NOT NULL;

CREATE TABLE playlist_snapshots (
	id SERIAL NOT NULL,
	user_id INTEGER NOT NULL,
	playlist_id VARCHAR(255) NOT NULL,
	playlist_name VARCHAR(255) NOT NULL,
	track_uris_json TEXT NOT NULL,
	track_count INTEGER NOT NULL,
	snapshot_type VARCHAR(30) NOT NULL,
	trigger_description VARCHAR(500),
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	job_execution_id INTEGER,
	PRIMARY KEY (id),
	CONSTRAINT ck_snapshot_type CHECK (snapshot_type IN ('auto_pre_shuffle', 'auto_pre_raid', 'auto_pre_commit', 'auto_pre_rotate', 'auto_pre_drip', 'manual', 'scheduled_pre_execution')),
	FOREIGN KEY(user_id) REFERENCES users (id),
	CONSTRAINT fk_playlist_snapshots_job_execution_id FOREIGN KEY(job_execution_id) REFERENCES job_executions (id)
);

CREATE INDEX ix_playlist_snapshots_user_id ON playlist_snapshots (user_id);

CREATE INDEX ix_playlist_snapshots_playlist_id ON playlist_snapshots (playlist_id);

CREATE INDEX ix_playlist_snapshots_job_execution_id ON playlist_snapshots (job_execution_id);

CREATE INDEX ix_snapshot_user_playlist_created ON playlist_snapshots (user_id, playlist_id, created_at);

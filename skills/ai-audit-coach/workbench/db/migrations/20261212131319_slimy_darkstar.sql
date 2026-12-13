CREATE TABLE `attempts` (
	`id` integer PRIMARY KEY AUTOINCREMENT NOT NULL,
	`session_id` text NOT NULL,
	`mode` text NOT NULL,
	`selected_pattern_id` text,
	`selected_file` text,
	`selected_line` integer,
	`fix_prompt` text DEFAULT '' NOT NULL,
	`hints_used` integer DEFAULT 0 NOT NULL,
	`is_correct` integer DEFAULT 0 NOT NULL,
	`feedback_json` text NOT NULL,
	`created_at` text DEFAULT (datetime('now')) NOT NULL
);
--> statement-breakpoint
CREATE TABLE `mastery` (
	`pattern_id` text PRIMARY KEY NOT NULL,
	`stage` text DEFAULT 'unseen' NOT NULL,
	`learn_completed` integer DEFAULT 0 NOT NULL,
	`guided_clears` integer DEFAULT 0 NOT NULL,
	`dojo_clears` integer DEFAULT 0 NOT NULL,
	`dojo_misses` integer DEFAULT 0 NOT NULL,
	`total_hints_used` integer DEFAULT 0 NOT NULL,
	`interval_days` integer DEFAULT 0 NOT NULL,
	`next_review_at` text,
	`updated_at` text DEFAULT (datetime('now')) NOT NULL
);
--> statement-breakpoint
CREATE TABLE `patterns` (
	`id` text PRIMARY KEY NOT NULL,
	`level` integer NOT NULL,
	`lens` text NOT NULL,
	`title` text NOT NULL,
	`payload_json` text NOT NULL
);
--> statement-breakpoint
CREATE TABLE `sessions` (
	`id` text PRIMARY KEY NOT NULL,
	`feature_title` text NOT NULL,
	`mode` text NOT NULL,
	`status` text DEFAULT 'active' NOT NULL,
	`unlocked_hint_level` integer DEFAULT 0 NOT NULL,
	`payload_json` text NOT NULL,
	`created_at` text DEFAULT (datetime('now')) NOT NULL,
	`completed_at` text
);

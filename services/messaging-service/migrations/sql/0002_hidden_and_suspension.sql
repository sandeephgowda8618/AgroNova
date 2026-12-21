-- RC-010: "delete for me" (BR-MSG-003) and timed posting/messaging suspensions (BR-COM-006) need storage.
CREATE TABLE message_hidden (
  user_id uuid NOT NULL,
  message_id uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_message_hidden PRIMARY KEY (user_id, message_id),
  CONSTRAINT fk_message_hidden_message_id FOREIGN KEY (message_id) REFERENCES messages (id) ON DELETE CASCADE
);
ALTER TABLE user_directory ADD COLUMN messaging_suspended_until timestamptz;

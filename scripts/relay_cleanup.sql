-- Run periodically in the private preview database, including when no clients poll.
BEGIN;
DELETE FROM bisim_mail_v1 WHERE expires <= extract(epoch FROM now());
DELETE FROM bisim_devices_v1 WHERE expires <= extract(epoch FROM now());
DELETE FROM bisim_inspections_v1 WHERE expires <= extract(epoch FROM now());
COMMIT;

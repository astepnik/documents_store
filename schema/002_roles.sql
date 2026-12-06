-- Grants for the runtime roles. The roles themselves are created by deploy/initdb.sql.
GRANT USAGE ON SCHEMA public TO docstore_ro, docstore_rw;
GRANT SELECT ON sources, scans, files, documents, chunks, stage_control TO docstore_ro;
GRANT SELECT, INSERT, UPDATE, DELETE
  ON sources, scans, files, documents, chunks, stage_control TO docstore_rw;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO docstore_rw;

-- Versioned identity persistence schema. Applied only by explicit migration.
CREATE TABLE occurrence_concept_identity (
 item_id INTEGER PRIMARY KEY REFERENCES assistant_receipt_items(id) ON DELETE CASCADE,
 identity_kind TEXT NOT NULL CHECK(identity_kind='concept'),
 namespace TEXT NOT NULL CHECK(namespace='registry_concept:stage7a'),
 registry_version TEXT NOT NULL CHECK(length(registry_version)>0),
 concept_id TEXT NOT NULL CHECK(length(concept_id)>0),
 identity_ref TEXT NOT NULL CHECK(identity_ref=namespace||':'||registry_version||':'||concept_id),
 alias_id TEXT NOT NULL CHECK(length(alias_id)>0),
 normalization_source TEXT NOT NULL CHECK(normalization_source='alias_match'),
 status TEXT NOT NULL CHECK(status='confirmed'),
 authority_manifest_hash TEXT NOT NULL CHECK(length(authority_manifest_hash)=64),
 registry_hash TEXT NOT NULL CHECK(length(registry_hash)=64),
 review_hash TEXT NOT NULL CHECK(length(review_hash)=64),
 decision_id TEXT NOT NULL CHECK(length(decision_id)>0),
 source_hash TEXT NOT NULL CHECK(length(source_hash)=64),
 evidence_json TEXT NOT NULL CHECK(json_valid(evidence_json)),
 verification_hash TEXT NOT NULL CHECK(length(verification_hash)=64),
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX occurrence_concept_lookup ON occurrence_concept_identity(namespace,registry_version,concept_id,item_id);
CREATE TRIGGER identity_no_update BEFORE UPDATE ON occurrence_concept_identity
 BEGIN SELECT RAISE(ABORT,'identity assertions are immutable; explicit reprocessing required'); END;

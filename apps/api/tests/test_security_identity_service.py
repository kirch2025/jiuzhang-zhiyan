from app.security_identity_service import SecurityIdentitySyncService


def test_security_identity_mapping_requires_valid_codes_and_canonical_master() -> None:
    valid = {"o_code": "839729.BJ", "n_code": "920729.BJ"}

    assert SecurityIdentitySyncService._valid_mapping(valid, {"920729.BJ"})
    assert not SecurityIdentitySyncService._valid_mapping(valid, set())
    assert not SecurityIdentitySyncService._valid_mapping(
        {"o_code": "invalid", "n_code": "920729.BJ"},
        {"920729.BJ"},
    )

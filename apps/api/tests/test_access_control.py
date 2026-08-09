from app.access_control import mutation_authorized


def test_loopback_mutation_is_allowed_in_compatible_local_mode() -> None:
    assert mutation_authorized(
        client_host="127.0.0.1",
        supplied_token=None,
        configured_token=None,
        require_token_on_loopback=False,
    )


def test_remote_mutation_fails_closed_without_operator_token() -> None:
    assert not mutation_authorized(
        client_host="192.168.1.50",
        supplied_token=None,
        configured_token=None,
        require_token_on_loopback=False,
    )


def test_remote_mutation_requires_exact_operator_token() -> None:
    assert mutation_authorized(
        client_host="192.168.1.50",
        supplied_token="correct-token",
        configured_token="correct-token",
        require_token_on_loopback=False,
    )
    assert not mutation_authorized(
        client_host="192.168.1.50",
        supplied_token="wrong-token",
        configured_token="correct-token",
        require_token_on_loopback=False,
    )

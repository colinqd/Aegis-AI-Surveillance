import os
os.environ.setdefault("AEGIS_TOKEN_PEPPER", "test-pepper-with-at-least-32-characters")

from aegis_edge.security import issue_token, token_digest, verify_digest


def test_token_digest_is_not_raw_token():
    token = issue_token()
    digest = token_digest(token)
    assert token not in digest
    assert verify_digest(token, digest)
    assert not verify_digest("different-token", digest)

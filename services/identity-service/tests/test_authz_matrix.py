"""TS-03: every endpoint × role of the AGN-DOC-20 matrix (contracts/authz_matrix.json)."""
from agn_common.testing import TestKeys, check_authz_matrix


def test_every_endpoint_and_role_follows_the_authorization_matrix(client):
    keys = TestKeys()
    client.app.state.token_verifier = keys.verifier()
    check_authz_matrix(client, keys)

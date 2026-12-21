"""TS-03: every endpoint × role of the AGN-DOC-20 matrix (contracts/authz_matrix.json)."""
from agn_common.testing import check_authz_matrix


def test_every_endpoint_and_role_follows_the_authorization_matrix(client, keys):
    check_authz_matrix(client, keys)

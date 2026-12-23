import grpc
import pytest
from agn_common.errors import AgnError
from agn_common.grpc import ServiceClient, ServiceIdentity, grpc_server, load_call_table
from agn_proto.agronova.messaging.v1 import messaging_pb2 as pb
from agn_proto.agronova.messaging.v1 import messaging_pb2_grpc as pbg
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


class Messaging(pbg.MessagingServicer):
    async def HasDealerReplied(self, request, context):
        return pb.HasDealerRepliedResponse(replied=request.dealer_id == "d1")


def identities(*names):
    keys = {n: Ed25519PrivateKey.generate() for n in names}
    pubs = {n: k.public_key() for n, k in keys.items()}
    return {n: ServiceIdentity(n, k, pubs) for n, k in keys.items()}


@pytest.fixture
async def server():
    ids = identities("messaging-service", "dealer-service", "community-service")
    srv = grpc_server(ids["messaging-service"])
    pbg.add_MessagingServicer_to_server(Messaging(), srv)
    port = srv.add_insecure_port("127.0.0.1:0")
    await srv.start()
    yield ids, f"127.0.0.1:{port}"
    await srv.stop(None)


def test_call_table_matches_reference_rows():
    rules = load_call_table()
    assert len(rules) == 19  # AGN-DOC-05 §6.1's 18 rows, plus speech-language-service calling its runtimes (RC-036)
    assert any(r.caller == "dealer-service" and r.callee == "messaging-service" and r.deadline_s == 0.5 for r in rules)


async def test_allowed_call_succeeds(server):
    ids, target = server
    client = ServiceClient(ids["dealer-service"], "messaging-service", target, pbg.MessagingStub)
    resp = await client.call("HasDealerReplied", pb.HasDealerRepliedRequest(farmer_id="f", dealer_id="d1"))
    assert resp.replied is True
    await client.close()


async def test_pair_not_in_call_table_is_denied(server):
    ids, target = server
    with pytest.raises(RuntimeError):  # client refuses locally
        ServiceClient(ids["community-service"], "messaging-service", target, pbg.MessagingStub)
    channel = grpc.aio.insecure_channel(target)  # a hand-rolled call is refused by the server
    stub = pbg.MessagingStub(channel)
    md = [("authorization", f"Bearer {ids['community-service'].token_for('messaging-service')}"),
          ("x-caller-service", "community-service")]
    with pytest.raises(grpc.aio.AioRpcError) as e:
        await stub.HasDealerReplied(pb.HasDealerRepliedRequest(), metadata=md, timeout=2)
    assert e.value.code() == grpc.StatusCode.PERMISSION_DENIED
    await channel.close()


async def test_forged_token_is_denied(server):
    ids, target = server
    forger = ServiceIdentity("dealer-service", Ed25519PrivateKey.generate(), ids["dealer-service"].public_keys)
    client = ServiceClient(forger, "messaging-service", target, pbg.MessagingStub)
    with pytest.raises(AgnError) as e:
        await client.call("HasDealerReplied", pb.HasDealerRepliedRequest())
    assert e.value.code == "PLT_FORBIDDEN"
    await client.close()

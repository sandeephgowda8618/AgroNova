"""agronova.messaging.v1.Messaging servicer: HasDealerReplied for dealer-service (BR-DLR-003, Q-MSG-009)."""
from agn_common.errors import AgnError
from agn_common.grpc import raise_grpc
from agn_proto.agronova.messaging.v1 import messaging_pb2 as pb
from agn_proto.agronova.messaging.v1 import messaging_pb2_grpc as pbg


class MessagingServicer(pbg.MessagingServicer):
    def __init__(self, app) -> None:
        self.app = app

    async def HasDealerReplied(self, request, context):
        try:
            async with self.app.state.sessionmaker() as s:
                replied = await self.app.state.messaging.has_dealer_replied(s, request.farmer_id, request.dealer_id)
        except (ValueError, AgnError):
            await raise_grpc(context, AgnError("PLT_VALIDATION_FAILED"))
            return
        return pb.HasDealerRepliedResponse(replied=replied)

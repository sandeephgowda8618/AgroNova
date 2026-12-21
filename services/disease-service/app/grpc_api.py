"""agronova.disease.v1.Disease servicer: ListDiagnoses and GetDiagnosis for assistant-service tools."""
from agn_common.errors import AgnError
from agn_common.grpc import raise_grpc
from agn_proto.agronova.disease.v1 import disease_pb2 as pb
from agn_proto.agronova.disease.v1 import disease_pb2_grpc as pbg


def _pb(d: dict) -> pb.Diagnosis:
    return pb.Diagnosis(id=d["diagnosis_id"], crop=(d["top_class"] or "").split("__")[0].lower() or (d["crop_hint"] or ""),
                        top_class=d["top_class"] or "", confidence=d["confidence"] or 0.0, outcome=d["status"],
                        created_at=d["created_at"], user_id=d["user_id"], model_version=d["model_version"] or "")


class DiseaseServicer(pbg.DiseaseServicer):
    def __init__(self, app) -> None:
        self.app = app

    async def ListDiagnoses(self, request, context):
        try:
            async with self.app.state.sessionmaker() as s:
                r = await self.app.state.disease.history(s, request.user_id, min(request.limit or 5, 20), None)
        except (AgnError, ValueError):
            await raise_grpc(context, AgnError("PLT_VALIDATION_FAILED"))
            return
        return pb.ListDiagnosesResponse(diagnoses=[_pb(d) for d in r["items"]])

    async def GetDiagnosis(self, request, context):
        try:
            async with self.app.state.sessionmaker() as s:
                d = await self.app.state.disease.get(s, request.diagnosis_id, None, with_guidance=False)
        except AgnError as exc:
            await raise_grpc(context, exc)
            return
        return _pb(d)

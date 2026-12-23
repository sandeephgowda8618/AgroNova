"""agronova.profile.v1.Profile servicer (AGN-DOC-06 §7): GetProfile gives the assistant the farmer's language, district,
state and crops (FR-AST-006); ListExperts finds verified experts for a crop near a district (Q-IDN-008)."""
import uuid

from agn_common.errors import AgnError
from agn_common.grpc import raise_grpc
from agn_proto.agronova.profile.v1 import profile_pb2 as pb
from agn_proto.agronova.profile.v1 import profile_pb2_grpc as pbg
from sqlalchemy import text


class ProfileServicer(pbg.ProfileServicer):
    def __init__(self, app) -> None:
        self.app = app

    async def GetProfile(self, request, context):
        try:
            uuid.UUID(request.user_id)
            async with self.app.state.sessionmaker() as s:
                prof = await self.app.state.profiles.get_own(s, request.user_id)  # cached 10 min, as for REST
        except ValueError:
            await raise_grpc(context, AgnError("PLT_VALIDATION_FAILED", "user_id must be a UUID."))
            return
        except AgnError as exc:
            await raise_grpc(context, exc)
            return
        return pb.ProfileView(user_id=prof["user_id"], display_name=prof["display_name"] or "",
                              language=prof["language"], state_code=prof["state_code"] or "",
                              district_code=prof["district_code"] or "", crops=prof["crop_codes"],
                              expertise=prof["expertise_crop_codes"], roles=prof["roles"],
                              profile_version=prof["version"])

    async def ListExperts(self, request, context):
        """Experts with the crop in their expertise; the requested district first, then the state."""
        limit = max(1, min(request.limit or 10, 50))
        async with self.app.state.sessionmaker() as s:
            rows = await s.execute(text(
                "SELECT p.user_id, p.display_name, p.district_code, "
                "array(SELECT crop_code FROM expert_expertise x WHERE x.user_id = p.user_id ORDER BY 1) AS crops "
                "FROM profiles p LEFT JOIN districts d ON d.code = p.district_code "
                "WHERE 'EXPERT' = ANY(p.roles) AND (:crop = '' OR EXISTS (SELECT 1 FROM expert_expertise e "
                "WHERE e.user_id = p.user_id AND e.crop_code = :crop)) "
                "ORDER BY (p.district_code = :dist) DESC, (d.state_code = :state) DESC, p.user_id LIMIT :n"),
                {"crop": request.crop_id, "dist": request.district_code, "state": request.state_code, "n": limit})
            experts = [pb.Expert(user_id=str(r.user_id), crops=list(r.crops), district_code=r.district_code or "",
                                 display_name=r.display_name or "") for r in rows]
        return pb.ListExpertsResponse(experts=experts)

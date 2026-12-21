"""agronova.knowledge.v1.Knowledge servicer: Search (assistant, disease) and GetDocument (assistant)."""
from agn_common.errors import AgnError
from agn_common.grpc import raise_grpc
from agn_proto.agronova.knowledge.v1 import knowledge_pb2 as pb
from agn_proto.agronova.knowledge.v1 import knowledge_pb2_grpc as pbg


class KnowledgeServicer(pbg.KnowledgeServicer):
    def __init__(self, app) -> None:
        self.app = app

    async def Search(self, request, context):
        f = request.filters
        try:
            async with self.app.state.sessionmaker() as s, s.begin():
                r = await self.app.state.knowledge.search(
                    s, request.query, request.language or "en", request.original_query or None, list(f.crop_ids),
                    f.disease_code or None, request.top_k or 5)
        except AgnError as exc:
            await raise_grpc(context, exc)
            return
        return pb.SearchResponse(index_version=r["index_version"], passages=[
            pb.Passage(chunk_id=p["chunk_id"], document_id=p["document_id"], text=p["text"], title=p["title"],
                       publisher=p["publisher"], section=p["section"], language=p["language"],
                       hybrid_score=p["hybrid_score"], rerank_score=p["rerank_score"], crop_ids=p["crop_ids"])
            for p in r["passages"]])

    async def GetDocument(self, request, context):
        try:
            async with self.app.state.sessionmaker() as s:
                d = await self.app.state.knowledge.get(s, request.document_id)
        except AgnError as exc:
            await raise_grpc(context, exc)
            return
        return pb.Document(document_id=d["document_id"], title=d["title"], publisher=d["publisher"],
                           language=d["language"], source_url=d["source_url"] or "", status=d["status"],
                           crop_ids=d["crop_ids"], published_on=d["publication_date"])

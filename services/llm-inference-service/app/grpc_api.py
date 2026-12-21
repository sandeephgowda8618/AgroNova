"""agronova.llm.v1.LlmInference servicer: Generate (server streaming) and ModelInfo."""
from agn_common.errors import AgnError
from agn_common.grpc import raise_grpc
from agn_proto.agronova.llm.v1 import llm_pb2 as pb
from agn_proto.agronova.llm.v1 import llm_pb2_grpc as pbg

from app.engine import Completion, LlamaEngine


class LlmServicer(pbg.LlmInferenceServicer):
    def __init__(self, engine: LlamaEngine) -> None:
        self.engine = engine

    async def Generate(self, request, context):
        messages = [{"role": m.role, "content": m.content} for m in request.messages]
        try:
            async for item in self.engine.generate(messages, request.max_tokens or 512, request.temperature,
                                                   list(request.stop), request.seed or None):
                if isinstance(item, Completion):
                    yield pb.GenerateChunk(completion=pb.Completion(
                        finish_reason=item.finish_reason, prompt_tokens=item.prompt_tokens,
                        completion_tokens=item.completion_tokens, model_version=item.model_version))
                else:
                    yield pb.GenerateChunk(token=pb.Token(text=item.text, index=item.index))
        except AgnError as exc:
            await raise_grpc(context, exc)

    async def ModelInfo(self, request, context):
        i = self.engine.info
        return pb.ModelInfoResponse(model_id=i.model_id, revision=i.revision, quantization=i.quantization,
                                    context_length=i.context_length)

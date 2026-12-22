"""agronova.speech.v1.Speech servicer: Transcribe, DetectLanguage, Translate, Synthesize."""
from agn_common.errors import AgnError
from agn_common.grpc import raise_grpc
from agn_proto.agronova.speech.v1 import speech_pb2 as pb
from agn_proto.agronova.speech.v1 import speech_pb2_grpc as pbg

from app.service import SpeechService


class SpeechServicer(pbg.SpeechServicer):
    def __init__(self, speech: SpeechService) -> None:
        self.speech = speech

    async def Transcribe(self, request, context):
        try:
            r = await self.speech.transcribe(request.media_id, request.language_hint or None)
        except AgnError as exc:
            await raise_grpc(context, exc)
            return
        return pb.TranscribeResponse(text=r["text"], language=r["language"],
                                     language_probability=r["language_probability"], confidence=r["confidence"],
                                     duration_s=r["duration_s"], model_version=r["model_version"])

    async def DetectLanguage(self, request, context):
        lang, p = self.speech.detect_language(request.text)
        return pb.DetectLanguageResponse(language=lang, probability=p)

    async def Translate(self, request, context):
        try:
            r = await self.speech.translate(request.text, request.source_language, request.target_language,
                                            request.use_glossary)
        except AgnError as exc:
            await raise_grpc(context, exc)
            return
        return pb.TranslateResponse(text=r["text"], pivoted=r["pivoted"], model_version=r["model_version"])

    async def Synthesize(self, request, context):
        try:
            part = request.part if request.HasField("part") else None
            r = await self.speech.synthesize(request.text, request.language, request.voice or None, part)
        except AgnError as exc:
            await raise_grpc(context, exc)
            return
        return pb.SynthesizeResponse(media_id=r["media_id"], duration_s=r["duration_s"], model_version=r["model_version"],
                                     part=r["part"], parts=r["parts"], text=r["text"], audio_url=r.get("audio_url", ""))

from agn_common.config import ServiceSettings


class AssistantSettings(ServiceSettings):
    request_deadline_s: float = 40.0  # AI-backed requests (AGN-DOC-19 §4: 15 s); RC-049: rewrite, search and the 4B model
    service_name: str = "assistant-service"
    grpc_port: int | None = None
    knowledge_grpc_target: str = "knowledge-service:9105"
    llm_grpc_target: str = "llm-inference-service:9106"
    speech_grpc_target: str = "speech-language-service:9107"
    # RC-047: answers in these languages are spoken by FastSpeech2-HS (about 1 s a sentence), so their audio is made
    # as soon as the answer is written, whether it was asked by voice or typed. Other languages (English: Parler-TTS,
    # 12-27 s a sentence) are prepared only for voice questions, which are usually listened to.
    audio_prepare_languages: tuple[str, ...] = ("hi", "kn", "ta", "te")
    # RC-047: the fixed messages (MESSAGES in app.graph) are spoken once after start-up in every language, so Listen
    # on them is a cache hit; prerecord_delay_s lets the speech models load first
    audio_prerecord: bool = True
    audio_prerecord_languages: tuple[str, ...] = ("en", "hi", "kn", "ta", "te")
    prerecord_delay_s: float = 60.0
    market_grpc_target: str = "market-data-service:9109"
    disease_grpc_target: str = "disease-service:9108"
    profile_grpc_target: str = "profile-service:9103"
    relevance_min: float = 0.35  # BR-AST-001 (initial, OQ-BR-01)
    support_min: float = 0.50  # BR-AST-002
    max_citations: int = 5  # BR-AST-002
    regen_max: int = 1  # BR-AST-002
    stt_min: float = 0.70  # BR-VOX-002
    context_turns: int = 10  # BR-AST-004: follow-up rewriting reads this many turns
    # RC-037 context compression (the LLM now runs on CPU in Docker: ~220 prompt tokens/s, so prompt length is most of
    # the time to first token, AGN-DOC-05 §6.1 5 s). The generation prompt carries the last 2 turns (answers
    # shortened); the rewriter has already folded older context into the search query.
    context_tokens: int = 600
    gen_history_turns: int = 2
    gen_answer_chars: int = 400
    # RC-045: official passages run to ~350 tokens, so four filled the prompt to ~1,700 tokens (~6 s to first token at
    # the runtime's ~290 prompt tokens/s, past §6.1's 5 s). Each passage is now focused on the question (graph.py
    # focus_passage) to ~150 tokens, keeping the prompt near 900 tokens (~3 s).
    passage_tokens: int = 800  # RC-049: passages are now 200-token units, each focused on one subject
    passage_max_tokens: int = 200
    max_passages: int = 4
    search_top_k: int = 6  # MDL-03 re-scores this many (it was 10); at most max_passages are used
    rate_per_hour: int = 30  # BR-AST-006
    rate_per_day: int = 200
    session_retention_days: int = 180
    crop_boost: float = 0.05
    inherit_citations: bool = True  # RC-048: an uncited sentence takes the next citation, then is verified as usual
    inherit_max: int = 3
    filter_named_crops: bool = True  # RC-048: search only the documents of the crops a question names
    max_tokens: int = 256  # RC-037: 2-4 cited sentences (192); RC-049: 256, the 4B lists stages and doses in full
    temperature: float = 0.2

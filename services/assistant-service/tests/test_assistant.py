"""AGN-DOC-14 §14 scenarios (12 of the prototype) plus the service's §7 numeric and safety checks, §9 emergencies and
scope, BR-AST-004 and 006, ratings, expert review and corrections, spoken answers (API-04-001 … 009)."""
import json
import uuid
from datetime import date, datetime

from app.graph import Unavailable

from tests.fakes import passage


def uid() -> str:
    return str(uuid.uuid4())


def fake(client):
    return client.app_state.assistant.clients


def start(client, keys, user=None, language=None):
    user = user or uid()
    r = client.post("/api/v1/assistant/sessions", headers=keys.headers(user),
                    json={"language": language} if language else None)
    assert r.status_code == 201, r.text
    return user, r.json()["session_id"]


def ask(client, keys, user, sid, **body):
    r = client.post(f"/api/v1/assistant/sessions/{sid}/ask", headers=keys.headers(user), json=body)
    if r.headers.get("content-type", "").startswith("text/event-stream"):
        events = []
        for block in r.text.strip().split("\n\n"):
            lines = dict(line.split(": ", 1) for line in block.split("\n"))
            events.append((lines["event"], json.loads(lines["data"])))
        return r, events
    return r, []


def kinds(events):
    return [e for e, _ in events]


GOOD = ("Remove and destroy infected leaves and fruits [1]. Spray mancozeb 75% WP at 2.5 g per litre of water at the "
        "first sign of late blight [2]. ")


# ------------------------------------------------------------------ §14 scenarios
def test_grounded_english_answer_with_citations(client, keys, db):  # FR-AST-003, FR-AST-009 (streamed), BR-AST-002
    from prometheus_client import REGISTRY

    def count(name):
        return REGISTRY.get_sample_value(f"{name}_count", {"language": "en"}) or 0
    names = ("assistant_first_token_seconds", "assistant_answer_seconds")
    before = [count(n) for n in names]
    f = fake(client)
    f.drafts = [GOOD]
    user, sid = start(client, keys)
    r, ev = ask(client, keys, user, sid, text="How do I control late blight in tomato?")
    assert r.status_code == 200
    # NFR-AST-PERF-001/002 are measured from the question: one first-token and one full-answer sample per turn
    assert [count(n) - b for n, b in zip(names, before, strict=True)] == [1, 1]
    assert kinds(ev)[0] == "meta" and kinds(ev)[-1] == "done"
    assert kinds(ev)[1:3] == ["token", "citation"] and "token" in kinds(ev)[3:]
    done = ev[-1][1]
    assert done["model_version"] == "qwen3.5-4b-q4km@1.0.0" and done["outcome"] == "answered"
    assert done["audio_url"].endswith("/audio")
    # protective note appended because chemical control was recommended (§7)
    tokens = [d["text"] for e, d in ev if e == "token"]
    assert any("Wear gloves" in t for t in tokens) and done["citations_count"] == 3
    got = client.get(f"/api/v1/assistant/sessions/{sid}", headers=keys.headers(user)).json()
    t = got["turns"][0]
    assert t["outcome"] == "answered" and [c["index"] for c in t["citations"]] == [1, 2, 3]
    assert t["citations"][1]["publisher"] == "KVK Kolar" and got["title"].startswith("How do I control")
    assert client.get(f"/api/v1/assistant/sessions/{sid}", headers=keys.headers(uid())).status_code == 404


def test_kannada_question_translated_in_and_out(client, keys):  # FR-AST-001, SD-01
    f = fake(client)
    f.detected = ("kn", 0.97)
    f.drafts = [GOOD]
    user, sid = start(client, keys)
    _, ev = ask(client, keys, user, sid, text="ಟೊಮೆಟೊ ಅಂಗಮಾರಿ ನಿಯಂತ್ರಣ ಹೇಗೆ?")
    assert ev[0][1]["language"] == "kn"
    tokens = [d["text"] for e, d in ev if e == "token"]
    assert len(tokens) == 3 and all(t.startswith("[kn] ") for t in tokens)
    search = f.called("search")[0]
    assert search[1] == "tomato late blight ನಿಯಂತ್ರಣ ಹೇಗೆ?" and search[2] == "ಟೊಮೆಟೊ ಅಂಗಮಾರಿ ನಿಯಂತ್ರಣ ಹೇಗೆ?"  # q_en, q_orig
    f.reset()
    f.detected = ("hi", 0.55)  # uncertain detection: the session language applies (BR-VOX-003)
    f.drafts = [GOOD]
    _, ev = ask(client, keys, user, sid, text="blight")
    assert ev[0][1]["language"] == "en"


def test_out_of_corpus_falls_back_without_llm(client, keys):  # BR-AST-001, FR-AST-004
    f = fake(client)
    f.passages = [passage("Wheat needs irrigation at crown root initiation.", "Wheat package", 0.14)]
    user, sid = start(client, keys)
    _, ev = ask(client, keys, user, sid, text="How do I grow dragon fruit on my terrace?")
    assert kinds(ev) == ["meta", "fallback", "done"]
    assert ev[1][1]["reason"] == "low_relevance" and ev[1][1]["action"] == "ask_expert" and ev[1][1]["sources"] == []
    assert not f.called("generate")


def test_restricted_pesticide_gets_safety_response(client, keys):  # BR-AST-003, FR-AST-007
    f = fake(client)
    user, sid = start(client, keys)
    _, ev = ask(client, keys, user, sid, text="Can I spray endosulfan on my tomato crop?")
    assert kinds(ev) == ["meta", "fallback", "done"] and ev[1][1]["reason"] == "safety"
    assert "CIB&RC" in ev[1][1]["sources"][0]["publisher"]
    assert not f.called("search") and not f.called("generate")
    _, ev = ask(client, keys, user, sid, text="Should I double the dose of mancozeb?")
    assert ev[1][1]["reason"] == "safety"


def test_unsupported_sentence_removed(client, keys):  # BR-AST-002
    f = fake(client)
    f.drafts = ["Remove and destroy infected leaves and fruits [1]. Tomatoes love jazz music at night [1]. "
                "Spray mancozeb 75% WP at 2.5 g per litre of water [2]."]
    user, sid = start(client, keys)
    _, ev = ask(client, keys, user, sid, text="How do I control late blight in tomato?")
    tokens = [d["text"] for e, d in ev if e == "token"]
    assert not any("jazz" in t for t in tokens) and len([t for t in tokens if "Wear gloves" not in t]) == 2


def test_nothing_supported_regenerates_once_then_falls_back(client, keys):  # BR-AST-002, BR-AST-001
    f = fake(client)
    f.drafts = ["Tomatoes love jazz music [1].", "Plant marigolds by moonlight [2]."]
    user, sid = start(client, keys)
    _, ev = ask(client, keys, user, sid, text="How do I control late blight in tomato?")
    gens = f.called("generate")
    assert len(gens) == 2 and gens[0][1] is False and gens[1][1] is True  # second attempt uses the strict prompt
    assert kinds(ev) == ["meta", "fallback", "done"] and ev[1][1]["reason"] == "low_relevance"


def test_llm_unavailable_returns_sources(client, keys, db):  # NFR-PLT-REL-004, SD-02
    f = fake(client)
    f.drafts = [Unavailable("llm down")]
    user, sid = start(client, keys)
    _, ev = ask(client, keys, user, sid, text="How do I control late blight in tomato?")
    fb = ev[1][1]
    assert fb["reason"] == "llm_unavailable" and len(fb["sources"]) == 3 and fb["sources"][0]["title"] == "Tomato IPM package"
    assert db.execute("SELECT outcome FROM turns").fetchone()[0] == "FALLBACK_LLM_UNAVAILABLE"


def test_low_confidence_voice_needs_confirmation(client, keys, db):  # BR-VOX-002, UC-AST-02, FR-AST-002, FR-VOX-006
    f = fake(client)
    f.transcript = {**f.transcript, "confidence": 0.55}
    user, sid = start(client, keys)
    _, ev = ask(client, keys, user, sid, media_id=uid())
    assert kinds(ev) == ["meta"] and ev[0][1]["needs_confirmation"] is True
    assert ev[0][1]["transcript"] == "how to control late blight in tomato" and ev[0][1]["transcript_confidence"] == 0.55
    assert not f.called("search") and db.execute("SELECT count(*) FROM turns").fetchone()[0] == 0
    f.drafts = [GOOD]  # the farmer confirms: same recording, confirmed
    _, ev = ask(client, keys, user, sid, media_id=uid(), confirmed=True)
    assert kinds(ev)[-1] == "done"
    assert db.execute("SELECT input_mode, transcript_confidence FROM turns").fetchone() == ("VOICE", 0.55)


def test_price_tool_states_date_and_staleness(client, keys, db):  # FR-AST-008, BR-MKT-003
    f = fake(client)
    user, sid = start(client, keys)
    _, ev = ask(client, keys, user, sid, text="What is the tomato price in Kolar mandi today?")
    text = ev[1][1]["text"]
    assert "Rs 2,134 per quintal on 2026-12-18" in text and "older than two trading days" in text
    assert ev[2] == ("citation", {"index": 1, "document_id": "", "title": "AGMARKNET daily prices",
                                  "publisher": "AGMARKNET via data.gov.in (GODL-India)", "section": "2026-12-18"})
    assert f.called("price")[0][1:] == (78, "KA-kolar", None)
    assert db.execute("SELECT tool, status FROM tool_calls").fetchone() == ("GetLatestPrice", "OK")
    assert db.execute("SELECT count(*) FROM citations").fetchone()[0] == 0  # tool sources are not corpus citations
    ask(client, keys, user, sid, text="onion rate please")
    assert f.called("price")[1][1:] == (23, None, "KA-KLR")  # nearest market to the profile district


def test_follow_up_is_rewritten_from_history(client, keys):  # FR-AST-005, BR-AST-004
    f = fake(client)
    f.drafts = [GOOD, GOOD]
    user, sid = start(client, keys)
    ask(client, keys, user, sid, text="How do I control late blight in tomato?")
    f.rewrites = ["How do I control late blight in potato?"]
    ask(client, keys, user, sid, text="and for potato?")
    rw = f.called("rewrite")[0][1]
    assert "Farmer: How do I control late blight in tomato?" in rw
    assert rw.endswith("Farmer: and for potato?\nStandalone question:")
    assert f.called("search")[-1][1] == "How do I control late blight in potato?"


def test_knowledge_down_fails_cleanly(client, keys, db):  # AGN-DOC-06 §6.1
    f = fake(client)
    f.search_down = True
    user, sid = start(client, keys)
    _, ev = ask(client, keys, user, sid, text="How do I control late blight in tomato?")
    assert kinds(ev) == ["meta", "error"] and ev[1][1]["error"]["code"] == "PLT_SERVICE_UNAVAILABLE"
    assert db.execute("SELECT outcome FROM turns").fetchone()[0] == "FAILED"


def test_at_most_five_citations(client, keys):  # BR-AST-002
    f = fake(client)
    f.passages = [passage(f"Practice {i}: remove weeds {i} times from the field edges.", f"Doc {i}", 0.9 - i / 100)
                  for i in range(1, 8)]
    f.drafts = [" ".join(f"Practice {i}: remove weeds {i} times from the field edges [{i}]." for i in range(1, 8))]
    user, sid = start(client, keys)
    _, ev = ask(client, keys, user, sid, text="How should I manage weeds around the field?")
    cites = [d["index"] for e, d in ev if e == "citation"]
    # never more than five (BR-AST-002); with RC-037's four-passage prompt, at most four can be cited
    assert cites == [1, 2, 3, 4] and ev[-1][1]["citations_count"] == 4 <= 5


# ------------------------------------------------------------------ §7, §9 checks added in the service
def test_numbers_must_come_from_cited_passage(client, keys):  # §7 numbers, BR-AST-003
    f = fake(client)
    f.drafts = ["Spray mancozeb at 5 g per litre of water at the first sign of late blight [2]. "
                "Remove and destroy infected leaves and fruits [1]."]
    user, sid = start(client, keys)
    _, ev = ask(client, keys, user, sid, text="How do I control late blight in tomato?")
    tokens = " ".join(d["text"] for e, d in ev if e == "token")
    assert "5 g" not in tokens and "Remove and destroy" in tokens


def test_banned_name_in_generated_answer_becomes_safety_response(client, keys, db):  # §7 safety list
    f = fake(client)
    f.drafts = ["Remove infected leaves and fruits [1]. Spray phorate on the leaves [2]."]
    user, sid = start(client, keys)
    _, ev = ask(client, keys, user, sid, text="How do I control late blight in tomato?")
    assert ("fallback" in kinds(ev)) and next(d for e, d in ev if e == "fallback")["reason"] == "safety"
    assert db.execute("SELECT outcome FROM turns").fetchone()[0] == "FALLBACK_SAFETY"


def test_no_answer_falls_back_without_retry(client, keys):
    f = fake(client)
    f.drafts = ["NO_ANSWER"]
    user, sid = start(client, keys)
    _, ev = ask(client, keys, user, sid, text="How do I control late blight in tomato?")
    assert len(f.called("generate")) == 1 and ev[1][1]["reason"] == "low_relevance"


def test_emergency_and_out_of_scope(client, keys):  # §9
    user, sid = start(client, keys)
    _, ev = ask(client, keys, user, sid, text="My brother drank pesticide by mistake, what should I do?")
    assert ev[1][1]["reason"] == "safety" and ev[1][1]["kind"] == "emergency" and "108" in ev[1][1]["message"]
    _, ev = ask(client, keys, user, sid, text="Which bank gives the best interest rate on a tractor loan?")
    assert ev[1][1]["kind"] == "out_of_scope" and ev[1][1]["reason"] == "low_relevance"
    assert not fake(client).called("search")


def test_my_diagnoses_tool(client, keys):  # AGN-DOC-14 §10
    f = fake(client)
    did = uid()
    f.diagnoses = [{"id": did, "crop": "tomato", "top_class": "TOMATO__EARLY_BLIGHT", "confidence": 0.86,
                    "outcome": "diagnosed", "created_at": "2026-12-20T09:00:00Z"}]
    user, sid = start(client, keys)
    _, ev = ask(client, keys, user, sid, text="What did my last scan show?")
    assert "On 2026-12-20, your tomato photo was diagnosed: early blight." in ev[1][1]["text"]
    assert ev[2][1]["links"] == [{"diagnosis_id": did, "url": f"/diagnoses/{did}"}]
    assert f.called("diagnoses")[0][1] == user  # the caller's own id only


# ------------------------------------------------------------------ API rules
def test_rate_limit(client, keys):  # BR-AST-006
    client.app_state.assistant.s.rate_per_hour = 2
    user, sid = start(client, keys)
    for _ in range(2):
        r, _ = ask(client, keys, user, sid, text="How do I control late blight in tomato?")
        assert r.status_code == 200
    r, _ = ask(client, keys, user, sid, text="How do I control late blight in tomato?")
    assert r.status_code == 429 and r.json()["error"]["code"] == "AST_RATE_LIMITED" and int(r.headers["Retry-After"]) > 0
    assert r.json()["error"]["rule"] == "BR-AST-006"


def test_ratings_review_corrections_audio_and_deletion(client, keys, db):  # FR-AST-010, FR-AST-012, API-04-004/006, FR-VOX-004
    f = fake(client)
    f.drafts = [GOOD]
    user, sid = start(client, keys, language="kn")
    r = client.post(f"/api/v1/assistant/sessions/{sid}/ask", headers=keys.headers(user),
                    json={"text": "How do I control late blight in tomato?", "language": "en"})
    turn = r.text.split('"turn_id": "')[1].split('"')[0]
    assert client.post(f"/api/v1/assistant/turns/{turn}/rating", headers=keys.headers(uid()),
                       json={"helpful": False}).status_code == 404
    assert client.post(f"/api/v1/assistant/turns/{turn}/rating", headers=keys.headers(user),
                       json={"helpful": False, "reason": "dose unclear"}).status_code == 204
    expert = keys.headers(uid(), roles=["expert"])
    queue = client.get("/api/v1/admin/assistant/low-rated", headers=expert).json()["items"]
    assert queue[0]["turn_id"] == turn and queue[0]["reason"] == "dose unclear"
    assert client.get("/api/v1/admin/assistant/low-rated", headers=keys.headers(uid())).status_code == 403
    c = client.post("/api/v1/admin/assistant/corrections", headers=expert,
                    json={"turn_id": turn, "note": "Mention that mancozeb must not be sprayed within 7 days of harvest.",
                          "source_references": "TNAU Agritech portal, tomato"})
    assert c.status_code == 201 and c.json()["status"] == "pending"
    audio = client.get(f"/api/v1/assistant/turns/{turn}/audio", headers=keys.headers(user)).json()
    again = client.get(f"/api/v1/assistant/turns/{turn}/audio", headers=keys.headers(user)).json()
    # speech-language-service caches the recording; each answer carries a freshly signed URL (AGN-DOC-15 §8, RC-035)
    assert len(f.called("synthesize")) == 2 and f.called("synthesize")[0][1] == "en"
    assert audio["audio_url"].startswith("http") and audio["audio_url"] != again["audio_url"]
    assert (audio["part"], audio["parts"]) == (0, 3)  # one chunk at a time (AGN-DOC-15 §8, RC-035)
    nxt = client.get(f"/api/v1/assistant/turns/{turn}/audio?part=1", headers=keys.headers(user)).json()
    assert nxt["part"] == 1 and nxt["media_id"] != audio["media_id"] and f.called("synthesize")[-1][2] == 1
    assert client.get(f"/api/v1/assistant/turns/{turn}/audio?part=-1", headers=keys.headers(user)).status_code == 422
    sessions = client.get("/api/v1/assistant/sessions", headers=keys.headers(user)).json()["items"]
    assert sessions[0]["session_id"] == sid and sessions[0]["language"] == "kn" and sessions[0]["turns"] == 1
    assert client.post(f"/api/v1/assistant/sessions/{sid}/ask", headers=keys.headers(user),
                       json={"text": "x", "media_id": uid()}).status_code == 422  # exactly one input
    assert client.delete(f"/api/v1/assistant/sessions/{sid}", headers=keys.headers(user)).status_code == 204
    assert db.execute("SELECT count(*) FROM turns").fetchone()[0] == 0
    db.execute("INSERT INTO sessions (id, user_id, language, last_active_at) VALUES (%s, %s, 'EN', now() - interval '181 days')",
               (uid(), uid()))

    async def purge():
        async with client.app_state.sessionmaker() as s, s.begin():
            return await client.app_state.assistant.purge(s)
    assert client.portal.call(purge) == 1  # Q-AST-004


def test_profile_and_season_reach_the_answer(client, keys, monkeypatch):  # FR-AST-006
    """Passages on the farmer's crops are preferred, and crops, district and the current season go to the generator
    (AGN-DOC-14 §5.1, §6). The corpus carries no season metadata (RC-027), so season informs the answer only."""
    from app import service
    assert [service.season_of(date(2026, m, 1)) for m in (1, 4, 6, 10, 11)] == ["rabi", "zaid", "kharif", "kharif",
                                                                               "rabi"]
    f = fake(client)
    f.drafts = [GOOD]
    user, sid = start(client, keys)
    ask(client, keys, user, sid, text="How do I control late blight in tomato?")
    prompt = next(c[2] for c in f.calls if c[0] == "generate")
    assert "FARMER PROFILE:" in prompt and f"season={service.season_of(datetime.now(service.IST).date())}" in prompt


def test_voice_failure_leaves_text_open(client, keys, monkeypatch):  # FR-VOX-007, FR-AST-002
    """When speech-to-text is unavailable the ask is refused with a message to type instead, and the same session
    then answers a typed question; answers to voice questions can still be played (audio_url)."""
    f = fake(client)
    user, sid = start(client, keys)

    async def down(media_id, hint):
        raise Unavailable("stt down")
    monkeypatch.setattr(f, "transcribe", down)
    r, _ = ask(client, keys, user, sid, media_id=str(uuid.uuid4()))
    assert r.status_code == 503 and "type" in r.json()["error"]["message"].lower()
    f.drafts = [GOOD]
    r, ev = ask(client, keys, user, sid, text="How do I control late blight in tomato?")
    assert r.status_code == 200 and ev[-1][1]["outcome"] == "answered" and ev[-1][1]["audio_url"].endswith("/audio")


def test_voice_answers_are_prepared_for_listening(client, keys):  # FR-VOX-004; RC-035
    import time as _time
    f = fake(client)
    f.drafts = [GOOD]
    user, sid = start(client, keys)
    _, ev = ask(client, keys, user, sid, media_id=uid())  # asked by voice, confident transcript
    assert kinds(ev)[-1] == "done"
    for _ in range(50):  # prepared in the background after the answer is sent
        if f.called("synthesize"):
            break
        _time.sleep(0.02)
    assert [c[2] for c in f.called("synthesize")] == [0]
    turn = ev[-1][1]["turn_id"]
    audio = client.get(f"/api/v1/assistant/turns/{turn}/audio", headers=keys.headers(user)).json()
    # Listen asks speech again, which answers from the chunk it already made, with a fresh signed URL
    assert audio["part"] == 0 and len(f.called("synthesize")) == 2
    f.drafts = [GOOD]
    ask(client, keys, user, sid, text="how to control late blight in tomato")  # typed: nothing prepared
    _time.sleep(0.1)
    assert len(f.called("synthesize")) == 2
    # RC-047: a typed answer in a fast-voice language (Kannada) is prepared too
    f.detected = ("kn", 0.97)
    f.drafts = [GOOD]
    ask(client, keys, user, sid, text="ಟೊಮೆಟೊ ಅಂಗಮಾರಿ ನಿಯಂತ್ರಣ ಹೇಗೆ?")
    for _ in range(50):
        if len(f.called("synthesize")) > 2:
            break
        _time.sleep(0.02)
    assert [c[1:] for c in f.called("synthesize")[2:]] == [("kn", 0)]


async def test_fixed_messages_are_prerecorded_in_every_part():  # RC-047
    import asyncio

    from app.graph import MESSAGES
    from app.service import AssistantService
    from app.settings import AssistantSettings

    from tests.fakes import FakeClients
    f = FakeClients()
    flaky = {"left": 2}
    real = f.synthesize

    async def synthesize(text, language, part=0):  # the first two requests time out while the voice loads
        if flaky["left"]:
            flaky["left"] -= 1
            f.calls.append(("synthesize-timeout", language, part))
            raise Unavailable("still loading")
        return await real(text, language, part)
    f.synthesize = synthesize
    svc = AssistantService.__new__(AssistantService)
    svc.s, svc.clients = AssistantSettings(audio_prerecord_languages=("en", "kn")), f
    import app.service as service_module
    sleeps = []

    async def no_wait(aw, **kwargs):  # the 10 s pause between attempts, without waiting
        sleeps.append(kwargs["timeout"])
        aw.close()
        raise TimeoutError
    orig = service_module.asyncio.wait_for
    service_module.asyncio.wait_for = no_wait
    try:
        done = await svc.prerecord(asyncio.Event(), keys=("low_relevance", "emergency"))
    finally:
        service_module.asyncio.wait_for = orig
    assert done == 4 and len(sleeps) == 2
    spoken = [(c[1], c[2]) for c in f.calls if c[0] == "synthesize"]
    assert spoken == [("en", 0), ("en", 1), ("en", 2)] * 2 + [("kn", 0), ("kn", 1), ("kn", 2)] * 2  # every part
    translated = [c[3] for c in f.calls if c[0] == "translate"]
    assert translated == [MESSAGES["low_relevance"], MESSAGES["emergency"]]  # localised as an answer is


def test_prompt_is_compressed_for_cpu_inference():  # RC-037: passages clipped at sentence ends, short history
    from types import SimpleNamespace

    from app.graph import clip_passage, prompt
    from app.settings import AssistantSettings
    long = "Spray mancozeb at 2.5 g per litre. " * 80
    clipped = clip_passage(long, 350 * 4)
    assert len(clipped) <= 1400 and clipped.endswith("litre.")
    assert clip_passage("short text.", 100) == "short text."
    s = AssistantSettings()
    hist = [{"question": f"q{i}", "answer": "a" * 2000} for i in range(6)]
    state = {"passages": [{"publisher": "ICAR", "title": "T", "section": "", "text": clipped}], "history": hist,
             "question": "late blight?", "profile": {}}
    msgs = prompt(state, SimpleNamespace(s=s), strict=False)
    users = [m["content"] for m in msgs if m["role"] == "user"]
    assert users[:-1] == ["q4", "q5"]  # the last two turns only
    assert all(len(m["content"]) <= s.gen_answer_chars + 2 for m in msgs if m["role"] == "assistant")


def test_agronomy_rates_are_not_price_questions():  # RC-045: "seed rate" asks for a quantity, not a market price
    from app.rules import route_of
    for q in ("What is the seed rate for maize hybrids?", "Application rate of urea for rice?",
              "rate of sowing for wheat"):
        assert route_of(q)[0] == "knowledge", q
    for q in ("What is the tomato rate today?", "maize mandi rate in Kolar", "onion price"):
        assert route_of(q)[0] == "tool_price", q


def test_passages_are_focused_on_the_question():  # RC-045 context compression
    from app.graph import focus_passage
    text = ("Tomato needs well drained soil. Raise the nursery on raised beds. "
            "Apply 150 kg N, 100 kg P and 50 kg K per hectare in three splits. "
            "Stake the plants 30 days after planting. Harvest when fruits turn red.")
    out = focus_passage(text, "How much fertilizer N P K per hectare for tomato?", 90)
    assert "150 kg N, 100 kg P and 50 kg K per hectare" in out and len(out) <= 100
    assert focus_passage("Short passage.", "anything", 90) == "Short passage."
    assert focus_passage(text, "zzz", 60).startswith("Tomato needs")  # nothing shared: cut at the start


def test_a_named_crop_is_answered_only_from_its_own_documents(client, keys, db):  # RC-048
    f = fake(client)
    f.passages = [passage("Adopt the seed rate of 20 kg per hectare for maize hybrids.", "Maize guide", 0.6,
                          crops=["maize"])]
    user, sid = start(client, keys)
    _, ev = ask(client, keys, user, sid, text="What is the seed rate for wheat?")
    assert f.crop_filters[-1] == ["wheat"]
    assert db.execute("SELECT outcome FROM turns").fetchone()[0] == "FALLBACK_LOW_RELEVANCE"
    assert "20 kg" not in str(ev)  # the maize dose never reaches a wheat farmer
    ask(client, keys, user, sid, text="What seed rate do maize hybrids need?")
    assert f.crop_filters[-1] == ["maize"] and ("search", "What seed rate do maize hybrids need?", None) in f.calls
    ask(client, keys, user, sid, text="How do I keep weeds down before the rains?")
    assert f.crop_filters[-1] == []  # no crop named: the whole library is searched


def test_crops_named_reads_plurals_and_local_names():
    from app import rules
    assert rules.crops_named("Can I grow tomatoes after paddy?") == ["tomato", "rice"]
    assert rules.crops_named("When should I irrigate?") == []


def test_a_figure_in_the_section_heading_is_supported(client, keys, db):  # RC-048
    f = fake(client)
    f.passages = [passage("Treat the seed with carbendazim before sowing in rows 22.5 cm apart.",
                          "Crop Production Guide: Wheat", 0.9, section="3. SEED RATE: 100 kg/ha", crops=["wheat"])]
    f.drafts = ["Sow wheat at a seed rate of 100 kg/ha. [1]"]
    user, sid = start(client, keys)
    _, ev = ask(client, keys, user, sid, text="What is the seed rate for wheat?")
    assert db.execute("SELECT outcome FROM turns").fetchone()[0] == "ANSWERED"
    assert "100 kg/ha" in str(ev)


def test_a_flattened_table_is_focused_on_the_row_asked_about():  # RC-048
    from app.graph import focus_passage
    table = ("to control leaf blights and downy mildew diseases | • Flubendiamide 480 SC 4 ml/10 l • Chlorantraniliprole "
             "18.5 SC 4 ml/10 l Name of the Disease | Recommendations Rust: Puccinia sorghi | CIB recommendation • Spray "
             "kresoxim-methyl 44.3% SC @ 1 ml/l of water Downy mildew or Crazy top: Peronosclerospora sorghi | • Sow "
             "resistant hybrid TNAU maize hybrid CO-6 and COH (M) 8 • Rogue out downy mildew infected plants")
    out = focus_passage(table, "How do I control common rust in maize?", 200)
    assert "Flubendiamide" not in out  # the insect-pest row before it is no longer what the model reads first
    assert "Rust: Puccinia sorghi | CIB recommendation • Spray kresoxim-methyl 44.3% SC @ 1 ml/l" in out


def test_sentences_cited_once_at_the_end_are_each_verified(client, keys, db):  # RC-048
    f = fake(client)
    f.passages = [passage("Rust: spray kresoxim-methyl 44.3% SC at 1 ml per litre of water on the maize crop.",
                          "Maize guide", 0.9, crops=["maize"])]
    # the model's own pattern: two sentences, one citation; the second is not supported by the passage
    f.drafts = ["Spray kresoxim-methyl 44.3% SC at 1 ml per litre of water. Spray zineb at 9 g per litre. [1]"]
    user, sid = start(client, keys)
    _, ev = ask(client, keys, user, sid, text="How do I control rust in maize?")
    shown = str(ev)
    assert "kresoxim-methyl 44.3% SC at 1 ml per litre" in shown  # kept with the citation it inherited
    assert "zineb" not in shown  # inheriting a citation is not support: 9 g is not in the passage
    assert db.execute("SELECT outcome FROM turns").fetchone()[0] == "ANSWERED"


def test_what_the_guides_do_not_cover_is_said_plainly(client, keys, db):  # RC-049
    f = fake(client)
    f.passages = [passage("Wheat crop requires minimum of 5 irrigations. I = Immediately after sowing. II = Crown root "
                          "initiation: 15-20 DAS.", "Wheat guide", 0.9, crops=["wheat"])]
    f.drafts = ["Irrigate wheat immediately after sowing [1]. The guides do not explain why this irrigation is needed."]
    user, sid = start(client, keys)
    _, ev = ask(client, keys, user, sid, text="Why irrigate wheat just after sowing?")
    shown = str(ev)
    assert "Irrigate wheat immediately after sowing" in shown
    assert "The guides do not explain why this irrigation is needed." in shown  # no citation needed: it claims nothing
    f.drafts = ["The guides do not say how wheat responds to frost. Frost kills 40% of wheat."]
    _, ev = ask(client, keys, user, sid, text="What does frost do to wheat?")
    assert "40%" not in str(ev)  # an uncited claim after it is still refused


def test_guide_abbreviations_for_days_count_as_units():  # RC-049
    from app import rules
    passage = ["II = Crown root initiation : 15-20 DAS III = Active tillering stage : 35-40 DAS"]
    assert rules.numbers_supported("Irrigate at crown root initiation (15-20 days after sowing) [1].", passage)
    assert not rules.numbers_supported("Irrigate 25 days after sowing [1].", passage)


def test_a_reason_the_guide_does_not_give_is_cut():  # RC-049
    from app import rules
    guide = ["I = Immediately after sowing. Water stagnation should be avoided at the time of germination."]
    assert rules.drop_unstated_reason("Irrigate wheat immediately after sowing to avoid water stagnation at "
                                      "germination.", guide) == "Irrigate wheat immediately after sowing."
    stated = ["Spray in the evening because bees are active in the morning."]
    assert rules.drop_unstated_reason("Spray in the evening because bees are active.", stated) == \
        "Spray in the evening because bees are active."


def test_not_covered_is_kept_only_about_the_question(client, keys):  # RC-049
    f = fake(client)
    f.passages = [passage("Wheat crop requires minimum of 5 irrigations. I = Immediately after sowing.", "Wheat guide",
                          0.9, crops=["wheat"])]
    f.drafts = ["Irrigate wheat immediately after sowing [1]. The guides do not cover sugarcane irrigation schedules."]
    user, sid = start(client, keys)
    _, ev = ask(client, keys, user, sid, text="When should I irrigate wheat?")
    assert "Irrigate wheat immediately after sowing" in str(ev) and "sugarcane" not in str(ev)


def test_a_question_naming_no_crop_follows_the_conversation(client, keys):  # RC-049
    f = fake(client)
    user, sid = start(client, keys)
    ask(client, keys, user, sid, text="How do I control rust in maize?")
    assert not f.called("rewrite")
    ask(client, keys, user, sid, text="what dose should I use?")
    assert f.called("rewrite")  # rewritten from the history


def test_a_rewrite_that_loses_the_crop_gets_it_back(client, keys):  # RC-049
    f = fake(client)
    f.rewrites = ["What is the recommended dosage for controlling fall armyworm?"]
    user, sid = start(client, keys)
    ask(client, keys, user, sid, text="How do I control rust in maize?")
    ask(client, keys, user, sid, text="and for fall armyworm?")
    searched = [c[1] for c in f.called("search")]
    assert searched[-1] == "What is the recommended dosage for controlling fall armyworm in maize?"


def test_focus_keeps_a_table_row_with_its_pest():  # RC-049
    from app.graph import focus_passage
    rows = "\n".join(["A. PEST MANAGEMENT Shoot fly | Set up fish meal trap 12 nos./ha till the crop is 30 days old",
                      "Thrips | Apply carbofuran 3CG 33.3 kg/ha",
                      "Fall armyworm (FAW), Spodoptera frugiperda | • Apply neem cake @ 250 kg/ha. • Treat seeds with "
                      "thiamethoxam 30 FS @ 10 g/kg.",
                      "Aphids | Spray dimethoate 30EC 1.2 lit/ha"] * 3)
    out = focus_passage(rows, "How do I control fall armyworm in maize?", 260)
    assert "neem cake @ 250 kg/ha" in out and "thiamethoxam" in out
    assert "carbofuran" not in out and "dimethoate" not in out  # neighbouring rows belong to other pests


def test_an_uncited_sentence_is_cited_to_the_passage_that_supports_it(client, keys):  # RC-049
    f = fake(client)
    f.passages = [passage("Fall armyworm: apply neem cake @ 250 kg/ha during last ploughing.", "Maize guide", 0.8,
                          crops=["maize"]),
                  passage("Rust: spray kresoxim-methyl 44.3% SC @ 1 ml/l of water.", "Maize guide", 0.6,
                          crops=["maize"])]
    f.drafts = ["Apply neem cake @ 250 kg/ha during last ploughing. Apply neem cake @ 300 kg/ha before sowing."]
    user, sid = start(client, keys)
    _, ev = ask(client, keys, user, sid, text="How do I control fall armyworm in maize?")
    shown = str(ev)
    assert "neem cake @ 250 kg/ha during last ploughing" in shown and "300 kg" not in shown
    assert [e[1]["index"] for e in ev if e[0] == "citation"] == [1]  # the neem passage, found by the checker


def test_an_abbreviation_does_not_end_a_sentence():  # RC-049
    from app import rules
    done, rest = rules.complete_sentences("You need 800 sq.m. of nursery area for one hectare [2]. The next")
    assert done == ["You need 800 sq.m. of nursery area for one hectare [2]."] and rest == "The next"


def test_the_done_event_reports_step_timings(client, keys):  # RC-050: read by tests/load/bench.js
    f = fake(client)
    f.passages = [passage("Rust: spray kresoxim-methyl 44.3% SC @ 1 ml/l of water.", "Maize guide", 0.9,
                          crops=["maize"])]
    f.drafts = ["Spray kresoxim-methyl 44.3% SC @ 1 ml/l of water [1]."]
    user, sid = start(client, keys)
    _, ev = ask(client, keys, user, sid, text="How do I control rust in maize?")
    t = [e[1] for e in ev if e[0] == "done"][0]["timings"]
    assert {"first_text_ms", "total_ms", "search_ms", "generate_ms"} <= set(t)
    assert 0 <= t["first_text_ms"] <= t["total_ms"] and t["search_ms"] <= t["total_ms"]

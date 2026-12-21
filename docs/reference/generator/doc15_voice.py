import sys, json, os, math
from agn_style import *
from registry import MODELS
from reportlab.graphics.shapes import Drawing, Rect, String, Line, Polygon
from reportlab.platypus import Flowable
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "proto"))
import voice_pipeline as VP

MAIN = __name__ == "__main__"
OUT = sys.argv[1] if MAIN else "/tmp/_unused15.pdf"
doc = AGNDoc(OUT, "AGN-DOC-15", "Multilingual Voice\nPipeline Design", "1.1", "20 December 2026", "Baseline")
HERE = os.path.dirname(os.path.abspath(__file__))
VR = json.load(open(os.path.join(HERE, "voice_results.json")))
BLUE = colors.HexColor("#2F5D8A")
INTAKE_MEDIAN_S = 0.42     # measured: 30 s WebM/Opus, 2 vCPU container, median of 5 (Section 13)


class Fig(Flowable):
    def __init__(self, d, caption):
        super().__init__(); self.d = d; self.caption = caption
    def wrap(self, aw, ah):
        self.aw = aw; return aw, self.d.height + 20
    def draw(self):
        from reportlab.graphics import renderPDF
        renderPDF.draw(self.d, self.canv, (self.aw - self.d.width)/2, 16)
        self.canv.setFont("Sans-It", 8); self.canv.setFillColor(GREY)
        self.canv.drawCentredString(self.aw/2, 2, self.caption)


def pipeline():
    d = Drawing(480, 245)
    W, H = 74, 30

    def box(x, y, t, sub=None, fill=GREEN_L, stroke=GREEN):
        d.add(Rect(x - W/2, y - H/2, W, H, rx=5, ry=5, fillColor=fill, strokeColor=stroke, strokeWidth=0.9))
        d.add(String(x, y + (2 if sub else -2.5), t, fontName="Sans-Bold", fontSize=6.6, fillColor=INK, textAnchor="middle"))
        if sub: d.add(String(x, y - 8, sub, fontName="Sans", fontSize=5.6, fillColor=GREY, textAnchor="middle"))

    def arrow(x1, y1, x2, y2, lab=None, col=GREY):
        d.add(Line(x1, y1, x2, y2, strokeColor=col, strokeWidth=0.8))
        a = math.atan2(y2 - y1, x2 - x1); L = 4.5
        d.add(Polygon([x2, y2, x2 - L*math.cos(a - .4), y2 - L*math.sin(a - .4), x2 - L*math.cos(a + .4), y2 - L*math.sin(a + .4)], fillColor=col, strokeColor=col))
        if lab: d.add(String((x1 + x2)/2, max(y1, y2) + 4, lab, fontName="Sans", fontSize=5.6, fillColor=BLUE, textAnchor="middle"))

    d.add(String(0, 236, "Input: voice question", fontName="Sans-Bold", fontSize=7.5, fillColor=GREEN))
    xs = [40, 135, 230, 325, 430]
    y = 205
    for x, (t, s) in zip(xs, [("Client", "Opus 16 kHz mono"), ("media-service", "upload · BR-VOX-001"), ("Intake", "validate · 16 kHz · trim"),
                              ("Language ID", "MDL-04E · BR-VOX-003"), ("Speech-to-text", "MDL-04 / MDL-04E")]):
        box(x, y, t, s)
    for a, b in zip(xs, xs[1:]): arrow(a + W/2, y, b - W/2, y)
    box(430, 150, "Confidence", "BR-VOX-002")
    arrow(430, y - H/2, 430, 150 + H/2)
    box(325, 150, "Confirm / edit", "client · FR-VOX-006", fill=colors.HexColor("#F1EEE6"), stroke=EARTH)
    arrow(430 - W/2, 150, 325 + W/2, 150, "< 0.70")
    box(200, 150, "Translate in", "MDL-05 · glossary")
    arrow(325 - W/2, 150, 200 + W/2, 150, "confirmed")
    d.add(Line(430, 150 - H/2, 430, 128, strokeColor=GREY, strokeWidth=0.8)); d.add(Line(430, 128, 200, 128, strokeColor=GREY, strokeWidth=0.8))
    arrow(200, 128, 200, 150 - H/2)
    d.add(String(440, 128, "≥ 0.70", fontName="Sans", fontSize=5.6, fillColor=BLUE))
    box(70, 150, "Assistant", "AGN-DOC-14", fill=colors.HexColor("#E7EEF5"), stroke=BLUE)
    arrow(200 - W/2, 150, 70 + W/2, 150)

    d.add(String(0, 96, "Output: spoken answer", fontName="Sans-Bold", fontSize=7.5, fillColor=GREEN))
    y = 62
    xs = [40, 135, 230, 325, 430]
    for x, (t, s) in zip(xs, [("Verified sentence", "English"), ("Translate out", "MDL-05 · glossary"), ("Speech text", "units · numbers"),
                              ("Text-to-speech", "MDL-06 · on demand"), ("tts-cache", "media-service · Opus")]):
        box(x, y, t, s)
    for a, b in zip(xs, xs[1:]): arrow(a + W/2, y, b - W/2, y)
    arrow(70, 150 - H/2, 40, y + H/2, col=RULE)
    d.add(String(300, 30, "Any stage fails → text shown, voice offered again later (FR-VOX-007)", fontName="Sans-It", fontSize=6, fillColor=EARTH, textAnchor="middle"))
    return d


story = [SP(1)]
story += toc()
story += [H1("1. Document Control"),
          H2("1.1 Version history"),
          T(["Version", "Date", "Author", "Change"],
            [["1.0", "20 Dec 2026", "AgroNova Engineering", f"Baseline: audio intake, language identification, speech-to-text, translation with glossary, text-to-speech, fallbacks, evaluation targets; intake and pipeline logic validated by a prototype ({sum(r['ok'] for r in VR)} of {len(VR)} checks)"],
             ["1.1", "20 Dec 2026", "AgroNova Engineering", "Duration limit tolerates 0.5 s of codec padding (BR-VOX-001, AGN-DOC-04 v1.3)"]],
            [0.1, 0.15, 0.22, 0.53]),
          H2("1.2 Purpose and scope"),
          P("This document designs module M8, the voice and language layer delivered by SVC-07 speech-language-service: "
            "turning a farmer's spoken question into text in the right language, translating between English and Hindi, "
            "Kannada, Telugu and Tamil with consistent agricultural terms, and reading answers and guidance aloud. It covers "
            "FR-VOX-001 to 008, BR-VOX-001 to 003, NFR-VOX-PERF-001 and NFR-VOX-AIQ-001, using MDL-04, MDL-04E, MDL-05 and "
            "MDL-06 from AGN-DOC-13, and fixes the per-language quality targets that NFR-VOX-AIQ-001 defers to this document."),
          H2("1.3 Related documents"),
          T(["Document", "Relationship"],
            [["AGN-DOC-02 Product Requirements Document", "FR-VOX, language matrix (§3)"],
             ["AGN-DOC-03 Use Case Model", "UC-VOX-01 to 03, UC-AST-02"],
             ["AGN-DOC-06 API and Event Contracts", "Speech gRPC service; API-04-005, 006, API-08-004, API-11-007, API-15-001, 002"],
             ["AGN-DOC-11 Caching and Event Broker Design", "Translation and speech cache keys"],
             ["AGN-DOC-13 Local AI Model Integration Plan", "Models, runtimes, memory budget"],
             ["AGN-DOC-14 RAG and LangGraph Assistant Design", "Translate-in, sentence translation, transcript confirmation"]],
            [0.4, 0.6]),
          H1("2. Pipeline Overview"),
          Fig(pipeline(), "Figure 2.1 — Voice question and spoken answer paths"),
          T(["gRPC method (AGN-DOC-06)", "Used by", "Purpose"],
            [["Transcribe", "assistant-service", "Intake, language ID, speech-to-text, confidence (UC-VOX-01)"],
             ["DetectLanguage", "assistant, community", "Language of typed text"],
             ["Translate", "assistant, community, disease", "Text translation with glossary (UC-VOX-02)"],
             ["Synthesize", "assistant, disease", "Speech for answers and guidance (UC-VOX-03)"]],
            [0.28, 0.27, 0.45]),
          PageBreak()]

story += [H1("3. Audio Intake"),
          T(["Aspect", "Design"],
            [["Client capture", "Push-to-talk; MediaRecorder WebM/Opus at 16 kHz mono, 24 kbps; recording stops at 60 s with a visible timer; iOS Safari records M4A (AAC)"],
             ["Upload", "API-15-001 with purpose ASSISTANT_AUDIO, then API-15-002; media-service checks size and type (VOX_AUDIO_INVALID, PLT_PAYLOAD_TOO_LARGE)"],
             ["Accepted (BR-VOX-001)", "Exactly one audio stream, as a container and codec pair: WebM + Opus, WAV + PCM, M4A + AAC. Checking the container alone is not enough, because WebM can carry other codecs (Section 13)"],
             ["Limits", "≤ 5 MB; ≤ 60 s total (measured duration up to 60.5 s accepted for codec padding, BR-VOX-001); ≥ 1 s of speech after silence trimming"],
             ["Normalisation", "ffmpeg: trim leading and trailing silence (−45 dB, 0.2 s), dynamic loudness normalisation, downmix to mono, resample to 16 kHz, 16-bit PCM"],
             ["Refusal", "VOX_AUDIO_INVALID (422) with a reason (unsupported_format, too_long, too_short, too_large, unreadable); the client keeps the typed-input box focused (FR-VOX-007)"],
             ["Retention", "Question audio kept 30 days, then deleted with its media object (AGN-DOC-09 retention)"]],
            [0.2, 0.8], bold_first=True),
          H1("4. Language Identification"),
          T(["Input", "Method", "Decision (BR-VOX-003)"],
            [["Speech", "Whisper small (MDL-04E) language detection on the first 30 s, restricted to probabilities for en, hi, kn, te, ta and their common confusions (mr, ur, ml)",
              "Use the detected language if probability ≥ 0.80 and it is supported; else the client hint (UI language) if it scores ≥ 0.2; else the profile language. All three values logged"],
             ["Typed text", "Unicode script of the letters: Devanagari → hi, Kannada → kn, Telugu → te, Tamil → ta",
              "Script decides directly; mixed scripts use the majority script"],
             ["Latin-script text", "English versus romanised Indic: share of words found in an English word list",
              "≥ 60% English words → en; otherwise the profile language, with a prompt to type in their script or use voice (OQ-VOX-04)"]],
            [0.15, 0.45, 0.4]),
          P("Urdu speech is usually detected as Hindi-like and Marathi shares the Devanagari script; both fall to the profile "
            "language rule, which is the intended behaviour for unsupported languages.", "small"),
          PageBreak()]

story += [H1("5. Speech-to-Text"),
          T(["Aspect", "English", "Hindi, Kannada, Telugu, Tamil"],
            [["Model", "MDL-04E Whisper small (CTranslate2 int8, faster-whisper)", "MDL-04 IndicConformer 600M multilingual (ONNX, fp32; int8 evaluated, OQ-VOX-01)"],
             ["Decoding", "Beam 5, temperature fallback off, VAD filter on, no timestamps", "CTC greedy as baseline; RNNT decoder evaluated for accuracy against latency"],
             ["Long audio", "30 s windows with VAD-based cuts", "Whole utterance (≤ 60 s)"],
             ["Confidence", "Duration-weighted exp(average log-probability), reduced when no-speech probability > 0.5", "Mean of the maximum posterior over non-blank frames"],
             ["Post-processing", "Unicode NFC; glossary alias correction (Section 7)", "Unicode NFC; glossary alias correction; no punctuation restoration (not needed by the assistant)"]],
            [0.16, 0.42, 0.42], bold_first=True),
          H2("5.1 Transcript confirmation"),
          P("When confidence is below vox.stt.min_confidence (0.70, BR-VOX-002), the meta event carries "
            "needs_confirmation = true and the transcript (AGN-DOC-06 §6.1). The graph stops before any search (AGN-DOC-14 §5). "
            "The client shows the transcript in an editable box with Confirm and Type instead; the confirmed text is sent "
            "as a text ask with input_mode VOICE retained for analytics (FR-VOX-006). The threshold is tuned in Section 11."),
          H1("6. Translation"),
          T(["Aspect", "Design"],
            [["Model", "MDL-05 IndicTrans2 distilled 200M, two directions (en→Indic, Indic→en), CTranslate2 int8"],
             ["Language tags", "eng_Latn, hin_Deva, kan_Knda, tel_Telu, tam_Taml"],
             ["Pre and post-processing", "IndicTransToolkit processor (normalisation, script handling, entity placeholders)"],
             ["Unit of work", "One sentence at a time (sentence splitter handles . ? ! and the danda); batches of up to 16 sentences; beam 4; at most 256 tokens per sentence"],
             ["Indic to Indic", "Pivots through English (FR-VOX-003); the response sets pivoted = true"],
             ["Glossary", "Terms masked before translation and replaced with the approved term afterwards (Section 7)"],
             ["Cache", "agn:speech:tr:<model>:<src>:<tgt>:<sha256(text)>, 30 days (AGN-DOC-11); the model segment is the model revision plus the glossary version, so a glossary change never serves stale terms"],
             ["Callers", "Assistant question and answer sentences (AGN-DOC-14 §8), community post translation (FR-COM-011, API-11-007), diagnosis guidance"],
             ["Failure", "Caller receives PLT_SERVICE_UNAVAILABLE and shows the original text with a notice"]],
            [0.2, 0.8], bold_first=True),
          PageBreak()]

story += [H1("7. Agricultural Glossary"),
          P("The glossary (FR-VOX-005) keeps crop, disease, input and unit names identical across translation, speech and "
            "safety matching. It is a versioned YAML file in the speech-language-service repository, loaded at start-up."),
          T(["Field", "Meaning"],
            [["term_en", "Canonical English term, for example late blight, mancozeb, quintal"],
             ["category", "crop, disease, pest, input, pesticide, unit, practice"],
             ["hi, kn, te, ta", "Approved term in each language and script"],
             ["aliases", "Spoken and regional variants per language; used to correct transcripts and to match safety terms"],
             ["codes", "Crop and disease codes from AGN-DOC-08 reference data, linking the glossary to tagging (AGN-DOC-14 §3)"],
             ["status", "banned or restricted for pesticides, taken from the safety document (BR-AST-003)"]],
            [0.2, 0.8]),
          T(["Mechanism", "Design"],
            [["Masking", "Before en→Indic translation, glossary terms are replaced by tags <g1>, <g2> …; after translation each tag is replaced by the approved term"],
             ["Lost tag", "If the model drops a tag, the sentence is translated again without masking and checked for the approved term; a miss is logged as glossary_unverified for review"],
             ["Transcript correction", "Alias matches in transcripts are replaced by the canonical term in that language"],
             ["Governance", "Changes by pull request with review by a native speaker for each language touched; semantic version bump; the scope's 6 crops, 22 disease classes and their recommended inputs must be covered before release 1.0"],
             ["Coverage check", "CI test: every crop and disease code in reference data has an entry in all five languages"]],
            [0.2, 0.8], bold_first=True),
          H1("8. Text-to-Speech"),
          T(["Aspect", "Design"],
            [["Model", "MDL-06 Indic Parler-TTS (PyTorch, CPU, fp32), loaded on first use and unloaded after 10 minutes idle (AGN-DOC-13 §7); concurrent first requests share one load"],
             ["Voice", "One named speaker per language from the model card's recommended list, chosen in the listening test; description prompt fixed per language (clear, moderate pace, close microphone, no background noise)"],
             ["Speech text", "Citation markers removed; units expanded from the glossary (2.5 g → grams; per qtl → per quintal); numbers spelled out where a reviewed speller exists (en, kn, te through num2words); Hindi and Tamil need their own spellers (OQ-VOX-02)"],
             ["Unit of work", "One sentence at a time, so the first sentence plays while later ones are generated"],
             ["Output", "Opus 24 kbps mono, stored in bucket tts-cache through media-service; the client receives a signed URL"],
             ["Cache", "agn:speech:tts:<model>:<lang>:<voice>:<sha256(text)> → media_id, 30 days; identical guidance sentences are synthesised once"],
             ["Endpoints", "API-04-006 spoken answer, API-08-004 spoken guidance"],
             ["Failure", "PLT_SERVICE_UNAVAILABLE; the client hides the play control and keeps the text (FR-VOX-007)"]],
            [0.17, 0.83], bold_first=True),
          PageBreak()]

story += [H1("9. Failure Handling"),
          T(["Failure", "Detected by", "User sees"],
            [["Audio refused", "Intake (BR-VOX-001)", "Reason and the typed-input box"],
             ["Speech-to-text unavailable or times out (15 s)", "assistant-service gRPC deadline", "\u201cVoice is unavailable, please type your question\u201d"],
             ["Low confidence", "BR-VOX-002", "Editable transcript to confirm"],
             ["Uncertain language", "BR-VOX-003", "Answer in the profile language, with a language switcher"],
             ["Translation unavailable", "Caller", "Original text with a notice; assistant sends English sentences with a notice (AGN-DOC-14 §8)"],
             ["Speech synthesis unavailable", "Caller", "Text only; play control hidden"],
             ["Language below quality target", "Evaluation (Section 11)", "\u201cVoice in this language is in beta\u201d label; text input promoted (AGN-DOC-02 §3 rule)"]],
            [0.3, 0.27, 0.43]),
          H1("10. Configuration"),
          T(["Key", "Default", "Source"],
            [["vox.audio.max_seconds", "60", "BR-VOX-001"], ["vox.audio.max_size", "5 MB", "BR-VOX-001"], ["vox.audio.formats", "WebM/Opus, WAV, M4A", "BR-VOX-001"],
             ["vox.audio.min_speech_seconds", "1", "This document"], ["vox.stt.min_confidence", "0.70 (initial)", "BR-VOX-002"],
             ["vox.langid.min_probability", "0.80", "BR-VOX-003"], ["vox.stt.timeout_s", "15", "This document"],
             ["vox.tts.idle_unload_s", "600", "AGN-DOC-13 §7"], ["vox.tts.bitrate", "24 kbps", "This document"],
             ["vox.<lang>.beta_label", "false", "Set from evaluation (Section 11)"]],
            [0.38, 0.27, 0.35]),
          PageBreak()]

story += [H1("11. Evaluation and Quality Targets"),
          H2("11.1 Test sets"),
          T(["Set", "Languages", "Use", "Licence"],
            [["FLEURS test split", "en, hi, kn, te, ta", "Read-speech WER and CER; language ID", "CC-BY-4.0"],
             ["IndicVoices test subset", "hi, kn, te, ta", "Natural, accented speech from many districts", "CC-BY-4.0"],
             ["AgroNova farmer questions", "All five, 100 utterances each", "Domain speech: recorded by consenting volunteers in quiet and field noise, transcribed by native speakers", "Project-owned"],
             ["FLORES-200 devtest", "All pairs with en", "General translation quality (chrF++)", "CC-BY-SA-4.0"],
             ["AgroNova agricultural sentences", "All pairs with en, 200 sentences", "Domain translation and glossary accuracy", "Project-owned"],
             ["Listening set", "All five, 30 sentences", "TTS listening test", "Project-owned"]],
            [0.24, 0.18, 0.4, 0.18]),
          P("Public sets are used for evaluation only. Short-utterance language ID is measured on 2–5 s clips cut from the domain set.", "small"),
          H2("11.2 Targets (fixing NFR-VOX-AIQ-001)"),
          T(["Metric", "Target", "Measured on"],
            [["Word error rate, English and Hindi", "≤ 15% en; ≤ 20% hi", "Domain set"],
             ["Character error rate, Kannada, Telugu, Tamil", "≤ 12%", "Domain set (CER is primary for these languages because words are long and agglutinative)"],
             ["Language ID accuracy, clips ≥ 3 s", "≥ 95%", "Domain clips"],
             ["Confirmation catch rate", "Confirmation asked for ≥ 90% of utterances with WER > 30%, and ≤ 25% of all utterances", "Domain set; sets vox.stt.min_confidence"],
             ["chrF++, en → Indic / Indic → en", "≥ 45 / ≥ 55", "Domain sentences; FLORES reported alongside"],
             ["Glossary term accuracy", "≥ 98% of glossary terms rendered as approved", "Domain sentences"],
             ["TTS listening score", "Mean ≥ 3.5 of 5 from 5 native listeners", "Listening set"],
             ["TTS intelligibility", "Round-trip CER (speech-to-text on synthesised audio) ≤ 15%", "Listening set"]],
            [0.34, 0.36, 0.3]),
          P("A language missing a target keeps working with the beta label (Section 9). Results are logged to MLflow "
            "with the model revision and glossary version; the promotion gate of AGN-DOC-13 §10 requires no regression on "
            "any language.", "small"),
          PageBreak()]

story += [H1("12. Latency Budget"),
          T(["Stage (30 s question, NFR-VOX-PERF-001 p95 < 10 s)", "Budget"],
            [["Fetch audio from media-service", "0.2 s"], [f"Intake and normalisation (measured median {INTAKE_MEDIAN_S} s)", "0.6 s"],
             ["Language ID (Whisper encoder, 30 s)", "1.0 s"], ["Speech-to-text, IndicConformer fp32", "4.5 s"],
             ["Confidence, alias correction", "0.1 s"], ["<b>Total</b>", "<b>6.4 s (headroom 3.6 s)</b>"]],
            [0.7, 0.3]),
          P("For TTS the target is p95 < 6 s to the first sentence's audio when the model is loaded, and < 25 s on a cold "
            "load; both are confirmed by the benchmarks in AGN-DOC-13 §11 (OQ-VOX-03).", "small"),
          H1("13. Prototype Validation"),
          P("The intake, language rules, confidence, glossary protection, sentence splitting, speech text and on-demand "
            "model slot were implemented in proto/voice_pipeline.py and tested with real ffmpeg processing of generated "
            "audio and stub models (proto/test_voice.py). Intake of a 30 s WebM/Opus clip took a median of "
            f"{INTAKE_MEDIAN_S} s on a 2-core container."),
          T(["Check", "Ref", "Result", "Detail"],
            [[r["test"], r["ref"], "Pass" if r["ok"] else "Fail", r["detail"]] for r in VR], [0.33, 0.17, 0.1, 0.4]),
          P(f"{sum(r['ok'] for r in VR)} of {len(VR)} pass. Findings applied: (1) ffprobe names WebM \u201cmatroska,webm\u201d, so the "
            "format check uses container and codec pairs, which also refuses WebM carrying a non-Opus codec; "
            "(2) units without a number (\u201cper qtl\u201d) are expanded; (3) the number speller library lacks Hindi and Tamil, "
            "and its Kannada and Telugu output needs native-speaker review before use (OQ-VOX-02).", "small"),
          H1("14. Open Questions"),
          T(["ID", "Question", "Resolved in"],
            [["OQ-VOX-01", "IndicConformer int8 accuracy versus fp32", "Domain-set WER/CER comparison"],
             ["OQ-VOX-02", "Number spellers for Hindi and Tamil; review of Kannada and Telugu output", "Native-speaker review before release 1.0"],
             ["OQ-VOX-03", "Parler-TTS latency on CPU versus Apple GPU (MPS)", "AGN-DOC-13 §11 benchmarks"],
             ["OQ-VOX-04", "Detecting romanised Hindi, Kannada, Telugu and Tamil", "After the first beta, from logged inputs"],
             ["OQ-BR-01", "Tuned vox.stt.min_confidence", "Section 11.2 confirmation catch rate"],
             ["OQ-SEQ-01", "Generate-then-translate versus direct generation", "AGN-DOC-14 §8"]],
            [0.13, 0.55, 0.32])]

assert VP.MAX_S == 60 and VP.MAX_BYTES == 5 * 1024 * 1024 and VP.STT_MIN == 0.70 and VP.LID_MIN == 0.80   # matches BR-VOX-001..003
for m in ("MDL-04", "MDL-04E", "MDL-05", "MDL-06"): assert m in MODELS

if MAIN:
    build(doc, story)
    print("ok")

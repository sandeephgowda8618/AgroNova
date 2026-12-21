import sys, json, os, math
from agn_style import *
from registry import SERVICES, EVENTS
import datamodel as dm
from reportlab.graphics.shapes import Drawing, Rect, String, Line, Polygon
from reportlab.platypus import Flowable

MAIN = __name__ == "__main__"
OUT = sys.argv[1] if MAIN else "/tmp/_unused12.pdf"
doc = AGNDoc(OUT, "AGN-DOC-12", "In-App Messaging and\nNotifications Design", "1.1", "20 December 2026", "Baseline")
HERE = os.path.dirname(os.path.abspath(__file__))
MR = json.load(open(os.path.join(HERE, "messaging_results.json")))
M = lambda s: f"<font name='Mono' size='7.2'>{s}</font>"

# event -> (notification type, recipient field, collapse key, template key)
NOTIF = {
    "market.alert.triggered.v1": ("PRICE_ALERT", "user_id", "—", "notif.price_alert"),
    "community.comment.created.v1": ("REPLY", "post_author_id, parent_author_id (not the commenter)", "post:&lt;post_id&gt;", "notif.reply"),
    "community.answer.verified.v1": ("VERIFICATION", "post_author_id, comment_author_id", "—", "notif.answer_verified"),
    "community.content.moderated.v1": ("MODERATION", "author_id", "—", "notif.moderation.&lt;action&gt;"),
    "identity.verification.decided.v1": ("VERIFICATION", "user_id", "—", "notif.verification.&lt;decision&gt;"),
    "disease.diagnosis.completed.v1": ("DIAGNOSIS", "user_id", "—", "notif.diagnosis.&lt;outcome&gt;"),
    "dealer.review.created.v1": ("REPLY", "dealer's user (looked up from dealer_id in the event's replica data)", "dealer:&lt;dealer_id&gt;", "notif.review"),
    "messaging.message.sent.v1": ("MESSAGE", "offline_recipient_ids", "&lt;conversation_id&gt;", "notif.message"),
}
consumed = [e for e, v in EVENTS.items() if "SVC-14" in v[2] and e not in ("profile.profile.updated.v1", "identity.user.deleted.v1")]
assert set(consumed) == set(NOTIF), set(consumed) ^ set(NOTIF)
for e, v in NOTIF.items(): assert v[0] in dm.ENUMS["notification_type"]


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


def arrow(d, x1, y1, x2, y2, col=GREY, dashed=False, label=None):
    ln = Line(x1, y1, x2, y2, strokeColor=col, strokeWidth=0.8)
    if dashed: ln.strokeDashArray = [3, 2]
    d.add(ln); a = math.atan2(y2 - y1, x2 - x1); L = 4.5
    d.add(Polygon([x2, y2, x2 - L*math.cos(a - .4), y2 - L*math.sin(a - .4), x2 - L*math.cos(a + .4), y2 - L*math.sin(a + .4)], fillColor=col, strokeColor=col))
    if label: d.add(String((x1 + x2)/2, (y1 + y2)/2 + 3, label, fontName="Sans", fontSize=5.8, fillColor=col, textAnchor="middle"))


def box(d, x, y, w, h, t1, t2=None, fill=GREEN_L, stroke=GREEN):
    d.add(Rect(x, y, w, h, rx=3, ry=3, fillColor=fill, strokeColor=stroke, strokeWidth=0.8))
    d.add(String(x + w/2, y + h/2 + (2 if t2 else -2.5), t1, fontName="Sans-Bold", fontSize=6.6, fillColor=INK, textAnchor="middle"))
    if t2: d.add(String(x + w/2, y + h/2 - 7, t2, fontName="Sans", fontSize=5.6, fillColor=GREY, textAnchor="middle"))


def component_diagram():
    d = Drawing(480, 250)
    BLUE = colors.HexColor("#2F5D8A")
    box(d, 10, 200, 80, 32, "Client A", "WebSocket", fill=colors.white, stroke=EARTH)
    box(d, 10, 20, 80, 32, "Client B", "WebSocket", fill=colors.white, stroke=EARTH)
    box(d, 130, 190, 110, 44, "messaging hub A", "api process (HTTP + /ws)")
    box(d, 130, 14, 110, 44, "messaging hub B", "api process (HTTP + /ws)")
    box(d, 130, 104, 110, 40, "Redis pub/sub", "conv / user channels", fill=colors.white, stroke=GREY)
    box(d, 280, 190, 90, 40, "agn_messaging", "messages · watermarks", fill=colors.white, stroke=GREY)
    box(d, 280, 104, 90, 40, "Kafka", "message.sent · created", fill=colors.white, stroke=GREY)
    box(d, 395, 104, 80, 40, "notification-", "service (worker)")
    box(d, 280, 14, 90, 40, "messaging worker", "transcripts · replicas")
    box(d, 395, 14, 80, 40, "speech-language", "Transcribe (gRPC)", fill=colors.HexColor("#F1EEE6"), stroke=EARTH)
    arrow(d, 90, 216, 130, 216, label="frames"); arrow(d, 130, 32, 90, 32, label="frames")
    arrow(d, 185, 190, 185, 144, label="publish"); arrow(d, 185, 104, 185, 58, label="deliver")
    arrow(d, 240, 212, 280, 212, label="tx"); arrow(d, 325, 190, 325, 144, dashed=True, col=BLUE, label="outbox")
    arrow(d, 370, 124, 395, 124, dashed=True, col=BLUE); arrow(d, 395, 116, 370, 116, dashed=True, col=BLUE)
    arrow(d, 325, 104, 325, 54, dashed=True, col=BLUE, label="consume")
    arrow(d, 370, 34, 395, 34, label="gRPC")
    arrow(d, 280, 40, 240, 40, label="transcript")
    return d


story = [SP(1)]
story += toc()
story += [H1("1. Document Control"),
          H2("1.1 Version history"),
          T(["Version", "Date", "Author", "Change"],
            [["1.0", "20 Dec 2026", "AgroNova Engineering", f"Baseline: hub, connection life cycle, sending, receipts, fan-out, offline handling, groups, voice notes, edits, permissions, expert suggestions, notification pipeline; design validated by a prototype ({sum(x['ok'] for x in MR)} of {len(MR)} end-to-end tests)"],
             ["1.1", "20 Dec 2026", "AgroNova Engineering", "user_directory maintenance: per-producer versions and tombstones (AGN-DOC-18)"]],
            [0.1, 0.15, 0.22, 0.53]),
          H2("1.2 Purpose and scope"),
          P("This document designs module M6: one-to-one and group conversations between farmers, experts and dealers "
            "inside AgroNova (replacing WhatsApp, AGN-DOC-01 D-02), and in-app notifications. It covers FR-MSG-001 to 015, "
            "FR-DIS-008, FR-DLR-007 and BR-MSG-001 to 008, using the contracts of AGN-DOC-06, the tables of AGN-DOC-09 and "
            "the queries of AGN-DOC-10."),
          H2("1.3 Related documents"),
          T(["Document", "Relationship"],
            [["AGN-DOC-04", "BR-MSG-001 to 008, BR-VOX-001, BR-DIS-001"],
             ["AGN-DOC-05", "SVC-13, SVC-14, ADR-009 (hub), ADR-015 (user_directory)"],
             ["AGN-DOC-06", "API-13-*, API-14-*, WebSocket protocol §6.2, events §8"],
             ["AGN-DOC-07", "SD-07, ST-03, ST-04"],
             ["AGN-DOC-10, 11", "Q-MSG-001 to 013, Redis keys and channels, topics"]],
            [0.25, 0.75]),
          PageBreak()]

story += [H1("2. Components"),
          Fig(component_diagram(), "Figure 2.1 — Messaging and notification components (two hub replicas shown)"),
          T(["Component", "Process", "Responsibilities"],
            [["Messaging hub", "messaging-service api", "REST endpoints API-13-001 to 012; WebSocket /ws (API-13-013); permission checks; storing messages; receipts; Redis fan-out; resume"],
             ["Messaging worker", "messaging-service worker", "Voice-note transcription; maintaining user_directory from identity and profile events; forwarding notification.notification.created.v1 to user channels; nightly expert reply-time statistics"],
             ["Notification worker", "notification-service worker", "Turning domain events into notifications: recipients, preferences, language, collapsing, de-duplication; publishing notification.notification.created.v1"],
             ["Notification API", "notification-service api", "API-14-001 to 006: list, mark read, unread count, preferences"]],
            [0.2, 0.22, 0.58], bold_first=True),
          PageBreak()]

story += [H1("3. Connection Life Cycle"),
          T(["Step", "Behaviour"],
            [["Connect", "wss://&lt;host&gt;/ws?token=&lt;access token&gt; through the gateway, which validates the JWT and redacts the token from access logs. The hub registers the socket, sets agn:messaging:presence:&lt;user&gt; = replica id (TTL 60 s)"],
             ["Resume", "The client sends hello with its last seen seq per conversation (stored in IndexedDB); the hub replays later messages in order (Q-MSG-005, up to 500 per conversation, then the client pages with API-13-005)"],
             ["Heartbeat", "Server ping every 25 s; each pong refreshes presence. Two missed pongs close the socket; presence then expires within 60 s"],
             ["Token expiry", "At access-token expiry (15 min, BR-IDN-003) the hub closes with code 4001; the client refreshes the token and reconnects, and hello makes the switch invisible"],
             ["Reconnect", "Exponential backoff with jitter: 1, 2, 4, 8, 16, 30 s (cap); any replica may accept the reconnect because all state is in PostgreSQL and Redis"],
             ["Fallback", "If WebSocket cannot connect three times, the client polls API-13-001 and API-13-005 every 10 s and sends with API-13-006 until a socket succeeds"],
             ["Multiple devices", "A user may hold several sockets; all receive frames for that user"]],
            [0.17, 0.83], bold_first=True),
          H2("3.1 Close codes"),
          T(["Code", "Meaning", "Client action"],
            [["1000", "Normal close", "None"], ["1001", "Replica shutting down", "Reconnect immediately (another replica)"],
             ["4001", "Access token expired", "Refresh token, reconnect"], ["4003", "Account suspended or deleted", "Show message; do not reconnect"],
             ["4008", "Frame rate limit exceeded (BR-MSG-004)", "Back off 60 s"], ["4400", "Malformed frames", "Report error; reconnect once"]],
            [0.12, 0.45, 0.43]),
          PageBreak()]

story += [H1("4. Sending a Message"),
          T(["Step", "What happens", "Reference"],
            [["1", "Client assigns client_message_id (UUID), shows the message as sending and stores it in its local outbox", "FR-MSG-006"],
             ["2", "Hub checks the sender is a participant, not suspended, not blocked by a recipient, and within the per-minute limit", "BR-MSG-001, 004, 006; Q-MSG-008"],
             ["3", "Hub looks for an existing message with the same client_message_id; if found, it re-sends the original ack", "Q-MSG-002"],
             ["4", "One transaction: increment conversation last_seq (row lock serialises senders), insert the message, advance the sender's own watermarks, write the outbox row", "Q-MSG-003; ADR-005"],
             ["5", "Hub acks the sender with message_id and seq (state SENT) and publishes the frame on agn:messaging:conv:&lt;id&gt; with the recipient list", "AGN-DOC-06 §6.2; ADR-009"],
             ["6", "Every replica delivers the frame to its local sockets of those recipients", "§6"],
             ["7", "The relay publishes messaging.message.sent.v1 listing offline recipients (no presence key); notification-service notifies them", "§11"]],
            [0.06, 0.66, 0.28]),
          H2("4.1 Ordering"),
          P("Sequence numbers are assigned under the conversation row lock, so they are unique and increasing within a "
            "conversation. A gap appears only when two identical retries race; clients treat seq as an order, not a count. "
            "Clients render by seq, never by arrival time."),
          H1("5. Receipts"),
          P("Receipts are per-participant watermarks (last_delivered_seq, last_read_seq), not rows per message (AGN-DOC-08 "
            "§17). A delivered or read frame with up_to_seq moves the watermark forward with greatest(); a lower value changes "
            "nothing and is not broadcast (BR-MSG-005, Q-MSG-007). For a sender, a message is DELIVERED or READ for a recipient "
            "when its seq ≤ that recipient's watermark. In groups the sender sees delivered-to-all when every other "
            "participant's last_delivered_seq ≥ seq, and read-by-n as the count with last_read_seq ≥ seq. Unread count per "
            "conversation = last_seq − last_read_seq; own messages never count because sending advances the sender's watermarks."),
          PageBreak()]

story += [H1("6. Fan-out Across Replicas"),
          P("Each hub replica subscribes to the pattern agn:messaging:conv:* and agn:messaging:user:*. Published frames carry "
            "the list of intended recipients; a replica forwards a frame only to recipients with a socket on that replica. "
            "Redis pub/sub is fire-and-forget: if a replica misses a frame (restart, Redis blip), the recipient still gets the "
            "message from PostgreSQL on its next hello or page, so pub/sub affects latency, never correctness."),
          T(["Channel", "Frames"],
            [[M("agn:messaging:conv:&lt;conversation_id&gt;"), "message, receipt, message_updated"],
             [M("agn:messaging:user:&lt;user_id&gt;"), "notification (from notification.notification.created.v1), transcript"]],
            [0.45, 0.55]),
          H1("7. Offline Messages and Client Outbox"),
          P("<b>Decision (resolves OQ-API-01):</b> the server keeps no separate offline queue; PostgreSQL is the queue. The web "
            "client keeps its own small outbox in IndexedDB for messages typed while offline or not yet acknowledged, and "
            "re-sends them in order with their original client_message_id after reconnecting. Server-side idempotency (step 3) "
            "makes re-sending safe. Messages for an offline recipient wait in PostgreSQL and arrive on hello; a notification "
            "tells the recipient they are waiting."),
          H1("8. Group Conversations"),
          T(["Rule", "Detail"],
            [["Who creates", "Experts and Administrators (BR-MSG-002); creator becomes OWNER"],
             ["Size", "Up to 50 participants, up to 3 ADMINs; a user can be in at most 20 groups"],
             ["Membership changes", "OWNER or ADMIN adds or removes participants (API-13-004); removal sets left_at; removed users keep history up to their removal and receive nothing newer"],
             ["Messages", "Same send path as direct conversations; fan-out to all current participants"],
             ["Membership notices", "Rendered by clients from participant changes, not stored as messages (no SYSTEM message type)"]],
            [0.22, 0.78], bold_first=True),
          PageBreak()]

story += [H1("9. Message Types"),
          T(["Type (wire)", "Content", "Rules"],
            [["text", "text ≤ 4,000 characters", "BR-MSG-004"],
             ["image", "media_id (purpose MESSAGE_IMAGE)", "Uploaded through media-service; JPEG/PNG, BR-DIS-001 limits, EXIF stripped"],
             ["voice", "media_id (purpose VOICE_NOTE), 1–60 s", "BR-VOX-001; transcribed asynchronously (§10)"],
             ["diagnosis_share", "card {diagnosis_id, crop, top_class, probability, outcome, image media_id}", "Sent from UC-DIS-03; recipient opens the diagnosis read-only"],
             ["dealer_card", "card {dealer_id, shop_name, categories, district}", "Posted when a farmer contacts a dealer (UC-DLR-04)"]],
            [0.16, 0.42, 0.42]),
          H1("10. Voice Notes"),
          T(["Step", "Detail"],
            [["1", "Client records and uploads audio (purpose VOICE_NOTE) and sends a voice message with media_id"],
             ["2", "The messaging worker consumes its own messaging.message.sent.v1 for voice messages and calls speech-language Transcribe (deadline 10 s, 3 retries with backoff)"],
             ["3", "It stores transcript and language on the message and publishes messaging.message.transcribed.v1"],
             ["4", "The hub pushes a transcript frame to the conversation's participants"],
             ["5", "A reader whose language differs taps Translate; the client calls speech translation through the messaging API and the result is cached by speech-language (agn:speech:tr:*)"],
             ["Failure", "After retries the voice note simply has no transcript; nothing blocks the conversation (NFR-PLT-REL-004)"]],
            [0.1, 0.9]),
          H1("11. Edits, Deletes and Blocks"),
          T(["Action", "Rule", "Effect"],
            [["Edit", "Sender, within 15 minutes (BR-MSG-003)", "Previous text saved in message_edits (90 days); status EDITED; message_updated frame"],
             ["Delete for everyone", "Sender, within 60 minutes", "Content replaced by a tombstone; status DELETED; message_updated frame"],
             ["Delete for me", "Any time", "Client-side hide; no server change"],
             ["Block", "Any user (BR-MSG-006)", "blocks row; new direct messages and conversations refused with MSG_NOT_PERMITTED; existing history kept; blocked user's messages hidden for the blocker in shared groups"]],
            [0.18, 0.32, 0.5]),
          PageBreak()]

story += [H1("12. Permissions"),
          P("BR-MSG-001 is checked when a conversation is created (API-13-002) and on every send, using the local "
            "user_directory replica (ADR-015) so no synchronous call is needed. The replica is updated from identity.* and "
            "profile.profile.updated.v1 within seconds; each event carries its producer's full fields and version, and is "
            "applied only if newer than identity_version or profile_version, so delivery order never matters (AGN-DOC-18); a suspended user (status SUSPENDED) cannot send even before tokens "
            "expire, because suspension revokes tokens and also reaches the replica."),
          T(["Check", "Data", "Refusal"],
            [["Sender and recipient roles allow the pair", "user_directory.roles", "MSG_NOT_PERMITTED"],
             ["Dealer → farmer only if the farmer started a conversation", "conversations.created_by for the direct_key", "MSG_NOT_PERMITTED"],
             ["Neither side blocked the other", "blocks", "MSG_NOT_PERMITTED (same code, does not reveal the block)"],
             ["Sender is a current participant", "participants.left_at IS NULL", "PLT_FORBIDDEN"],
             ["Sender active", "user_directory.status = ACTIVE", "PLT_FORBIDDEN"]],
            [0.4, 0.3, 0.3]),
          H1("13. Expert Suggestions"),
          P("For Ask an expert (UC-DIS-03, UC-AST-01 fallback), messaging-service returns up to 5 verified experts "
            "(BR-MSG-008): candidates come from profile-service ListExperts (Q-IDN-008) for the crop; they are ordered by same "
            "district, same state, then median first-reply time over 30 days. The reply time is computed nightly per expert "
            "with Q-MSG-013 and stored in user_directory.median_first_reply_s, so ranking needs no heavy query at request time. "
            "The farmer always picks; nothing is sent automatically."),
          PageBreak()]

story += [H1("14. Notification Pipeline"),
          T(["Stage", "Rule"],
            [["Consume", "notification-service consumes the events below (one consumer group per producer domain, AGN-DOC-11)"],
             ["De-duplicate", "processed_events per CloudEvents id (Q-PLT-002) and UNIQUE (user_id, source_event_id)"],
             ["Resolve recipients", "From the event payload; never notify the actor of their own action"],
             ["Preferences", "Skip if the user disabled that type; MODERATION and SECURITY cannot be disabled (BR-MSG-007)"],
             ["Language", "From user_directory.language; title and body rendered from message templates (i18n keys) in en, hi, kn, te, ta"],
             ["Collapse", "Where a collapse key exists, one unread row per user and key; further events increment count and replace the body (Q-MSG-010)"],
             ["Publish", "Insert notification and outbox row in one transaction; relay publishes notification.notification.created.v1; the messaging worker forwards it to agn:messaging:user:&lt;id&gt;; badges update in real time"],
             ["Retention", "90 days (BR-MSG-007)"]],
            [0.2, 0.8], bold_first=True),
          H2("14.1 Event-to-notification mapping"),
          T(["Event", "Type", "Recipients", "Collapse key", "Template"],
            [[M(e), v[0], v[1], v[2], M(v[3])] for e, v in NOTIF.items()], [0.27, 0.13, 0.27, 0.14, 0.19]),
          P("profile.profile.updated.v1 and identity.user.deleted.v1 are also consumed, to maintain user_directory and to "
            "delete a deleted user's notifications; they create no notifications.", "small"),
          H2("14.2 Message notifications"),
          P("Only offline recipients are notified about messages: an online user already receives the message frame and an "
            "unread badge, and the client shows an in-app toast for messages in conversations other than the one on screen. "
            "This realises the BR-MSG-007 rule that no message notification is created while the recipient is viewing the "
            "conversation, conservatively: no notification while the recipient is online at all."),
          PageBreak()]

story += [H1("15. Failure Handling"),
          T(["Failure", "Effect", "Recovery"],
            [["Hub replica crashes", "Its sockets drop", "Clients reconnect to another replica; hello replays missed messages"],
             ["Redis unavailable", "No cross-replica push; presence unknown (all treated offline → notifications sent)", "Clients still receive on hello and polling; when Redis returns, push resumes"],
             ["Kafka unavailable", "Outbox rows accumulate; no notifications or transcripts", "Relay drains the outbox when Kafka returns; nothing lost"],
             ["PostgreSQL unavailable", "Sends fail with PLT_SERVICE_UNAVAILABLE; client keeps them in its outbox", "Client re-sends after reconnect; idempotency prevents duplicates"],
             ["speech-language unavailable", "Voice notes without transcripts", "Worker retries; then gives up silently"],
             ["notification-service down", "No new notifications", "Events wait in Kafka; processed on restart"]],
            [0.22, 0.4, 0.38]),
          H1("16. Prototype Validation"),
          P("A prototype hub (proto/hub.py in the generator folder) implementing the AGN-DOC-06 WebSocket frames with the "
            "AGN-DOC-10 queries was run as two replicas against PostgreSQL 16 and Redis 7 on 20 December 2026 "
            "(proto/test_hub.py). Authentication was simplified to a user parameter; everything else follows this design. "
            "Timings are local and indicative; load targets are verified in AGN-DOC-22."),
          T(["Test", "Ref", "Result", "Detail"], [[x["test"], x["ref"], "Pass" if x["ok"] else "Fail", x["detail"]] for x in MR],
            [0.42, 0.18, 0.08, 0.32]),
          P(f"{sum(x['ok'] for x in MR)} of {len(MR)} pass.", "small"),
          H1("17. Open Questions"),
          T(["ID", "Question", "Status"],
            [["OQ-API-01", "Offline queueing beyond WebSocket resume", "Resolved (§7): client outbox plus server idempotency"],
             ["OQ-MSG-01", "Typing indicators and online status shown to other users", "Deferred; not in AGN-DOC-02"],
             ["OQ-MSG-02", "End-to-end encryption of messages", "Out of scope for 1.0; transport encrypted (TLS)"]],
            [0.13, 0.5, 0.37])]

if MAIN:
    build(doc, story)
    print("ok")

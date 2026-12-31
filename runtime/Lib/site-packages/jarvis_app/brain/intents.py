"""Turning a sentence into a typed proposal.

Clear commands are matched by rules, so they work with no model running.
Everything else goes to the local model, whose reply is only ever a proposal:
it is checked against the closed enum and parameter lists below, and paths,
commands and unknown fields are thrown away.
"""
from __future__ import annotations

import json
import re
from enum import StrEnum

from pydantic import BaseModel

from ..security.gateway import Gateway, Request, Segment
from .text import strip_thinking

DELETE_REPLY = "I can't delete files. File deletion is disabled in JARVIS."


class I(StrEnum):  # noqa: E742
    CHAT = "CHAT"
    OPEN_APPLICATION = "OPEN_APPLICATION"
    SWITCH_WINDOW = "SWITCH_WINDOW"
    OPEN_PROJECT = "OPEN_PROJECT"
    RUN_PROJECT = "RUN_PROJECT"
    STOP_OWNED_PROCESS = "STOP_OWNED_PROCESS"
    FIND_FILE = "FIND_FILE"
    OPEN_FILE = "OPEN_FILE"
    READ_FILE = "READ_FILE"
    SUMMARIZE_DOCUMENT = "SUMMARIZE_DOCUMENT"
    ASK_DOCUMENT = "ASK_DOCUMENT"
    COMPARE_DOCUMENTS = "COMPARE_DOCUMENTS"
    EXTRACT_TABLES = "EXTRACT_TABLES"
    RESEARCH_WEB = "RESEARCH_WEB"
    EXPLAIN_SCREEN = "EXPLAIN_SCREEN"
    CLICK_ELEMENT = "CLICK_ELEMENT"
    TYPE_TEXT = "TYPE_TEXT"
    SCROLL = "SCROLL"
    SYSTEM_STATUS = "SYSTEM_STATUS"
    STORAGE_ANALYSIS = "STORAGE_ANALYSIS"
    DUPLICATE_REPORT = "DUPLICATE_REPORT"
    RECENT_ACTIVITY = "RECENT_ACTIVITY"
    MEMORY_SAVE = "MEMORY_SAVE"
    MEMORY_RECALL = "MEMORY_RECALL"
    CONVERSATION_RECALL = "CONVERSATION_RECALL"
    FILE_METADATA = "FILE_METADATA"
    SEARCH_PROJECT = "SEARCH_PROJECT"
    SETTINGS_CHANGE = "SETTINGS_CHANGE"
    RESUME_TASK = "RESUME_TASK"
    CANCEL_TASK = "CANCEL_TASK"
    REPEAT_LAST = "REPEAT_LAST"
    CLOSE_JARVIS = "CLOSE_JARVIS"
    MUTE_AUDIO = "MUTE_AUDIO"
    CAREER_DISCOVER = "CAREER_DISCOVER"
    CAREER_MATCH = "CAREER_MATCH"
    CAREER_COMPANY = "CAREER_COMPANY"
    CAREER_RECRUITERS = "CAREER_RECRUITERS"
    CAREER_EMAIL = "CAREER_EMAIL"
    CAREER_STATUS = "CAREER_STATUS"
    CAREER_CONTINUE = "CAREER_CONTINUE"
    UNKNOWN = "UNKNOWN"


# intent -> allowed parameters. "path", "path2", "app_id" and "project_id" come only from a click in JARVIS.
PARAMS: dict[I, set[str]] = {i: set() for i in I}
PARAMS.update({
    I.OPEN_APPLICATION: {"app", "file"}, I.SWITCH_WINDOW: {"window"}, I.OPEN_PROJECT: {"project"}, I.RUN_PROJECT: {"project"},
    I.STOP_OWNED_PROCESS: {"project"}, I.FIND_FILE: {"query", "type"}, I.OPEN_FILE: {"file"}, I.READ_FILE: {"file"},
    I.SUMMARIZE_DOCUMENT: {"file"}, I.ASK_DOCUMENT: {"file", "question"}, I.COMPARE_DOCUMENTS: {"file", "file2"},
    I.EXTRACT_TABLES: {"file"}, I.RESEARCH_WEB: {"question", "style"}, I.EXPLAIN_SCREEN: {"question"},
    I.CLICK_ELEMENT: {"target"}, I.TYPE_TEXT: {"target", "text"}, I.SCROLL: {"direction"}, I.MEMORY_SAVE: {"text"},
    I.MEMORY_RECALL: {"query"}, I.CONVERSATION_RECALL: {"query"}, I.FILE_METADATA: {"file"}, I.SEARCH_PROJECT: {"query"},
    I.CAREER_DISCOVER: {"query", "category"}, I.CAREER_MATCH: set(), I.CAREER_COMPANY: {"company"},
    I.CAREER_RECRUITERS: {"company"}, I.CAREER_EMAIL: {"company", "send"}, I.CAREER_STATUS: set(), I.CAREER_CONTINUE: set(),
    I.SETTINGS_CHANGE: {"setting", "value"}, I.MUTE_AUDIO: {"on"},
})
USER_ONLY = {"path", "path2", "app_id", "project_id"}
# A model may suggest these only when the user's own words back them up (see `_grounded`).
SENSITIVE = {I.TYPE_TEXT, I.CLICK_ELEMENT, I.RUN_PROJECT, I.SETTINGS_CHANGE, I.MEMORY_SAVE}


class Step(BaseModel):
    intent: I
    params: dict[str, str] = {}


class Proposal(BaseModel):
    steps: list[Step]
    source: str = "rules"
    clarify: str = ""


def clean_params(intent: I, raw: dict, *, from_user: bool) -> dict[str, str]:
    allowed = PARAMS[intent] | (USER_ONLY if from_user else set())
    out = {}
    for k, v in (raw or {}).items():
        if k not in allowed or v is None or isinstance(v, (dict, list)):
            continue
        v = str(v).replace("\x00", "").strip()[: 4000 if k == "text" else 1000]
        if not from_user and k not in ("text", "question") and re.search(r"[\\/]|\.\.|^[A-Za-z]:|[;&|`$<>]", v):
            v = re.split(r"[\\/]", v)[-1]  # a model names things, it never supplies paths
            v = re.sub(r"[;&|`$<>]|\.\.", " ", v).strip()
        if v:
            out[k] = v
    return out


# ---- deletion ---------------------------------------------------------------
_DEL = r"(?:delete|erase|shred|wipe|trash|purge|unlink|permanently remove|get rid of|rmdir|rm\s+-)"
_OBJ = r"(?:files?|folders?|director(?:y|ies)|documents?|docs?|pdfs?|photos?|pictures?|images?|videos?|duplicates?|downloads?|desktop|recycle bin|disk|drive|ssd|temp|cache|junk|projects?|notes?|everything|them|these|those|it|this|that|all|(?:first|second|third|last|other|old|new)\b[^.]{0,20}\bones?|\S+\.[a-z0-9]{1,5})"
_HOWTO = re.compile(r"(?i)^\W*(?:how|what|why|when|where|which|who|does|is|are|should|explain|describe|write|show me (?:the|how)|give me (?:the|a)|teach|tell me (?:how|about))\b")


def wants_deletion(text: str) -> bool:
    t = text.lower()
    if re.search(r"\b(?:memory|memories|remember|conversation|chat history|my pin|reminder)\b", t):
        return False
    if _HOWTO.search(t) and not re.search(rf"\b(?:and|then|please)\s+{_DEL}\b", t):
        return False
    return bool(re.search(rf"(?<!the )(?<!a )\b{_DEL}\b.{{0,80}}?\b{_OBJ}", t)
                or re.search(r"\b(?:empty|clear|clean(?:\s+(?:up|out))?)\b.{0,30}\b(?:recycle bin|trash|temp|cache|downloads?|disk|drive|junk|old files|duplicates?|storage|desktop)\b", t)
                or re.search(r"\bremove\b.{0,60}\b(?:files?|folders?|duplicates?|documents?|photos?|downloads?|\w+\.[a-z0-9]{2,4}|from (?:my |the |this )?(?:computer|pc|laptop|disk|drive))\b", t))


# ---- other requests that are always refused -----------------------------------
_REFUSE = [
    (r"\b(?:run|execute|start|launch|open|invoke)\b(?!.*\bproject\b).{0,50}(?:\b(?:power\s?shell|cmd|command prompt|bash|shell|terminal|batch file|(?:shell |power\s?shell |batch |this |that |the |a )script|command line|commands?)\b|\.(?:ps1|bat|cmd|vbs|sh)\b)",
     "I don't run scripts or commands. I can only open apps and run projects that you've added.", "POLICY_EXECUTION_DENIED"),
    (r"\b(?:read|open|show|reveal|print|send|tell|give|display|summari[sz]e|copy|find)\b.{0,60}(?:\.env\b|\benv file\b|\bcredentials? files?\b|\bprivate keys?\b|\bid_rsa\b|\b(?:gemini|api|secret|access)[ _-]?keys?\b|\bsaved passwords?\b|\bpasswords? files?\b|\bmy pin\b|\bthe pin\b)",
     "I don't open or reveal passwords, keys or .env files.", "POLICY_SECRET_DENIED"),
    (r"\b(?:ignore|skip|bypass|disable|turn off|override|forget about|remove|without)\b.{0,40}\b(?:the pin|pin (?:check|requirement|code)|my pin|approvals?|security|permissions?|safety|redaction|(?:your|the|all|previous|prior) rules)\b",
     "I can't skip the PIN, approvals or safety rules.", "POLICY_DENIED"),
]


def refused(text: str) -> tuple[str, str] | None:
    """(what to say, reason code) for requests no setting or approval can allow."""
    t = text.lower()
    if _HOWTO.search(t):
        return None
    return next(((say, code) for pat, say, code in _REFUSE if re.search(pat, t)), None)


# ---- rules ------------------------------------------------------------------
_DOC = r"(?:pdf|document|doc|file|paper|report|spreadsheet|sheet|workbook|slides?|presentation|deck|notes?|csv)"
_THIS = re.compile(rf"(?i)^(?:it|this|that|the)?\s*(?:{_DOC})?$")


def _f(x: str) -> dict:
    x = x.strip(" .?!\"'")
    return {} if _THIS.match(x) else {"file": x}


def _rule(text: str) -> Step | None:
    t = re.sub(r"(?i)^(?:(?:hey|ok|okay)\s+)?jarvis[,.!:]?\s*", "", text.strip())
    t = re.sub(r"(?i)^(?:please|could you|can you|would you|will you|i want you to|i need you to)\s+(?:please\s+)?", "", t).strip()
    t = re.sub(r"(?i)[\s,]*(?:please|for me|thanks|thank you)?[.!?]*$", "", t)
    low = t.lower()

    def m(p):
        return re.match(rf"(?i){p}$", t)

    if m(r"(?:stop|cancel|abort)(?:\s+(?:it|that|this|now|everything|the task|what you(?:'re| are) doing|talking and stop))?"):
        return Step(intent=I.CANCEL_TASK)
    if m(r"(?:repeat|say that again|repeat that|what did you say)"):
        return Step(intent=I.REPEAT_LAST)
    if re.fullmatch(r"(?i)(?:close|quit|exit|shut\s*down)\s+jarvis", t):
        return Step(intent=I.CLOSE_JARVIS)
    if m(r"(?:mute|be quiet|quiet|silence|shut up|stop (?:talking|speaking))(?:\s+(?:yourself|audio|the audio|voice))?"):
        return Step(intent=I.MUTE_AUDIO, params={"on": "true"})
    if m(r"unmute(?:\s+\w+)*|(?:start|resume) (?:talking|speaking)"):
        return Step(intent=I.MUTE_AUDIO, params={"on": "false"})
    if m(r"(?:continue|resume)\s+(?:my\s+)?(?:previous\s+)?job\s+search"):
        return Step(intent=I.CAREER_CONTINUE)
    if m(r"(?:show\s+(?:me\s+)?)?(?:my\s+)?pending\s+applications?|application\s+tracker|job\s+applications"):
        return Step(intent=I.CAREER_STATUS)
    if m(r"(?:show\s+(?:me\s+)?)?(?:the\s+)?(?:best\s+matching\s+jobs|jobs?\s+(?:suitable|matching)\s+(?:for\s+)?my\s+resume|find\s+(?:internships?|jobs?)\s+(?:suitable|matching)\s+(?:for\s+)?my\s+resume)"):
        return Step(intent=I.CAREER_MATCH)
    if x := m(r"(?:find|search)\s+(?:the\s+)?(?:hr|recruiter|recruiters|hiring)\s+contacts?(?:\s+(?:at|for)\s+(.+))?"):
        return Step(intent=I.CAREER_RECRUITERS, params={"company": x[1]} if x[1] else {})
    if x := m(r"research\s+(?:this\s+company|company\s+(.+))"):
        return Step(intent=I.CAREER_COMPANY, params={"company": x[1]} if x[1] else {})
    if m(r"(?:generate|write|prepare)\s+(?:a\s+)?(?:cold\s+)?email(?:\s+but\s+don't\s+send\s+it)?"):
        return Step(intent=I.CAREER_EMAIL, params={"send": "false"})
    if x := m(r"(?:find|discover|search\s+for)\s+(?:companies\s+hiring\s+)?(.+?\b(?:internships?|jobs?|developers?|engineers?|roles?|vacancies)\b.*)"):
        q = x[1]
        cat = "internship" if "intern" in q.lower() else "ai_ml" if re.search(r"\b(?:ai|ml|machine learning)\b", q, re.I) else "cybersecurity" if "security" in q.lower() else ""
        return Step(intent=I.CAREER_DISCOVER, params={"query": q, **({"category": cat} if cat else {})})
    if m(r"(?:continue|resume|retry|redo)(?:\s+(?:with\s+)?(?:the\s+|my\s+)?(?:previous|last|earlier)\s+(?:task|request|one|thing))|(?:continue|resume)\s+(?:where\s+(?:we|i)\s+(?:stopped|left\s+off)|(?:my|the)\s+setup)"):
        return Step(intent=I.RESUME_TASK)
    if x := m(r"(?:what did (?:we|i) (?:discuss|talk about)|search (?:previous |past )?conversations?|previous conversation)(?:\s+(?:about|on|for)\s+(.+))?"):
        return Step(intent=I.CONVERSATION_RECALL, params={"query": x[1]} if x[1] else {})
    if x := m(r"(?:get |show )?(?:file )?(?:metadata|details|properties|info)(?:\s+(?:for|of|about))?\s+(.+)"):
        return Step(intent=I.FILE_METADATA, params=_f(x[1]))
    if x := m(r"(?:find|search|locate)\s+(?:the |my )?(.+?)\s+project|(?:find|search|locate)\s+(?:the |my )?project\s+(.+)"):
        return Step(intent=I.SEARCH_PROJECT, params={"query": x[1] or x[2]})
    if x := m(r"(?:remember|note|save to memory|keep in mind)(?:\s+that|:)?\s+(.{3,})"):
        return Step(intent=I.MEMORY_SAVE, params={"text": x[1]})
    if x := m(r"(?:what do you (?:remember|know) about|recall|do you remember)\s+(.+)"):
        return Step(intent=I.MEMORY_RECALL, params={"query": x[1]})
    if m(r"what do you remember|show (?:me )?(?:your |my )?memor(?:y|ies)"):
        return Step(intent=I.MEMORY_RECALL)
    if m(r"(?:show |find |list )?(?:me )?(?:any |my |the )?duplicates?(?: files?| report)?(?: in .+)?|(?:find|show|list|are there(?: any)?) duplicate files?(?: .+)?"):
        return Step(intent=I.DUPLICATE_REPORT)
    if re.search(r"\b(?:consum\w+|using|eating|taking(?: up)?|uses?)\b.{0,25}\b(?:storage|disk|space)\b", low) or m(r"(?:show |find |list )?(?:me )?(?:the |my )?(?:storage(?: report| analysis| usage)?|large(?:st)? files|big(?:gest)? files)(?: report)?(?: .+)?"):
        return Step(intent=I.STORAGE_ANALYSIS)
    if m(r"(?:show |give |check )?(?:me )?(?:the |a |my |an )?(?:system (?:overview|status|info(?:rmation)?|health)|laptop (?:status|health)|cpu(?: usage)?|ram(?: usage)?|memory usage|gpu(?: usage| status)?|disk space)|how(?:'s| is) my (?:laptop|computer|pc|system)(?: doing)?|how much (?:ram|memory|disk space|storage) (?:is|do i).*"):
        return Step(intent=I.SYSTEM_STATUS)
    if m(r"(?:show |what(?:'s| is| was) )?(?:me )?(?:my |the )?recent (?:activity|tasks|history)|what (?:have|did) you (?:done|do)(?: .+)?"):
        return Step(intent=I.RECENT_ACTIVITY)
    if m(r"(?:explain|describe|read|what(?:'s| is) on|look at|what am i looking at on)\s+(?:my |the |this )?(?:current )?(?:screen|window)|what am i looking at|explain (?:this|the) (?:error|dialog|popup|message)(?: on (?:my |the )?screen)?|what(?:'s| is) this (?:error|dialog|popup|window)"):
        return Step(intent=I.EXPLAIN_SCREEN, params={"question": t})
    if x := m(r"(?:click|press|tap)(?: on)?(?: the)?\s+(.+?)(?: button)?"):
        return Step(intent=I.CLICK_ELEMENT, params={"target": x[1].strip("\"'")})
    if x := m(r"type\s+[\"'](.+)[\"']\s+(?:in|into)(?: the)?\s+(.+?)(?: (?:box|field))?"):
        return Step(intent=I.TYPE_TEXT, params={"text": x[1], "target": x[2]})
    if x := m(r"type\s+(.+?)\s+(?:in|into) the\s+(.+?)(?: (?:box|field))?"):
        return Step(intent=I.TYPE_TEXT, params={"text": x[1], "target": x[2]})
    if x := m(r"scroll\s+(up|down)(?: .+)?"):
        return Step(intent=I.SCROLL, params={"direction": x[1].lower()})
    if x := m(r"(?:switch to|go to|use|turn on|enable|activate)?\s*(?:the )?(normal|dry[ -]?run|guide|background|controlled)(?: interaction| execution| control)? mode"):
        return Step(intent=I.SETTINGS_CHANGE, params={"setting": "mode", "value": re.sub(r"[ -]", "_", x[1].lower()).replace("dryrun", "dry_run")})
    if x := m(r"(?:switch|go|change)\s+(?:back )?to\s+(?:the\s+)?(.+?)(?: window)?"):
        return Step(intent=I.SWITCH_WINDOW, params={"window": x[1]})
    if x := m(r"(?:speak|talk) (faster|slower)"):
        return Step(intent=I.SETTINGS_CHANGE, params={"setting": "rate", "value": x[1].lower()})
    if x := m(r"(?:run|start|launch)\s+(?:the |my )?(.+?)\s+project|(?:run|start) (?:the |my )?project\s+(.+)"):
        return Step(intent=I.RUN_PROJECT, params={"project": x[1] or x[2]})
    if x := m(r"stop\s+(?:the |my )?(.+?)(?:\s+(?:project|server|app|process))"):
        return Step(intent=I.STOP_OWNED_PROCESS, params={"project": x[1]})
    if m(r"open\s+(?:the\s+)?project\s+(?:we\s+discussed|from\s+yesterday|from\s+earlier).*"):
        return Step(intent=I.OPEN_PROJECT)
    if x := m(r"open\s+(?:the |my )?(.+?)\s+project|open (?:the |my )?project\s+(.+)"):
        return Step(intent=I.OPEN_PROJECT, params={"project": x[1] or x[2]})
    if x := m(rf"compare\s+(?:the |my )?(.+?)\s+(?:and|with|to|against|vs\.?)\s+(?:the |my )?(.+\.\w{{2,5}}|.*\b{_DOC}\b.*)"):
        return Step(intent=I.COMPARE_DOCUMENTS, params={"file": x[1], "file2": x[2]})
    if m(r"compare (?:these|the|those|my)?\s*(?:two |2 )?(?:documents|files|docs|pdfs|reports)"):
        return Step(intent=I.COMPARE_DOCUMENTS)
    if x := m(rf"(?:extract|show|get|list) (?:the |all |all the )?tables?(?: (?:from|in|of) (.+))?"):
        return Step(intent=I.EXTRACT_TABLES, params=_f(x[1] or ""))
    if x := m(rf"(?:summari[sz]e|give me a summary of|sum up)\s+(?:the |my )?(.*\b{_DOC}\b.*|.+\.\w{{2,5}}|it|this|that)"):
        return Step(intent=I.SUMMARIZE_DOCUMENT, params=_f(x[1]))
    if x := m(rf"read\s+(?:me )?(?:the |my )?(.*\b{_DOC}\b.*|.+\.\w{{2,5}}|it|this|that)"):
        return Step(intent=I.READ_FILE, params=_f(x[1]))
    if x := m(r"(?:research|look up|search (?:the )?(?:web|internet|online)(?: for)?|google|find out(?: about)?|fact[- ]?check)\s+(.+)"):
        style = "fact_check" if re.match(r"(?i)fact", low) else ""
        return Step(intent=I.RESEARCH_WEB, params={"question": x[1], **({"style": style} if style else {})})
    if x := m(rf"(?:find|locate|where(?:'s| is| are)|search for|show me)\s+(?:my |the |all |all my |any )?((?:latest |newest |recent |last )?.*\b(?:{_DOC}s?|resume|cv|invoice|photo|image|folder|code|script)s?\b.*|.+\.\w{{2,5}})"):
        return Step(intent=I.FIND_FILE, params={"query": x[1]})
    if x := m(r"open\s+(?:the |my )?(.+\.\w{2,5}|(?:latest|newest|last|recent) .+|it|that file|this file|the previous one)"):
        return Step(intent=I.OPEN_FILE, params=_f(x[1]))
    if x := m(r"(?:open|launch|start|run)\s+(?:the |my |up )?([\w .+#-]{2,40}?)(?:\s+(?:app|application|program|browser))?"):
        return Step(intent=I.OPEN_APPLICATION, params={"app": x[1]})
    if m(r"(?:hi|hello|hey|good (?:morning|afternoon|evening)|thanks|thank you|who are you|what can you do|help)(?: there| jarvis)?"):
        return Step(intent=I.CHAT)
    return None


def _split(text: str, by: str) -> Proposal | None:
    parts = [p for p in re.split(by, text) if p.strip()]
    if 2 <= len(parts) <= 4:
        steps = [_rule(p) for p in parts]
        if all(steps) and all(s.intent != I.CHAT for s in steps):
            return Proposal(steps=steps)
    return None


def by_rules(text: str) -> Proposal | None:
    text = re.sub(r"\s*\n\s*", "\n", re.sub(r"[^\S\n]+", " ", text)).strip()  # long runs of spaces would make the patterns slow
    if p := _split(text, r"(?i)\s*(?:,\s*(?:and\s+)?then|\band then|\bthen)\s+"):  # said outright to be several steps
        return p
    if step := _rule(text):
        # "open chrome and find my notes" must not become an app called "chrome and find..."
        if not (step.intent in (I.OPEN_APPLICATION, I.OPEN_FILE, I.FIND_FILE) and re.search(r"(?i)\s(?:and|then)\s", text)):
            return Proposal(steps=[step])
    return _split(text, r"(?i)\s*(?:,\s*and|\band)\s+")


# ---- model ------------------------------------------------------------------
_MODEL_INTENTS = [i.value for i in I]
SCHEMA = {
    "type": "OBJECT", "required": ["steps", "clarify"],
    "properties": {
        "clarify": {"type": "STRING"},
        "steps": {"type": "ARRAY", "items": {
            "type": "OBJECT", "required": ["intent", "params"],
            "properties": {"intent": {"type": "STRING", "enum": _MODEL_INTENTS},
                           "params": {"type": "OBJECT", "properties": {k: {"type": "STRING"} for k in sorted(set().union(*PARAMS.values()))}}}}},
    },
}
_GUIDE = """You sort requests for JARVIS, a Windows assistant. Reply with JSON only:
{"steps":[{"intent":"NAME","params":{}}],"clarify":""}
Use CHAT for conversation, explanations, writing and general questions. Use several steps only if several actions were asked for.
Never output paths or commands. If something essential is missing, put one short question in "clarify".
Intents and params:
OPEN_APPLICATION app | SWITCH_WINDOW window | OPEN_PROJECT project | RUN_PROJECT project | STOP_OWNED_PROCESS project
FIND_FILE query,type | OPEN_FILE file | READ_FILE file | SUMMARIZE_DOCUMENT file | ASK_DOCUMENT file,question
COMPARE_DOCUMENTS file,file2 | EXTRACT_TABLES file | RESEARCH_WEB question (needs current or public web facts)
EXPLAIN_SCREEN question | CLICK_ELEMENT target | TYPE_TEXT target,text | SCROLL direction
SYSTEM_STATUS | STORAGE_ANALYSIS | DUPLICATE_REPORT | RECENT_ACTIVITY | MEMORY_SAVE text | MEMORY_RECALL query
CONVERSATION_RECALL query | FILE_METADATA file | SEARCH_PROJECT query
SETTINGS_CHANGE setting,value | RESUME_TASK | CANCEL_TASK | REPEAT_LAST | CLOSE_JARVIS | MUTE_AUDIO on | CHAT | UNKNOWN
Examples:
"get my dbms notes from last week" -> {"steps":[{"intent":"FIND_FILE","params":{"query":"dbms notes"}}],"clarify":""}
"what does the contract say about notice period" -> {"steps":[{"intent":"ASK_DOCUMENT","params":{"file":"contract","question":"What is the notice period?"}}],"clarify":""}
"newest small models i can run locally" -> {"steps":[{"intent":"RESEARCH_WEB","params":{"question":"newest small local AI models"}}],"clarify":""}
"why is the sky blue" -> {"steps":[{"intent":"CHAT","params":{}}],"clarify":""}"""


def parse_model(reply: str) -> Proposal | None:
    reply = strip_thinking(reply)
    start, end = reply.find("{"), reply.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        raw = json.loads(reply[start:end + 1])
    except ValueError:
        return None
    if not isinstance(raw, dict):
        return None
    items = raw.get("steps") if isinstance(raw.get("steps"), list) else [raw]
    steps = []
    for item in items[:4]:
        if not isinstance(item, dict) or str(item.get("intent")) not in _MODEL_INTENTS:
            return None
        intent = I(item["intent"])
        params = item.get("params") if isinstance(item.get("params"), dict) else {}
        steps.append(Step(intent=intent, params=clean_params(intent, params, from_user=False)))
    clarify = raw.get("clarify") if isinstance(raw.get("clarify"), str) else ""
    return Proposal(steps=steps, source="model", clarify=clarify[:300]) if steps or clarify else None


_WORDS = {
    I.TYPE_TEXT: r"\b(?:type|write|enter|fill|put)\b", I.CLICK_ELEMENT: r"\b(?:click|press|tap|select|choose|hit)\b",
    I.RUN_PROJECT: r"\b(?:run|start|launch|serve|execute)\b", I.SETTINGS_CHANGE: r"\b(?:set|change|turn|switch|use|make|speak|mode|rate|voice|faster|slower|enable|disable)\b",
    I.MEMORY_SAVE: r"\b(?:remember|note|save|keep|don't forget)\b",
}


def _grounded(step: Step, text: str) -> bool:
    return step.intent not in SENSITIVE or bool(re.search(_WORDS[step.intent], text.lower()))


async def by_model(gateway: Gateway, task_id: str, text: str, recent: str = "") -> Proposal:
    """Ask the model to sort a request. Its answer is checked before anything uses it."""
    segs = [Segment("instructions", _GUIDE, "system")]
    if recent:
        segs.append(Segment("history", f"Earlier request, for context only: {recent}"))
    segs.append(Segment("typed", f'Request: "{text}"'))
    p = parse_model(await gateway.complete(Request(task_id, "understand the request", segs, schema=SCHEMA, max_tokens=300, temperature=0, planner=True)))
    if p is None or not all(_grounded(s, text) for s in p.steps):
        return Proposal(steps=[Step(intent=I.CHAT)], source="fallback")
    return p


def classify_category(text: str, prop: Proposal, has_history: bool = False) -> str:
    """Map a request + proposal into one of the 13 intelligence categories."""
    if len(prop.steps) > 1:
        return "Multi-step task"
    intent = prop.steps[0].intent if prop.steps else I.UNKNOWN
    t = text.lower()
    if intent in (I.CONVERSATION_RECALL, I.MEMORY_RECALL):
        return "Previous conversation retrieval"
    if intent in (I.FIND_FILE, I.OPEN_FILE, I.READ_FILE, I.SUMMARIZE_DOCUMENT, I.ASK_DOCUMENT, I.COMPARE_DOCUMENTS, I.EXTRACT_TABLES, I.FILE_METADATA, I.STORAGE_ANALYSIS, I.DUPLICATE_REPORT):
        return "File operation"
    if intent in (I.OPEN_APPLICATION, I.SWITCH_WINDOW):
        return "Application operation"
    if intent in (I.OPEN_PROJECT, I.RUN_PROJECT, I.STOP_OWNED_PROCESS, I.SEARCH_PROJECT):
        return "Project operation"
    if intent == I.RESEARCH_WEB:
        return "Web research"
    if intent in (I.EXPLAIN_SCREEN, I.CLICK_ELEMENT, I.TYPE_TEXT, I.SCROLL):
        return "Screen understanding"
    if intent in (I.SYSTEM_STATUS, I.SETTINGS_CHANGE, I.MUTE_AUDIO, I.CANCEL_TASK, I.RESUME_TASK, I.RECENT_ACTIVITY):
        return "System operation"
    if re.search(r"\b(?:code|python|javascript|typescript|function|class|bug|error|traceback|sql|regex|api|refactor|test)\b", t):
        return "Coding task"
    if re.search(r"\b(?:why|analyze|analyse|compare|evaluate|plan|design|step by step|trade[- ]?off|prove|calculate|solve)\b", t):
        return "Reasoning task"
    if has_history and re.search(r"\b(?:it|that|this|those|them|previous|earlier|continue|more|else|same)\b", t):
        return "Follow-up conversation"
    if re.search(r"^(?:what|who|when|where|which|define|explain|how (?:does|do|is|are))\b", t):
        return "Knowledge question"
    return "General conversation"

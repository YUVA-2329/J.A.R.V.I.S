"""Seeing and operating the window in front, on request only.

Windows accessibility data comes first. A picture is taken only after the user
approves that one capture, stays in memory, and is read by Windows' own OCR.
"""
from __future__ import annotations

import asyncio
import re
import sys
import time
import unicodedata

from ..errors import Denied, JarvisError, NeedsClarification, NotFound, Unavailable
from ..security.policy import SENSITIVE_WINDOWS
from .applications import BLOCKED, stem

# Button words that delete, in English and several other languages. Names are compared after _plain().
DESTRUCTIVE = re.compile(r"\b(?:delet\w*|eras\w*|remov\w*|trash\w*|recycl\w*|to (?:the )?bin|empty|shred\w*|wip(?:e|es|ed|ing)|purg\w*|destroy\w*|discard\w*|permanently|uninstall\w*|don'?t save|without saving|forget|throw away|expunge|unlink|truncate|nuke|zmazat|vymazat"
                         r"|drop (?:table|database|column|index)|(?:quick )?format (?:disk|drive|volume|card|partition|usb)|quick format"
                         r"|lösch\w*|entfern\w*|verwerfen|supprim\w*|effac\w*|corbeille|elimina\w*|borrar\w*|papelera|excluir|apagar|lixeira|cancella(?:re|to|ta)?|cestino|verwijder\w*|usuń\w*|удал\w*|видал\w*"
                         r"|ta bort|radera\w*|slett?|slette\w*|fjern\w*|poist\w*|töröl\w*|törl\w*|șterge\w*|sterge\w*|smazat|odstran\w*|xóa|xoá|hapus\w*|διαγραφ\w*|kaldır\w*)\b|^(?:del|sil|bin|cut|drop|clean)$"
                         r"|हटा|मिटा|డిలీట్|తొలగ|நீக்க|ಅಳಿಸ|ഇല്ലാതാക്ക|মুছ|ลบ|删除|刪除|削除|삭제|حذف|מחק")
# ...and words that replace or empty something, which can lose a file's contents
OVERWRITES = re.compile(r"\b(?:replac\w*|overwrit\w*|clear\w*|reset\w*|clean ?up|revert\w*|restore defaults|already exists|ersetz\w*|überschreib\w*|remplac\w*|écras\w*|reemplaz\w*|sobrescrib\w*|substitu\w*|sostitu\w*)\b|替换|覆盖|上書き|덮어")
_CONFIRM = re.compile(r"\W*(?:yes|yep|ok|okay|sure|confirm|continue|proceed|do it|save|allow|next|move|apply|finish|accept|agree|i agree|i understand|understood|got it|start|run|go|close|ja|oui|sí|si|sim|да|हाँ|అవును|ஆம்|是|确定|はい|예)(?!\w)")
_ERASING = re.compile(r"^format (?:.*\([a-z]:\)|(?:local|removable|usb)\b)|disk management|disk clean|storage sense|recycle bin")
_MIXED = re.compile(r"(?=\w*[a-z])(?=\w*[\u0370-\u03ff\u0400-\u04ff\u0530-\u058f\u13a0-\u13ff])\w+")
_LOSES = "I don't press buttons that replace, reset or clear things, because that could lose a file. You can press it yourself."
NO_TOUCH = {"searchhost", "searchapp", "startmenuexperiencehost", "consent", "lockapp", "logonui", "credentialuibroker", "taskmgr", "mmc", "regedit", "shellexperiencehost", "applicationframehost_uac"}
CLICKABLE = {"ButtonControl", "HyperlinkControl", "MenuItemControl", "TabItemControl", "CheckBoxControl", "RadioButtonControl", "ListItemControl",
             "SplitButtonControl", "ComboBoxControl", "TreeItemControl"}
EDITABLE = {"EditControl", "ComboBoxControl", "DocumentControl"}


def available() -> bool:
    return sys.platform == "win32"


def _need() -> None:
    if not available():
        raise Unavailable("Reading and controlling other windows works only on Windows.")


def front() -> dict:
    _need()
    from . import win

    ws = [w for w in win.windows() if not w["minimized"]]
    if not ws:
        raise NotFound("There's no other window open to look at.")
    return ws[0]


def guard_private(window: dict) -> None:
    """Never look at password managers, sign-in prompts or Windows' own security windows."""
    text = f"{window['title']} {window['exe']}".lower()
    if any(w in text for w in SENSITIVE_WINDOWS) or stem(window["exe"] or "") in NO_TOUCH:
        raise Denied("That window may show passwords, so JARVIS won't look at it.", "POLICY_SCREEN_DENIED")


def list_windows() -> list[dict]:
    _need()
    from . import win

    return win.windows()


def elements(window: dict, limit: int = 260, seconds: float = 4.0, keep=False) -> list[dict]:
    """Visible named controls of one window, password fields left out."""
    _need()
    try:
        return _elements(window, limit, seconds, keep)
    except JarvisError:
        raise
    except Exception as e:  # the accessibility service can refuse or fail to load
        raise Unavailable("Windows wouldn't share the controls in that window.") from e


def _elements(window: dict, limit: int, seconds: float, keep: bool) -> list[dict]:
    import uiautomation as ua

    out: list[dict] = []
    with ua.UIAutomationInitializerInThread():
        ua.SetGlobalSearchTimeout(2)
        root = ua.ControlFromHandle(window["hwnd"])
        end = time.monotonic() + seconds
        if not root:
            return out
        for c, _depth in ua.WalkControl(root, includeTop=False, maxDepth=14):
            if len(out) >= limit or time.monotonic() > end:
                break
            try:
                if c.IsOffscreen:
                    continue
                kind = c.ControlTypeName
                name = (c.Name or "").strip()
                secret = bool(getattr(c, "IsPassword", False)) if kind == "EditControl" else False
                value = ""
                if kind in EDITABLE and not secret and (vp := c.GetPattern(ua.PatternId.ValuePattern)):
                    value = (vp.Value or "")[:300]
                if not name and not value:
                    continue
                r = c.BoundingRectangle
                item = {"name": name[:200] if not secret else "Password field", "kind": kind.removesuffix("Control"), "value": value, "enabled": bool(c.IsEnabled),
                        "password": secret, "rect": [r.left, r.top, r.right, r.bottom]}
                if keep:
                    item["control"] = c
                out.append(item)
            except Exception:  # controls vanish while being read
                continue
    return out


def picture(window: dict):
    """In-memory picture of one window. Nothing is written to disk."""
    from PIL import ImageGrab

    l, t, r, b = window["rect"]
    if r - l < 20 or b - t < 20:
        raise NotFound("That window is too small to read.")
    try:
        return ImageGrab.grab(bbox=(l, t, r, b), all_screens=True)
    except OSError as e:
        raise Unavailable("Windows wouldn't share a picture of that window.") from e


def ocr(img) -> list[dict]:
    """Lines of text with positions, using the OCR built into Windows."""
    try:
        from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.storage.streams import DataWriter
    except ImportError as e:
        raise Unavailable("Text recognition isn't installed.") from e

    async def run():
        im = img.convert("RGBA")
        top = OcrEngine.max_image_dimension
        k = min(1.0, top / max(im.size))
        if k < 1:
            im = im.resize((int(im.width * k), int(im.height * k)))
        w = DataWriter()
        w.write_bytes(im.tobytes("raw", "BGRA"))
        bmp = SoftwareBitmap.create_copy_from_buffer(w.detach_buffer(), BitmapPixelFormat.BGRA8, im.width, im.height)
        eng = OcrEngine.try_create_from_user_profile_languages()
        if eng is None:
            raise Unavailable("Windows has no text recognition language installed.")
        res = await eng.recognize_async(bmp)
        out = []
        for line in res.lines:
            rects = [x.bounding_rect for x in line.words]
            if rects:
                out.append({"text": line.text, "rect": [min(r.x for r in rects) / k, min(r.y for r in rects) / k, max(r.x + r.width for r in rects) / k, max(r.y + r.height for r in rects) / k]})
        return out

    try:
        return asyncio.run(run())
    except JarvisError:
        raise
    except Exception as e:  # Windows component missing or refusing
        raise Unavailable("Windows' text recognition didn't work on this computer.") from e


def describe(window: dict, items: list[dict], lines: list[dict]) -> str:
    """Plain text account of the window for the model or the user."""
    from ..security.redact import redact

    buttons = [i["name"] for i in items if i["kind"] + "Control" in CLICKABLE and i["name"]]
    fields = [f"{i['name'] or 'field'}: {i['value']}" if i["value"] else i["name"] for i in items if i["kind"] + "Control" in EDITABLE]
    texts = [i["name"] for i in items if i["kind"] in ("Text", "Document", "Pane", "Group", "Header") and len(i["name"]) > 2]
    parts = [f"Window: {window['title']} ({window['exe'] or 'unknown program'})"]
    for label, vals, n in (("Text", texts, 60), ("Fields", fields, 20), ("Buttons and links", buttons, 40), ("Text read from the picture", [x["text"] for x in lines], 120)):
        vals = list(dict.fromkeys(v for v in vals if v))[:n]
        if vals:
            parts.append(f"{label}:\n" + "\n".join(f"- {v}" for v in vals))
    return redact("\n\n".join(parts))


def where(rect: list[float], window: dict) -> str:
    l, t, r, b = window["rect"]
    x, y = ((rect[0] + rect[2]) / 2 - l) / max(1, r - l), ((rect[1] + rect[3]) / 2 - t) / max(1, b - t)
    v = "top" if y < 0.33 else "bottom" if y > 0.67 else "middle"
    h = "left" if x < 0.33 else "right" if x > 0.67 else "centre"
    return "in the centre" if (v, h) == ("middle", "centre") else f"at the {v} {h}"


def guard_window(window: dict) -> None:
    guard_private(window)
    name = stem(window["exe"] or "")
    if (name in BLOCKED and name != "explorer") or name in NO_TOUCH or (name == "explorer" and window["title"].strip().lower() in ("run", "")):
        raise Denied("JARVIS doesn't click or type in terminals, system tools or the Run box.")
    if not window["exe"]:
        raise Denied("JARVIS can't tell which program that window belongs to, so it won't touch it.")


def _plain(name: str) -> str:
    """One simple spelling: no invisible characters, full-width letters or shortcut marks."""
    s = "".join(c for c in unicodedata.normalize("NFKC", name) if unicodedata.category(c) not in ("Cf", "Cc") or c in "\n\t").replace("&", "").replace("’", "'")
    return re.sub(r"[\s_\-.]+", " ", s).strip()


def _says(pattern: re.Pattern, text: str) -> bool:
    s = _plain(text)
    return any(pattern.search(x.lower()) for x in (s, re.sub(r"(?<=[a-z])(?=[A-Z])", " ", s), s.replace(" ", "") if re.fullmatch(r"(?:\w ){3,}\w", s) else s))


def guard_target(name: str, items: list[dict], window: dict) -> None:
    """Pressing Delete for the user would be deletion by another route."""
    from ..brain.intents import DELETE_REPLY

    if _says(DESTRUCTIVE, name) or _says(_ERASING, window["title"]):
        raise Denied(DELETE_REPLY, "POLICY_DELETION_DENIED")
    if _says(OVERWRITES, name):
        raise Denied(_LOSES, "POLICY_OVERWRITE_DENIED")
    if _MIXED.search(_plain(name).lower()):
        raise Denied("That button's name mixes letters from different alphabets, which can hide what it does. You can press it yourself.", "POLICY_UNCLEAR_CONTROL")
    if _CONFIRM.match(_plain(name).lower()):  # what is being confirmed?
        asked = [window["title"], *(i["name"] for i in items if i["kind"] + "Control" not in CLICKABLE or "?" in i["name"] or len(i["name"].split()) > 3)]
        if any(_says(DESTRUCTIVE, x) for x in asked):
            raise Denied(DELETE_REPLY, "POLICY_DELETION_DENIED")
        if any(_says(OVERWRITES, x) for x in asked):
            raise Denied(_LOSES, "POLICY_OVERWRITE_DENIED")


def choose(target: str, items: list[dict], kinds: set[str], intent: str, extra: dict | None = None) -> dict:
    want = re.sub(r"\s+", " ", target.lower()).strip()
    pool = [i for i in items if i["kind"] + "Control" in kinds and i["enabled"] and not i["password"]]
    name = lambda i: re.sub(r"\s+", " ", i["name"].lower().replace("&", "")).strip()  # noqa: E731
    hits = [i for i in pool if name(i) == want] or [i for i in pool if want in name(i)]
    if not hits:
        raise NotFound(f"I can't see “{target}” in that window.")
    names = list(dict.fromkeys(i["name"] for i in hits))
    if len(names) > 1:
        raise NeedsClarification(f"More than one thing matches “{target}”. Which one?", [{"label": n, "detail": "", "intent": intent, "params": {**(extra or {}), "target": n}} for n in names[:6]])
    if len(hits) > 1:
        raise NeedsClarification(f"There are {len(hits)} controls called “{names[0]}” in that window, so I can't be sure which one you mean.")
    return hits[0]


def _find_live(window: dict, target: str, kinds: set[str]):
    import uiautomation as ua

    items = elements(window, keep=True)
    return ua, choose(target, items, kinds, "CLICK_ELEMENT"), items


def click(window: dict, target: str, *, pointer: bool, check) -> None:
    """Find the control again right now, re-check it, then press it."""
    from . import win

    guard_window(window)
    ua, item, items = _find_live(window, target, CLICKABLE)
    guard_target(item["name"], items, window)
    check()
    c = item["control"]
    with ua.UIAutomationInitializerInThread():
        for pid, act in ((ua.PatternId.InvokePattern, "Invoke"), (ua.PatternId.SelectionItemPattern, "Select"), (ua.PatternId.TogglePattern, "Toggle"), (ua.PatternId.ExpandCollapsePattern, "Expand")):
            if p := c.GetPattern(pid):
                getattr(p, act)()
                return
        if not pointer:
            raise JarvisError("That control can't be pressed in the background. Switch to Controlled mode to let JARVIS use the pointer.")
        if not win.focus(window["hwnd"]):
            raise JarvisError("Windows wouldn't bring that window forward, so nothing was clicked.")
        check()
        try:
            c.Click(simulateMove=False)
        finally:
            win.release_input()


def type_text(window: dict, target: str, text: str, *, pointer: bool, check) -> None:
    from . import win

    guard_window(window)
    if re.search(r"[\x00-\x08\x0b-\x1f]", text):
        raise Denied("That text contains control characters.")
    ua, item, _ = _find_live(window, target, EDITABLE)
    check()
    c = item["control"]
    with ua.UIAutomationInitializerInThread():
        vp = c.GetPattern(ua.PatternId.ValuePattern)
        if vp and not vp.IsReadOnly:
            if vp.Value:
                raise JarvisError(f"“{item['name']}” already has text in it. Clear it first, so nothing is overwritten.")
            vp.SetValue(text)
            return
        if not pointer:
            raise JarvisError("That field can't be filled in the background. Switch to Controlled mode.")
        if "\n" in text or "\t" in text:
            raise Denied("Only single-line text can be typed into that field.")
        if not win.focus(window["hwnd"]):
            raise JarvisError("Windows wouldn't bring that window forward, so nothing was typed.")
        c.SetFocus()
        try:
            for ch in text:
                check()
                ua.SendKeys({"{": "{{}", "}": "{}}"}.get(ch, ch), interval=0.005, waitTime=0)
        finally:
            win.release_input()


def scroll(window: dict, direction: str) -> None:
    guard_window(window)
    try:
        _scroll(window, direction)
    except JarvisError:
        raise
    except Exception as e:
        raise Unavailable("Windows wouldn't let me scroll that window.") from e


def _scroll(window: dict, direction: str) -> None:
    import uiautomation as ua

    with ua.UIAutomationInitializerInThread():
        root = ua.ControlFromHandle(window["hwnd"])
        for c, _ in ua.WalkControl(root, includeTop=True, maxDepth=10):
            p = c.GetPattern(ua.PatternId.ScrollPattern)
            if p and p.VerticallyScrollable:
                p.Scroll(ua.ScrollAmount.NoAmount, ua.ScrollAmount.LargeIncrement if direction == "down" else ua.ScrollAmount.LargeDecrement)
                return
    raise JarvisError("Nothing in that window can be scrolled this way.")


def signature(window: dict) -> tuple:
    now = next((w for w in list_windows() if w["hwnd"] == window["hwnd"]), None)
    if not now:
        return ("closed",)
    return (now["title"], tuple((i["name"], i["value"]) for i in elements(now, limit=120, seconds=2)))

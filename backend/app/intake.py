"""Stateless, evidence-driven clarification for one claim under dual coverage."""
import re
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Literal

from fastapi import File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field, ValidationError

from .planner import TurnPlanner
from .extraction import extract_image, extract_pdf


class Context(BaseModel):
    goals: list[Literal["order", "estimate", "letter"]] = Field(default_factory=list)
    facts: dict[str, str] = Field(default_factory=dict)
    pending: str = ""
    evidence: list[str] = Field(default_factory=list)


QUESTIONS = {
    "goal": "What do you need for this claim: payer order, a cost estimate, or a draft authorization letter?",
    "primary": "Which plan covers the patient as an employee? If roles are tied, give the insurer-confirmed primary plan.",
    "secondary": "Which other plan covers the patient as a dependent or confirmed secondary payer?",
    "allowed": "What is the confirmed allowed amount in rupees? For a mock estimate you may explicitly use the billed amount.",
    "primary_terms": "For the primary plan, enter remaining deductible (₹), member coinsurance (%), and remaining out-of-pocket cap (₹), in that order.",
    "secondary_terms": "For the secondary plan, enter remaining deductible (₹), member coinsurance (%), and remaining out-of-pocket cap (₹), in that order.",
    "service": "What service or procedure is being requested? Include any documented codes.",
    "findings": "What clinical findings did the provider document for this request?",
    "recipient": "Which insurer requested a draft authorization letter?",
}
AMOUNT = r"(?:₹|INR|Rs\.?)?\s*(?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d{1,2})?"


def goals_for(text):
    patterns = {"order": r"first|primary|secondary|payer order",
                "estimate": r"cost|estimate|budget|owe|out.of.pocket|pay myself|how much",
                "letter": r"letter|pre.?auth|authorization"}
    return [key for key, pattern in patterns.items() if re.search(pattern, text, re.I)]


def number(value):
    return Decimal(re.sub(r"[^\d.]", "", value))


def terms(value):
    parts = re.split(r"\s*;\s*|\s*,\s+(?=\S)", value.strip())
    if len(parts) != 3:
        return None
    ded, rate, cap = parts
    if not all(re.fullmatch(AMOUNT, x, re.I) for x in (ded, cap)):
        return None
    if not re.fullmatch(r"\d+(?:\.\d+)?%?", rate) or number(rate) > 100:
        return None
    return number(ded), number(rate), number(cap)


def valid(field, value):
    if not value or re.search(r"\b(unknown|unsure|uncertain|not sure|don't know|not provided|missing|maybe)\b", value, re.I):
        return False
    if field.endswith("_terms"):
        return terms(value) is not None
    if field == "allowed":
        return bool(re.fullmatch(AMOUNT, value, re.I))
    return field in QUESTIONS and field != "goal"


def ingest(ctx, message, documents):
    ctx.evidence.extend(documents)
    inputs = [message, *documents]
    requested = goals_for(message)
    if not ctx.goals:
        ctx.goals = requested or goals_for("\n".join(documents))
    elif not ctx.pending:
        ctx.goals = requested or ctx.goals
    elif requested and "?" in message:
        ctx.goals = list(dict.fromkeys([*ctx.goals, *requested]))
    # A reply can satisfy several outstanding fields, independent of attachment type.
    labels = {k.replace("_", " "): k for k in QUESTIONS}
    labels.update({"employee plan": "primary", "dependent plan": "secondary",
                   "primary plan": "primary", "secondary plan": "secondary",
                   "allowed amount": "allowed", "procedure": "service",
                   "clinical findings": "findings"})
    supplied = set()
    for text in inputs:
        for field, role in (("primary", "employee"), ("secondary", "dependent")):
            match = re.search(r"\b(?:I am|I'm|I’m)\s+(?:the |a |an )?" + role
                              + r"\s+(?:on|under|of)\s+([^.,;!\n?]+?)(?=\s+and\b|[.,;!\n?]|$)", text, re.I)
            if match and valid(field, match[1]):
                ctx.facts[field] = match[1].strip()
                supplied.add(field)
        for line in text.splitlines():
            label, sep, value = line.partition(":")
            field = labels.get(label.strip().lower())
            if sep and field and valid(field, value.strip()):
                ctx.facts[field] = value.strip()
                supplied.add(field)
    if ctx.pending and not supplied:
        answer = message.strip() or ("\n".join(documents).strip() if documents else "")
        if ("\n" not in answer and "?" not in answer and ":" not in answer
                and valid(ctx.pending, answer)
                and (ctx.pending not in {"primary", "secondary", "recipient"} or len(answer) <= 80)):
            ctx.facts[ctx.pending] = answer
    needed = [] if ctx.goals else ["goal"]
    if "order" in ctx.goals or "estimate" in ctx.goals:
        needed += ["primary", "secondary"]
    if "estimate" in ctx.goals:
        needed += ["allowed", "primary_terms", "secondary_terms"]
    if "letter" in ctx.goals:
        needed += ["service", "findings", "recipient"]
    f = ctx.facts
    if f.get("primary") and f["primary"].casefold() == f.get("secondary", "").casefold():
        f.pop("secondary")
    return [k for k in needed if not valid(k, f.get(k, ""))]


def clarify(ctx, missing):
    ctx.pending = missing
    prompt = QUESTIONS[missing]
    if missing.endswith("_terms"):
        prompt += " Example format: 5000; 20%; 75000."
    if missing == "allowed":
        totals = re.findall(r"(?:total(?: due)?|allowed amount)\s*[:=]?\s*((?:₹|INR|Rs\.?)?\s*[\d,]+(?:\.\d{1,2})?)", "\n".join(ctx.evidence), re.I)
        if totals:
            prompt += " Amounts found in your documents: " + ", ".join(dict.fromkeys(x.strip() for x in totals)) + ". Please confirm."
    return {"status": "clarify", "context": ctx.model_dump(), "message": prompt}


def advance(ctx, message, documents):
    missing = ingest(ctx, message, documents)
    if missing:
        return clarify(ctx, missing[0])
    ctx.pending = ""
    return render(ctx, ctx.goals)


def render(ctx, goals):
    f = ctx.facts
    lines = []
    if "order" in goals or "estimate" in goals:
        lines.append(f"Primary: {f['primary']}. Secondary: {f['secondary']}.")
    if "estimate" in goals:
        allowed = number(f["allowed"])
        def benefit(key):
            deductible, rate, cap = terms(f[key])
            ded = min(allowed, deductible)
            share = min(cap, ded + (allowed - ded) * rate / 100)
            return (allowed - share).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
        first = benefit("primary_terms")
        second = min(allowed - first, benefit("secondary_terms"))
        lines.append(f"Allowed ₹{allowed:,.2f} · Primary pays ₹{first:,.2f} · Secondary pays ₹{second:,.2f} · Patient pays ₹{allowed-first-second:,.2f}.")
        lines.append("Assumes a covered service, no copay and standard secondary coordination.")
    if "letter" in goals:
        lines.append(f"Draft for provider review — To {f['recipient']}: Please review {f['service']} for [member ID]. Documented findings: {f['findings']}. Planned date: [date]. Facility: [facility]. Signed: [treating clinician].")
    return {"status": "resolved", "context": ctx.model_dump(), "message": "\n".join(lines) + "\nIllustrative, not an insurer decision."}


async def converse(user_query: str = Form(""), context: str = Form("{}"),
                   files: list[UploadFile] = File(default=[]), claim: str = Form("")):
    if not user_query.strip() and not files:
        raise HTTPException(422, "Enter a question, an answer or a document.")
    try:
        workspace = Workspace.model_validate_json(context)
    except ValidationError:
        raise HTTPException(422, "Invalid conversation context")
    docs = []
    for file in files:
        try:
            data = await file.read(12 * 1024 * 1024 + 1)
            if len(data) > 12 * 1024 * 1024:
                raise HTTPException(413, "File exceeds 12 MB.")
            suffix = Path(file.filename or "").suffix.lower()
            if suffix == ".txt":
                text = data.decode("utf-8-sig")
            elif suffix in {".png", ".jpg", ".jpeg", ".pdf"}:
                extraction = extract_pdf(data) if suffix == ".pdf" else extract_image(data)
                text = extraction["text"] if extraction["confidence"] >= 0.8 else ""
            else:
                raise HTTPException(415, "Choose a PDF, PNG, JPEG or text file.")
            docs.append(text)
        except (UnicodeError, ValueError, OSError):
            docs.append("")
        finally:
            await file.close()
    response = await conversation(workspace, claim, user_query.strip(), docs)
    if any(not text.strip() for text in docs):
        response["message"] = "One file was unreadable. You can type its details or upload a clearer copy.\n" + response["message"]
    return response

class Workspace(Context):
    active: str = ""
    claims: dict[str, Context] = Field(default_factory=dict, max_length=32)


def sections(workspace, selected, message):
    """Route explicitly labeled sections or continue the selected claim."""
    matches = list(re.finditer(r"(?im)^claim\s*:\s*([^\r\n]{1,100})$", message))
    if matches:
        prefix = message[:matches[0].start()].strip()
        return [(m[1].strip(), (prefix + "\n" + message[m.end():matches[i+1].start() if i+1 < len(matches) else None]).strip())
                for i, m in enumerate(matches)]
    if not selected and not workspace.active:
        selected = "Claim 1"
    return [(selected or workspace.active, message)]


ROUTING_CUES = {
    "new_claim": r"another (?:bill|claim|expense)|separate (?:bill|claim)|second (?:bill|claim)|new claim",
    "return_to_claim": r"back to|earlier claim|first claim",
    "different_member": r"my (?:wife|husband|partner|child|mother|father|spouse)",
    "benefit_question": r"how much|will .*cover|reimburs|out.of.pocket",
    "authorization": r"approval|permission|authori[sz]|appeal",
    "priority": r"first|priority|order",
}


async def route_turn(workspace, selected, message, docs, planner):
    explicit = sections(workspace, selected, message)
    if len(explicit) > 1 or re.search(r"(?im)^claim\s*:", message):
        return explicit
    # Keep attachment ownership explicit. For narrative updates plan over clause
    # boundaries locally, exporting only categorical cues and opaque claim tokens.
    pieces = re.split(r"(?i)(?:[.;]\s+|\s+and\s+|\n+)(?=(?:another |a separate |my (?:wife|husband|partner|child)|for my |new claim))", message)
    if len(pieces) > 1 and docs:
        raise HTTPException(422, "Please attach documents to one claim at a time.")
    batches = []
    known = list(workspace.claims)
    current = explicit[0][0]
    for i, piece in enumerate(pieces):
        cues = [cue for cue, pattern in ROUTING_CUES.items() if re.search(pattern, piece, re.I)]
        mentions = [name for name in known if re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", piece, re.I)]
        ordinal = re.search(r"\b(first|second|third|last) claim\b", piece, re.I)
        if ordinal and known:
            index = {"first": 0, "second": 1, "third": 2, "last": -1}[ordinal[1].lower()]
            if index < len(known):
                mentions = list(dict.fromkeys([*mentions, known[index]]))
        if len(mentions) > 1:
            raise HTTPException(422, "Several existing claims match. Give each update its own Claim: name heading.")
        if mentions:
            target = mentions[0]
        elif i or ("new_claim" in cues and current in known):
            target = "Claim " + str(len(known) + 1)
            while target in known:
                target += " (new)"
        else:
            target = current
        if known and cues and not mentions and current in known and planner.key:
            alternatives = {"start_claim": "Open a separate claim", "continue_claim": "Continue the selected claim"}
            if target == current:
                alternatives = dict(reversed(alternatives.items()))
            decision = await planner.select({"claim": "C" + str(known.index(current)+1),
                "cues": cues, "new_clause": bool(i), "known_count": len(known)}, alternatives)
            if decision == "continue_claim" and not i and "new_claim" not in cues:
                target = current
            elif decision == "start_claim" and ("new_claim" in cues or i or "different_member" in cues):
                if target == current:
                    target = "Claim " + str(len(known)+1)
                    while target in known:
                        target += " (new)"
        batches.append((target, piece))
        if target not in known:
            known.append(target)
        current = target
    return batches


async def conversation(workspace, selected, message, docs):
    planner = TurnPlanner()
    if not workspace.claims and (workspace.goals or workspace.facts or workspace.pending):
        workspace.active = selected or workspace.active or "Claim 1"
        workspace.claims[workspace.active] = Context(**workspace.model_dump(include=set(Context.model_fields)))
    if not docs and workspace.claims and re.search(r"\b(all|both|every) claims?\b", message, re.I) and re.search(r"summari[sz]e|summary|status|recap", message, re.I):
        entries = []
        for name, case in workspace.claims.items():
            if case.pending in QUESTIONS:
                entries.append(f"{name} — {QUESTIONS[case.pending]}")
            elif case.goals:
                entries.append(name + "\n" + render(case, case.goals)["message"])
        return {"status": "clarify" if any(c.pending for c in workspace.claims.values()) else "resolved",
                "message": "\n\n".join(entries), "context": workspace.model_dump(),
                "planner": "Deterministic planner", "trace": [{"claim": "Household", "planner": "Deterministic planner", "tool": "summarize_claims"}]}
    batches = await route_turn(workspace, selected.strip(), message, docs, planner)
    if len(batches) > 8 or len(set(workspace.claims) | {name for name, _ in batches}) > 32:
        raise HTTPException(422, "Use up to eight claim sections per turn and 32 per conversation.")
    if len(batches) > 1 and docs:
        raise HTTPException(422, "Send documents with one selected claim so each file has a clear owner.")
    replies = []
    for name, body in batches:
        if not name or len(name) > 100:
            raise HTTPException(422, "Give each claim a name of up to 100 characters.")
        ctx = workspace.claims.setdefault(name, Context())
        if not ctx.goals and planner.key and not goals_for(body):
            cues = [cue for cue, pattern in ROUTING_CUES.items() if re.search(pattern, body, re.I)]
            possible = {"priority": "order", "benefit_question": "estimate", "authorization": "letter"}
            candidates = {possible[c]: "Investigate " + possible[c] for c in cues if c in possible}
            if candidates:
                candidates["clarify_intent"] = "Ask which outcome is needed if intent is uncertain"
                outcome = await planner.select({"claim": "C" + str(list(workspace.claims).index(name)+1),
                                                "cues": cues}, candidates)
                if outcome != "clarify_intent":
                    ctx.goals = [outcome]
        missing = ingest(ctx, body, docs)
        token = "C" + str(list(workspace.claims).index(name) + 1)
        # No user-defined strings, OCR, filenames, identifiers or free text cross this boundary.
        snapshot = {"claim": token, "goals": ctx.goals, "missing": missing, "completed": []}
        if missing:
            actions = {"ask_" + field: QUESTIONS[field] for field in missing}
            tool = await planner.select(snapshot, actions)
            reply = clarify(ctx, tool.removeprefix("ask_"))["message"]
        else:
            ctx.pending = ""
            actions = {"order": "Report verified payer sequence", "estimate": "Calculate coordinated payments", "letter": "Draft requested authorization letter"}
            remaining = {k: actions[k] for k in ctx.goals}
            outputs = []
            while remaining:
                goal = await planner.select(snapshot, remaining)
                result = render(ctx, [goal])["message"].splitlines()[:-1]
                outputs.extend(result)
                snapshot["completed"].append(goal)
                del remaining[goal]
            reply = "\n".join(dict.fromkeys(outputs)) + "\nIllustrative, not an insurer decision."
        replies.append((name + "\n" if len(workspace.claims) > 1 else "") + reply)
    active = next((name for name, _ in batches if workspace.claims[name].pending), batches[-1][0])
    current = workspace.claims[active]
    context = {**current.model_dump(), "active": active, "claims": {k:v.model_dump() for k,v in workspace.claims.items()}}
    return {"status": "clarify" if any(workspace.claims[n].pending for n,_ in batches) else "resolved",
            "message": "\n\n".join(replies), "context": context, "planner": planner.trace[-1]["planner"],
            "planner_notice": planner.notice, "trace": planner.trace}

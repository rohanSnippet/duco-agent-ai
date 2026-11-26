"""Stateless, evidence-driven clarification for one claim under dual coverage."""
import re
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Literal

from fastapi import File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field, ValidationError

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


def advance(ctx, message, documents):
    ctx.evidence.extend(documents)
    inputs = [message, *documents]
    requested = goals_for(message)
    if not ctx.goals:
        ctx.goals = requested or goals_for("\n".join(documents))
    elif not ctx.pending:
        ctx.goals = requested or ctx.goals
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
    missing = next((k for k in needed if not valid(k, f.get(k, ""))), "")
    ctx.pending = missing
    if missing:
        prompt = QUESTIONS[missing]
        if missing.endswith("_terms"):
            prompt += " Example format: 5000; 20%; 75000."
        if missing == "allowed":
            totals = re.findall(r"(?:total(?: due)?|allowed amount)\s*[:=]?\s*((?:₹|INR|Rs\.?)?\s*[\d,]+(?:\.\d{1,2})?)", "\n".join(ctx.evidence), re.I)
            if totals:
                prompt += " Amounts found in your documents: " + ", ".join(dict.fromkeys(x.strip() for x in totals)) + ". Please confirm."
        return {"status": "clarify", "context": ctx.model_dump(), "message": prompt}
    lines = []
    if "order" in ctx.goals or "estimate" in ctx.goals:
        lines.append(f"Primary: {f['primary']}. Secondary: {f['secondary']}.")
    if "estimate" in ctx.goals:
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
    if "letter" in ctx.goals:
        lines.append(f"Draft for provider review — To {f['recipient']}: Please review {f['service']} for [member ID]. Documented findings: {f['findings']}. Planned date: [date]. Facility: [facility]. Signed: [treating clinician].")
    return {"status": "resolved", "context": ctx.model_dump(), "message": "\n".join(lines) + "\nIllustrative, not an insurer decision."}


async def converse(user_query: str = Form(""), context: str = Form("{}"),
                   files: list[UploadFile] = File(default=[])):
    if not user_query.strip() and not files:
        raise HTTPException(422, "Enter a question, an answer or a document.")
    try:
        ctx = Context.model_validate_json(context)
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
    response = advance(ctx, user_query.strip(), docs)
    if any(not text.strip() for text in docs):
        response["message"] = "One file was unreadable. You can type its details or upload a clearer copy.\n" + response["message"]
    return response

from __future__ import annotations

import base64
import io
from typing import Any

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen.canvas import Canvas

from .engine import TERMS
from .money import indian_grouping


def make_letter(plan_id: str, claim: dict[str, Any], auth_status: dict[str, Any]) -> dict[str, Any]:
    recipient = TERMS[plan_id].name
    role = "primary insurer" if plan_id == claim["primary_plan"] else "secondary insurer"
    other = "Plan A / Insurer1" if plan_id == "B" else "Plan B / Insurer2"
    other_role = "secondary" if role == "primary insurer" else "primary"
    missing = ["Planned surgery date", "Facility name and address", "Surgeon name and credentials", "Member and policy ID", "Conservative-treatment history"]
    candidate_codes = "S83.5- (ACL tear; confirm laterality and encounter details), S83.2- (meniscus tear; confirm details)"
    code_lines = "\n".join(f"- {line['code']} — {line['description']} — {indian_grouping(line['amount'])}" for line in claim["lines"])
    medical_necessity = (
        "The MRI report documents a complete anterior cruciate ligament tear and a medial meniscus tear. "
        "The requested arthroscopic procedures are submitted for clinical review as treatment for these findings. "
        "The treating surgeon must confirm medical necessity, laterality, prior conservative treatment, and the final diagnosis codes."
    )
    status = auth_status.get("status", "required_draft_ready")
    patient_name = claim.get("member_name") or claim.get("member", "Patient").title()
    diagnoses_str = " and ".join(claim.get("diagnoses", ["Complete ligament/tendon tear"]))
    body = f"""PRIOR AUTHORIZATION REQUEST — DRAFT FOR PROVIDER REVIEW

Date: [Submission date]
To: {recipient} — Prior Authorization Department
Re: {patient_name} | Member ID: [Member ID] | Policy ID: [Policy ID]
Other coverage: {other}; this request is submitted to {recipient} as the {role}. {other} is expected to act as the {other_role} plan under this mock scenario.

Requested service: {claim.get('description', 'Surgical reconstruction')}
Planned date: [Planned surgery date]    Facility: [Facility name and address]
Surgeon: [Surgeon name, credentials, NPI]
Estimated charges: {indian_grouping(claim['billed'])}

Clinical findings: {diagnoses_str}, as documented in the attached MRI report. Confirm laterality before submission.
Candidate ICD-10 families for provider confirmation only: {candidate_codes}.

Requested CPT services:
{code_lines}

Medical-necessity statement: {medical_necessity}

Conservative treatment: [Insert dates, modalities, response, and reason surgery is appropriate. Not supplied in the sample records.]
Additional information requested by mock payer: {', '.join(auth_status.get('required_documents', [])) or 'None in this simulation'}.
Mock authorization status: {status.replace('_', ' ')}. This draft has not been submitted and is not an authorization decision.

Attachments: MRI report; surgeon estimate; relevant treatment notes [to be attached by provider].

Sincerely,

[Treating surgeon signature]
[Printed name and credentials]
[Practice, phone, fax, and NPI]
"""
    buffer = io.BytesIO()
    pdf = Canvas(buffer, pagesize=letter)
    width, height = letter
    pdf.setTitle(f"Draft pre-authorization request - Plan {plan_id}")
    y = height - 54
    for paragraph in body.splitlines():
        if y < 55:
            pdf.showPage()
            y = height - 54
        pdf.setFont("Helvetica-Bold" if paragraph.startswith("PRIOR AUTHORIZATION") else "Helvetica", 9 if not paragraph.startswith("PRIOR AUTHORIZATION") else 12)
        safe_paragraph = paragraph.replace("₹", "INR ").replace("—", "-")
        words = safe_paragraph.split()
        line = ""
        for word in words:
            candidate = f"{line} {word}".strip()
            if pdf.stringWidth(candidate, "Helvetica", 9) > width - 108:
                pdf.drawString(54, y, line)
                y -= 13
                line = word
            else:
                line = candidate
        if line:
            pdf.drawString(54, y, line)
        y -= 15
    pdf.save()
    return {"plan": plan_id, "recipient": recipient, "role": role, "status": status, "submission_status": auth_status.get("submission_status", "not_submitted"), "body": body, "filename": f"preauth-plan-{plan_id}.pdf", "pdf_base64": base64.b64encode(buffer.getvalue()).decode("ascii")}


def make_letters(claim: dict[str, Any], auth_by_plan: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    return [make_letter(plan, claim, auth_by_plan.get(plan, {})) for plan in ("A", "B")]

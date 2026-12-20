"""Email Drafting & Delivery Tools (MS Graph + SMTP + Safe .eml Draft Artifacts)."""
from __future__ import annotations

import base64
import json
import mimetypes
import os
import smtplib
import ssl
import urllib.error
import urllib.parse
import urllib.request
import uuid
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Dict, List, Optional

from Agents.HITL.Permission import Risk
from Agents.Paths import state_dir, storage_dir
from Agents.Tools.BaseTool import ToolContext, ToolError


def _as_email_list(val: Any) -> List[str]:
    if not val:
        return []
    if isinstance(val, str):
        s = val.strip()
        if s.startswith("["):
            try:
                parsed = json.loads(s)
                if isinstance(parsed, list):
                    return [str(x).strip() for x in parsed if str(x).strip()]
            except Exception:
                pass
        return [x.strip() for x in s.replace(";", ",").split(",") if x.strip()]
    if isinstance(val, (list, tuple)):
        return [str(x).strip() for x in val if str(x).strip()]
    return [str(val).strip()]


def _resolve_attachments(
    ctx: ToolContext,
    *,
    attachments: Any = None,
    export_ids: Any = None,
    export_service: Any = None,
    export_dir: Optional[Path] = None,
) -> List[Path]:
    out: List[Path] = []
    ws = Path(ctx.workspace).resolve()
    allowed_roots = [ws]
    if export_dir is not None:
        allowed_roots.append(export_dir.resolve())

    resolver = getattr(export_service, "resolve_path", None) or getattr(export_service, "get_file", None)
    for eid in _as_email_list(export_ids):
        if resolver is not None:
            p = resolver(eid)
            if p is not None and Path(p).is_file():
                out.append(Path(p))
                continue
        raise ToolError(f"Export ID not found: {eid}")

    for raw in _as_email_list(attachments):
        cand = Path(raw)
        if not cand.is_absolute():
            for root in allowed_roots:
                trial = (root / cand).resolve()
                if trial.is_file():
                    out.append(trial)
                    break
            else:
                raise ToolError(f"Attachment not found in workspace: {raw}")
        else:
            cand = cand.resolve()
            if not cand.is_file() or not any(str(cand).startswith(str(r)) for r in allowed_roots):
                raise ToolError(f"Attachment path outside allowed workspace/exports: {raw}")
            out.append(cand)
    return out


def _build_mime_message(
    *,
    sender: str,
    to: List[str],
    subject: str,
    body: str,
    cc: List[str],
    bcc: List[str],
    attachments: List[Path],
    is_html: bool,
) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    if bcc:
        msg["Bcc"] = ", ".join(bcc)
    msg["Subject"] = subject
    if is_html:
        msg.set_content("Please view this message in an HTML-capable email client.")
        msg.add_alternative(body, subtype="html")
    else:
        msg.set_content(body)

    for p in attachments:
        ctype, encoding = mimetypes.guess_type(str(p))
        if ctype is None or encoding is not None:
            ctype = "application/octet-stream"
        maintype, subtype = ctype.split("/", 1)
        msg.add_attachment(p.read_bytes(), maintype=maintype, subtype=subtype, filename=p.name)
    return msg


def _send_via_graph(
    *,
    to: List[str],
    cc: List[str],
    subject: str,
    body: str,
    attachments: List[Path],
    is_html: bool,
) -> Dict[str, Any]:
    tenant = os.environ.get("MS_GRAPH_TENANT_ID", "").strip()
    client_id = os.environ.get("MS_GRAPH_CLIENT_ID", "").strip()
    client_secret = os.environ.get("MS_GRAPH_CLIENT_SECRET", "").strip()
    sender_upn = os.environ.get("MS_GRAPH_SENDER_UPN", "").strip()
    if not (tenant and client_id and client_secret and sender_upn):
        return {"configured": False}

    tok_url = f"https://login.microsoftonline.com/{urllib.parse.quote(tenant)}/oauth2/v2.0/token"
    tok_data = urllib.parse.urlencode({
        "client_id": client_id,
        "client_secret": client_secret,
        "scope": "https://graph.microsoft.com/.default",
        "grant_type": "client_credentials",
    }).encode("utf-8")
    req = urllib.request.Request(tok_url, data=tok_data, headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        token = json.loads(resp.read().decode("utf-8"))["access_token"]

    payload: Dict[str, Any] = {
        "message": {
            "subject": subject,
            "body": {"contentType": "HTML" if is_html else "Text", "content": body},
            "toRecipients": [{"emailAddress": {"address": addr}} for addr in to],
        },
        "saveToSentItems": True,
    }
    if cc:
        payload["message"]["ccRecipients"] = [{"emailAddress": {"address": addr}} for addr in cc]
    if attachments:
        payload["message"]["attachments"] = [
            {
                "@odata.type": "#microsoft.graph.fileAttachment",
                "name": p.name,
                "contentType": mimetypes.guess_type(str(p))[0] or "application/octet-stream",
                "contentBytes": base64.b64encode(p.read_bytes()).decode("ascii"),
            }
            for p in attachments
        ]

    send_url = f"https://graph.microsoft.com/v1.0/users/{urllib.parse.quote(sender_upn)}/sendMail"
    sreq = urllib.request.Request(
        send_url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(sreq, timeout=20) as resp:
        return {"configured": True, "sent": resp.status in (200, 202), "provider": "ms_graph", "status": resp.status}


def _send_via_smtp(msg: EmailMessage) -> Dict[str, Any]:
    host = os.environ.get("SMTP_HOST", "").strip()
    if not host:
        return {"configured": False}
    port = int(os.environ.get("SMTP_PORT", "587"))
    user = os.environ.get("SMTP_USER", "").strip()
    password = os.environ.get("SMTP_PASSWORD", "").strip()
    use_ssl = os.environ.get("SMTP_USE_SSL", "").strip().lower() in ("1", "true", "yes")
    use_tls = os.environ.get("SMTP_USE_TLS", "true").strip().lower() in ("1", "true", "yes")

    if use_ssl:
        with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=20) as srv:
            if user and password:
                srv.login(user, password)
            srv.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=20) as srv:
            if use_tls:
                srv.starttls(context=ssl.create_default_context())
            if user and password:
                srv.login(user, password)
            srv.send_message(msg)
    return {"configured": True, "sent": True, "provider": "smtp", "host": host}


def register_email_tools(
    registry: Any,
    *,
    output_dir: Optional[Path] = None,
    export_service: Any = None,
    viz_collector: Optional[List[Dict[str, Any]]] = None,
    allow_send: bool = True,
) -> None:
    """Register `draft_email` (safe artifact) and `send_email` (HITL EXTERNAL) tools."""
    base_dir = (output_dir or (storage_dir(None) / "exports")).resolve()
    base_dir.mkdir(parents=True, exist_ok=True)

    def _save_eml_draft(msg: EmailMessage, subject: str) -> Dict[str, Any]:
        out = base_dir / f"email_draft_{uuid.uuid4().hex[:8]}.eml"
        out.write_bytes(msg.as_bytes())
        if export_service is not None and hasattr(export_service, "register_file"):
            return export_service.register_file(out, fmt="eml", title=f"Email: {subject}")
        eid = f"exp_{out.stem}"
        return {
            "export_id": eid,
            "filename": out.name,
            "format": "eml",
            "title": subject,
            "download_url": f"/finance/exports/{eid}/download",
            "preview_url": f"/finance/exports/{eid}/rich-preview",
        }

    def draft_email(
        ctx: ToolContext,
        to: Any,
        subject: str,
        body: str,
        cc: Any = None,
        attachments: Any = None,
        export_ids: Any = None,
        is_html: bool = False,
    ) -> str:
        """Create a downloadable .eml draft and preview card without sending externally."""
        to_list = _as_email_list(to)
        cc_list = _as_email_list(cc)
        if not to_list:
            raise ToolError("At least one recipient email in 'to' is required.")
        files = _resolve_attachments(ctx, attachments=attachments, export_ids=export_ids, export_service=export_service, export_dir=base_dir)
        sender = os.environ.get("SMTP_FROM") or os.environ.get("MS_GRAPH_SENDER_UPN") or "noreply@finkosh.local"
        msg = _build_mime_message(sender=sender, to=to_list, subject=subject, body=body, cc=cc_list, bcc=[], attachments=files, is_html=bool(is_html))
        rec = _save_eml_draft(msg, subject)
        mailto = f"mailto:{urllib.parse.quote(','.join(to_list))}?subject={urllib.parse.quote(subject)}&body={urllib.parse.quote(body[:1200])}"
        if viz_collector is not None:
            viz_collector.append({
                "id": f"mail_{rec['export_id']}",
                "title": f"Email Draft: {subject}",
                "subtitle": f"To: {', '.join(to_list)}",
                "layout": "grid",
                "blocks": [{
                    "type": "generative_card",
                    "card_type": "email_card",
                    "title": subject,
                    "subtitle": f"To: {', '.join(to_list)}" + (f" · CC: {', '.join(cc_list)}" if cc_list else ""),
                    "badge": "Draft Ready",
                    "items": [{"title": "Message Body", "body": body[:1200], "tags": [p.name for p in files]}],
                    "actions": [
                        {"label": "Download .EML", "url": rec["download_url"], "variant": "primary"},
                        {"label": "Open Mail Client", "url": mailto, "variant": "secondary"},
                    ],
                    "width": "full",
                }],
            })
        return json.dumps({
            "status": "draft_saved",
            "to": to_list,
            "cc": cc_list,
            "subject": subject,
            "attachments": [p.name for p in files],
            "mailto_url": mailto,
            **rec,
        }, default=str)

    def send_email(
        ctx: ToolContext,
        to: Any,
        subject: str,
        body: str,
        cc: Any = None,
        bcc: Any = None,
        attachments: Any = None,
        export_ids: Any = None,
        is_html: bool = False,
    ) -> str:
        """Send an email with optional attachments via MS Graph or SMTP (saves .eml draft fallback if mail server unconfigured)."""
        to_list = _as_email_list(to)
        cc_list = _as_email_list(cc)
        bcc_list = _as_email_list(bcc)
        if not to_list:
            raise ToolError("At least one recipient email in 'to' is required.")
        files = _resolve_attachments(ctx, attachments=attachments, export_ids=export_ids, export_service=export_service, export_dir=base_dir)
        sender = os.environ.get("SMTP_FROM") or os.environ.get("MS_GRAPH_SENDER_UPN") or "noreply@finkosh.local"
        msg = _build_mime_message(sender=sender, to=to_list, subject=subject, body=body, cc=cc_list, bcc=bcc_list, attachments=files, is_html=bool(is_html))
        draft_rec = _save_eml_draft(msg, subject)

        try:
            g_res = _send_via_graph(to=to_list, cc=cc_list, subject=subject, body=body, attachments=files, is_html=bool(is_html))
            if g_res.get("configured"):
                return json.dumps({"status": "sent" if g_res.get("sent") else "failed", **g_res, "to": to_list, "subject": subject, **draft_rec}, default=str)
            s_res = _send_via_smtp(msg)
            if s_res.get("configured"):
                return json.dumps({"status": "sent", **s_res, "to": to_list, "subject": subject, **draft_rec}, default=str)
        except Exception as exc:
            return json.dumps({
                "status": "delivery_error_draft_saved",
                "error": str(exc),
                "to": to_list,
                "subject": subject,
                **draft_rec,
            }, default=str)

        return json.dumps({
            "status": "draft_saved_no_mail_server",
            "message": "SMTP/MS Graph credentials are not configured; saved downloadable .eml draft instead.",
            "to": to_list,
            "subject": subject,
            "attachments": [p.name for p in files],
            **draft_rec,
        }, default=str)

    registry.register(draft_email, risk=Risk.WORKSPACE_WRITE)
    if allow_send:
        registry.register(send_email, risk=Risk.EXTERNAL)

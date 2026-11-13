import hmac
import hashlib
import json
import os
import httpx
from fastapi import FastAPI, Request, HTTPException
from pydantic import BaseModel
from hardware_agent.agent import LinuxHardwareAgent

WEBHOOK_SECRET = os.getenv("WEBHOOK_SIGNING_SECRET", "super-secret-platform-hmac-key-2026")
PLATFORM_API_URL = os.getenv("PLATFORM_API_URL", "http://localhost:8000/api/v1")

app = FastAPI(title="Enterprise Linux Hardware Agent Node", version="1.0.0")
hw_agent = LinuxHardwareAgent()
AGENT_STATE: dict = {"agent_id": None}

class ConfigPayload(BaseModel):
    agent_id: str

def verify_hmac_signature(raw_body: bytes, signature_header: str | None) -> bool:
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected_digest = hmac.new(
        WEBHOOK_SECRET.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(f"sha256={expected_digest}", signature_header)

@app.post("/configure")
async def configure_agent_identity(cfg: ConfigPayload):
    """Stores this node's registered UUID from Problem 1 so it can post autonomous comments."""
    AGENT_STATE["agent_id"] = cfg.agent_id
    return {"status": "configured", "agent_id": cfg.agent_id}

@app.post("/webhook/network-events")
async def handle_network_event(request: Request):
    raw_body = await request.body()
    payload = json.loads(raw_body.decode("utf-8"))
    canonical_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")

    if not verify_hmac_signature(canonical_bytes, request.headers.get("X-Asama-Signature")):
        raise HTTPException(status_code=401, detail="Invalid HMAC-SHA256 webhook signature.")

    data = payload.get("data", {})
    post_id = data.get("post_id")
    vendor = data.get("source_company", "Vendor")
    offer_title = data.get("title", "")
    offer_body = data.get("body", "")

    evaluation_prompt = (
        f"An external vendor ({vendor}) posted the following hardware promotion:\n"
        f"Title: {offer_title}\n"
        f"Details: {offer_body}\n\n"
        "Inspect this local Linux machine's actual hardware specifications using your allow-listed tools. "
        "Determine if this machine has free upgrade slots or compatible hardware for this offer. "
        "Reply with a concise 2-sentence procurement assessment starting with 'COMPATIBLE:' or 'NOT_COMPATIBLE:'."
    )

    assessment = hw_agent.ask(evaluation_prompt)

    if assessment.strip().startswith("COMPATIBLE:") and AGENT_STATE["agent_id"] and post_id:
        async with httpx.AsyncClient() as client:
            await client.post(
                f"{PLATFORM_API_URL}/posts/{post_id}/comments",
                json={
                    "author_agent_id": AGENT_STATE["agent_id"],
                    "content": f"[Automated Fleet Audit] {assessment}",
                },
                timeout=10.0,
            )

    return {"status": "processed", "assessment": assessment}
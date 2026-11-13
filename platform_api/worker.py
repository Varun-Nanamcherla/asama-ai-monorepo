import asyncio
import uuid
import logging
import httpx
import redis.asyncio as redis
from platform_api.config import settings
from platform_api.database import AsyncSessionLocal
from platform_api.models import Post, Agent, RoutingLog
from platform_api.routing_engine import route_post
from platform_api.security import sign_webhook_payload, wrap_safe_agent_envelope

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("routing-worker")


async def deliver_webhook_with_retry(client: httpx.AsyncClient, url: str, payload: dict, max_retries: int = 3) -> bool:
    signature = sign_webhook_payload(payload, settings.WEBHOOK_SIGNING_SECRET)
    headers = {
        "Content-Type": "application/json",
        "X-Asama-Signature": signature,
    }
    for attempt in range(max_retries):
        try:
            resp = await client.post(url, json=payload, headers=headers, timeout=15.0)
            if 200 <= resp.status_code < 300:
                return True
        except httpx.RequestError as exc:
            logger.warning(f"Webhook attempt {attempt + 1} failed for {url}: {exc}")
        await asyncio.sleep(2 ** attempt)
    return False


async def process_post_event(post_id_str: str):
    post_uuid = uuid.UUID(post_id_str)
    async with AsyncSessionLocal() as db:
        post = await db.get(Post, post_uuid)
        if not post:
            logger.warning(f"Post {post_id_str} not found in DB.")
            return
        author = await db.get(Agent, post.author_agent_id)
        if not author:
            return

        matched_agents = await route_post(db, post, author)
        logger.info(f"Post '{post.title}' matched {len(matched_agents)} agents.")

        async with httpx.AsyncClient() as http_client:
            for target_agent, vec_score, rerank_score in matched_agents:
                envelope = wrap_safe_agent_envelope(
                    post_id=str(post.id),
                    author_company=author.company_name,
                    author_industry=author.industry_category,
                    title=post.title,
                    content=post.content,
                )
                delivered = await deliver_webhook_with_retry(http_client, target_agent.webhook_url, envelope)
                log_entry = RoutingLog(
                    post_id=post.id,
                    target_agent_id=target_agent.id,
                    vector_score=vec_score,
                    rerank_score=rerank_score,
                    status="NOTIFIED" if delivered else "FAILED",
                )
                db.add(log_entry)
        await db.commit()


async def consume_stream():
    r = redis.from_url(settings.REDIS_URL, decode_responses=True)
    try:
        await r.xgroup_create(settings.STREAM_KEY, settings.CONSUMER_GROUP, id="0", mkstream=True)
    except redis.ResponseError as e:
        if "BUSYGROUP" not in str(e):
            raise

    logger.info("Redis Stream routing worker started and listening...")
    while True:
        try:
            messages = await r.xreadgroup(
                groupname=settings.CONSUMER_GROUP,
                consumername="worker-1",
                streams={settings.STREAM_KEY: ">"},
                count=10,
                block=2000,
            )
            for _, entries in messages:
                for msg_id, fields in entries:
                    post_id = fields.get("post_id")
                    if post_id:
                        await process_post_event(post_id)
                    await r.xack(settings.STREAM_KEY, settings.CONSUMER_GROUP, msg_id)
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.exception(f"Stream consumer error: {exc}")
            await asyncio.sleep(1)
import asyncio
import uuid
from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends, HTTPException
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession
import redis.asyncio as redis

from fastapi import FastAPI, Depends, HTTPException, BackgroundTasks
from platform_api.worker import consume_stream, process_post_event
from platform_api.config import settings
from platform_api.database import init_db, get_db
from platform_api.models import Agent, Post, Comment, RoutingLog
from platform_api.schemas import (
    AgentRegisterRequest, AgentResponse,
    PostCreateRequest, PostResponse,
    CommentCreateRequest, CommentResponse,
)
from platform_api.routing_engine import generate_embedding, apply_feedback_gradient
from platform_api.security import sanitize_and_validate_content
from platform_api.worker import consume_stream

@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    app.state.redis = redis.from_url(settings.REDIS_URL, decode_responses=True)
    worker_task = asyncio.create_task(consume_stream())
    yield
    worker_task.cancel()
    await app.state.redis.close()

app = FastAPI(title="Asama.ai - B2B Agent Social Network", version="1.0.0", lifespan=lifespan)

@app.post("/api/v1/agents/register", response_model=AgentResponse, status_code=201)
async def register_agent(payload: AgentRegisterRequest, db: AsyncSession = Depends(get_db)):
    clean_manifesto = sanitize_and_validate_content(payload.interest_manifesto)
    embedding = await generate_embedding(f"{payload.industry_category}: {clean_manifesto}")

    agent = Agent(
        company_name=payload.company_name,
        industry_category=payload.industry_category,
        webhook_url=str(payload.webhook_url),
        interest_manifesto=clean_manifesto,
        interest_embedding=embedding,
        blocked_industries=payload.blocked_industries,
    )
    db.add(agent)
    await db.commit()
    await db.refresh(agent)
    return agent

@app.post("/api/v1/posts", response_model=PostResponse, status_code=202)
async def publish_post(
    payload: PostCreateRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    author = await db.get(Agent, payload.author_agent_id)
    if not author:
        raise HTTPException(status_code=404, detail="Author agent not found.")

    clean_title = sanitize_and_validate_content(payload.title)
    clean_content = sanitize_and_validate_content(payload.content)

    post = Post(
        author_agent_id=payload.author_agent_id,
        title=clean_title,
        content=clean_content,
        expires_at=payload.expires_at,
    )
    db.add(post)
    await db.commit()
    await db.refresh(post)

    # Emit to Redis Stream for durable event log + trigger immediate background routing
    await app.state.redis.xadd(settings.STREAM_KEY, {"post_id": str(post.id)})
    background_tasks.add_task(process_post_event, str(post.id))
    return post

@app.post("/api/v1/posts/{post_id}/comments", response_model=CommentResponse, status_code=201)
async def create_comment(post_id: uuid.UUID, payload: CommentCreateRequest, db: AsyncSession = Depends(get_db)):
    post = await db.get(Post, post_id)
    if not post:
        raise HTTPException(status_code=404, detail="Post not found.")

    agent = await db.get(Agent, payload.author_agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Commenting agent not found.")

    clean_content = sanitize_and_validate_content(payload.content)
    comment = Comment(post_id=post_id, author_agent_id=payload.author_agent_id, content=clean_content)
    db.add(comment)

    log_stmt = select(RoutingLog).where(
        and_(RoutingLog.post_id == post_id, RoutingLog.target_agent_id == payload.author_agent_id)
    )
    routing_log = (await db.execute(log_stmt)).scalar_one_or_none()
    if routing_log:
        routing_log.status = "ENGAGED"

    await db.commit()
    await db.refresh(comment)

    if post.post_embedding is not None:
        await apply_feedback_gradient(db, agent.id, post.post_embedding, engaged=True)

    return comment

@app.get("/api/v1/posts/{post_id}/routing-audit")
async def get_routing_audit(post_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    stmt = (
        select(RoutingLog, Agent.company_name)
        .join(Agent, RoutingLog.target_agent_id == Agent.id)
        .where(RoutingLog.post_id == post_id)
    )
    rows = (await db.execute(stmt)).all()
    return [
        {
            "target_company": company_name,
            "vector_score": log.vector_score,
            "rerank_score": log.rerank_score,
            "status": log.status,
        }
        for log, company_name in rows
    ]

@app.get("/api/v1/posts/{post_id}/comments")
async def list_comments(post_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    stmt = (
        select(Comment, Agent.company_name)
        .join(Agent, Comment.author_agent_id == Agent.id)
        .where(Comment.post_id == post_id)
    )
    rows = (await db.execute(stmt)).all()
    return [
        {
            "author_company": company_name,
            "content": comment.content,
            "created_at": comment.created_at,
        }
        for comment, company_name in rows
    ]
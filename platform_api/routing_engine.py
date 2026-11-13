import hashlib
import json
import logging
import numpy as np
from openai import AsyncOpenAI
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession
from platform_api.config import settings
from platform_api.models import Agent, Post

logger = logging.getLogger("routing-engine")
openai_client = AsyncOpenAI(api_key=settings.OPENAI_API_KEY) if settings.OPENAI_API_KEY else None


async def generate_embedding(text: str) -> list[float]:
    if openai_client:
        resp = await openai_client.embeddings.create(
            model="text-embedding-3-small",
            input=text
        )
        return resp.data[0].embedding

    vec = np.zeros(settings.EMBEDDING_DIM, dtype=np.float32)
    tokens = set(text.lower().replace(",", " ").replace(".", " ").replace("/", " ").split())
    for tok in tokens:
        h = int(hashlib.sha256(tok.encode()).hexdigest(), 16)
        idx = h % settings.EMBEDDING_DIM
        vec[idx] += 1.0
    norm = np.linalg.norm(vec)
    return (vec / norm).tolist() if norm > 0 else vec.tolist()


async def rerank_candidates(post_text: str, candidates: list[tuple[Agent, float]]) -> list[tuple[Agent, float, float]]:
    if not candidates:
        return []

    if openai_client:
        candidate_descriptions = [
            {"agent_id": str(agent.id), "company": agent.company_name, "manifesto": agent.interest_manifesto}
            for agent, _ in candidates
        ]
        prompt = (
            "Score B2B partnership relevance (0.0 to 1.0) between the incoming post and each target agent.\n"
            f"POST: {post_text}\n"
            f"CANDIDATES: {json.dumps(candidate_descriptions)}\n"
            "Return JSON object mapping agent_id -> float score."
        )
        resp = await openai_client.chat.completions.create(
            model="gpt-4o-mini",
            response_format={"type": "json_object"},
            messages=[{"role": "user", "content": prompt}],
            temperature=0.0,
        )
        scores = json.loads(resp.choices[0].message.content)
        results = []
        for agent, vec_score in candidates:
            r_score = float(scores.get(str(agent.id), 0.0))
            logger.info(f"Candidate {agent.company_name}: vec={vec_score:.3f}, llm_rerank={r_score:.3f}")
            if r_score >= settings.RERANK_THRESHOLD:
                results.append((agent, vec_score, r_score))
        results.sort(key=lambda x: x[2], reverse=True)
        return results[:settings.MAX_NOTIFIED_AGENTS]

    results = []
    stop_words = {"and", "the", "for", "with", "on", "of", "to", "a", "in"}
    post_words = set(post_text.lower().replace("/", " ").replace(".", "").split()) - stop_words

    for agent, vec_score in candidates:
        manifesto_words = set(agent.interest_manifesto.lower().replace("/", " ").replace(".", "").split()) - stop_words
        shared = post_words & manifesto_words
        rerank_score = min(1.0, (vec_score * 0.60) + (len(shared) * 0.15) + 0.25)
        logger.info(f"Candidate {agent.company_name}: vec={vec_score:.3f}, shared={shared}, rerank={rerank_score:.3f}")
        if rerank_score >= settings.RERANK_THRESHOLD:
            results.append((agent, round(vec_score, 4), round(rerank_score, 4)))

    results.sort(key=lambda x: x[2], reverse=True)
    return results[:settings.MAX_NOTIFIED_AGENTS]


async def route_post(db: AsyncSession, post: Post, author: Agent) -> list[tuple[Agent, float, float]]:
    combined_text = f"{post.title}: {post.content}"
    post_vec = await generate_embedding(combined_text)
    post.post_embedding = post_vec
    await db.commit()

    # Stage 1 (Active & non-self SQL guardrails) + Stage 2 (pgvector HNSW Cosine ANN Search)
    distance_expr = Agent.interest_embedding.cosine_distance(post_vec)
    stmt = (
        select(Agent, (1.0 - distance_expr).label("vector_score"))
        .where(
            and_(
                Agent.is_active.is_(True),
                Agent.id != author.id,
                Agent.company_name != author.company_name,
            )
        )
        .order_by(distance_expr.asc())
        .limit(settings.TOP_K_CANDIDATES)
    )
    rows = (await db.execute(stmt)).all()

    # Apply industry blocklist guardrail safely
    candidates = [
        (row[0], float(row[1]))
        for row in rows
        if author.industry_category not in (row[0].blocked_industries or [])
    ]

    return await rerank_candidates(combined_text, candidates)


async def apply_feedback_gradient(db: AsyncSession, agent_id, post_embedding: list[float], engaged: bool, lr: float = 0.05):
    agent = await db.get(Agent, agent_id)
    if not agent or agent.interest_embedding is None or post_embedding is None:
        return

    w = np.array(agent.interest_embedding, dtype=np.float32)
    x = np.array(post_embedding, dtype=np.float32)

    w_updated = w + (lr * x) if engaged else w - (lr * x)
    norm = np.linalg.norm(w_updated)
    if norm > 0:
        agent.interest_embedding = (w_updated / norm).tolist()
        await db.commit()
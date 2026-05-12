import os
import uuid
import asyncio
from pathlib import Path

from qdrant_client import AsyncQdrantClient
from qdrant_client.models import Distance, VectorParams, PointStruct
from sentence_transformers import SentenceTransformer

QDRANT_HOST = os.getenv("QDRANT_HOST", "localhost")
QDRANT_PORT = int(os.getenv("QDRANT_PORT", "6333"))

RUNBOOKS_COLLECTION  = "runbooks"
LEARNED_COLLECTION   = "learned_knowledge"
VECTOR_SIZE          = 384   # all-MiniLM-L6-v2 output dimension
CHUNK_SIZE           = 250   # words per chunk


class RAGManager:
    def __init__(self):
        self.client  = AsyncQdrantClient(host=QDRANT_HOST, port=QDRANT_PORT)
        self.encoder = SentenceTransformer("all-MiniLM-L6-v2")

    # ── Setup ──────────────────────────────────────────────────────────────

    async def init_collections(self):
        """Create collections if they don't exist."""
        existing = await self.client.get_collections()
        names = {c.name for c in existing.collections}
        for cname in (RUNBOOKS_COLLECTION, LEARNED_COLLECTION):
            if cname not in names:
                await self.client.create_collection(
                    collection_name=cname,
                    vectors_config=VectorParams(size=VECTOR_SIZE, distance=Distance.COSINE),
                )
                print(f"[RAG] Created collection: {cname}")

    async def collection_is_empty(self) -> bool:
        try:
            info = await self.client.get_collection(RUNBOOKS_COLLECTION)
            return (info.vectors_count or 0) == 0
        except Exception:
            return True

    # ── Ingestion ──────────────────────────────────────────────────────────

    def _chunk_text(self, text: str) -> list[str]:
        words = text.split()
        return [
            " ".join(words[i: i + CHUNK_SIZE])
            for i in range(0, len(words), CHUNK_SIZE)
        ]

    async def ingest_texts(self, texts: list[str], collection: str = RUNBOOKS_COLLECTION):
        if not texts:
            return
        loop = asyncio.get_event_loop()
        vectors = await loop.run_in_executor(
            None, lambda: self.encoder.encode(texts).tolist()
        )
        points = [
            PointStruct(
                id=str(uuid.uuid4()),
                vector=vec,
                payload={"text": txt},
            )
            for txt, vec in zip(texts, vectors)
        ]
        await self.client.upsert(collection_name=collection, points=points)

    async def ingest_directory(self, directory: str):
        """Ingest all .txt and .md files in a directory."""
        p = Path(directory)
        if not p.exists():
            print(f"[RAG] Knowledge base directory not found: {directory}")
            return
        all_chunks: list[str] = []
        for fpath in p.glob("**/*"):
            if fpath.suffix in (".txt", ".md"):
                content = fpath.read_text(encoding="utf-8", errors="ignore")
                all_chunks.extend(self._chunk_text(content))
                print(f"[RAG] Ingested: {fpath.name} ({len(content)} chars)")
        if all_chunks:
            await self.ingest_texts(all_chunks)
            print(f"[RAG] Stored {len(all_chunks)} chunks in '{RUNBOOKS_COLLECTION}'")
        else:
            print("[RAG] No text files found to ingest.")

    # ── Search ─────────────────────────────────────────────────────────────

    async def search(self, query: str, k: int = 3) -> str:
        try:
            loop = asyncio.get_event_loop()
            vector = await loop.run_in_executor(
                None, lambda: self.encoder.encode([query])[0].tolist()
            )
            results, learned = await asyncio.gather(
                self.client.search(RUNBOOKS_COLLECTION, query_vector=vector, limit=k),
                self.client.search(LEARNED_COLLECTION,  query_vector=vector, limit=2),
            )
            parts = []
            for r in results:
                parts.append(f"[Runbook] {r.payload['text']}")
            for r in learned:
                parts.append(f"[Past Resolution] {r.payload['text']}")
            return "\n\n---\n\n".join(parts) if parts else "No relevant context found."
        except Exception as e:
            return f"(RAG unavailable: {e})"

    # ── Learning ───────────────────────────────────────────────────────────

    async def store_learned_knowledge(self, incident_desc: str, summary: str, history: list):
        steps = "\n".join(
            f"  Step {h['attempt_number']}: {h['tool_name']}({h.get('tool_args',{})}) "
            f"→ {'✅' if h.get('status')=='EXECUTED' else '❌'}"
            for h in history
        )
        text = (
            f"Incident: {incident_desc}\n"
            f"Resolution: {summary}\n"
            f"Steps taken:\n{steps}"
        )
        await self.ingest_texts([text], collection=LEARNED_COLLECTION)
        print(f"[RAG] Stored new learned knowledge for future incidents.")


rag_manager = RAGManager()

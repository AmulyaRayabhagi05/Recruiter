"""Builds the configured implementation of each outside service. The only place
that switches on Settings kinds, so adding a provider touches one file."""

import os

from app.adapters.fastembed_embedder import FastEmbedEmbedder
from app.adapters.groq_client import GroqChat
from app.adapters.groq_extractor import GroqExtractor
from app.adapters.groq_jd_reader import GroqJdReader
from app.adapters.groq_skill_proposer import GroqSkillProposer
from app.adapters.hash_embedder import HashEmbedder
from app.adapters.heuristic_extractor import HeuristicExtractor
from app.adapters.local_file_store import LocalFileStore
from app.adapters.null_skill_proposer import NullSkillProposer
from app.adapters.r2_file_store import R2FileStore
from app.core.config import EmbedderKind, ExtractorKind, FileStoreKind, Settings
from app.interfaces.embedder import Embedder
from app.interfaces.extractor import Extractor
from app.interfaces.file_store import FileStore
from app.interfaces.jd_reader import JdReader
from app.interfaces.skill_proposer import SkillProposer


def _secret(value: object) -> str:
    # Settings validation guarantees these are present for the chosen kind.
    return value.get_secret_value()  # type: ignore[attr-defined, no-any-return]


def build_file_store(s: Settings) -> FileStore:
    if s.file_store is FileStoreKind.R2:
        return R2FileStore(
            endpoint_url=str(s.r2_endpoint_url),
            bucket=str(s.r2_bucket),
            access_key_id=_secret(s.r2_access_key_id),
            secret=_secret(s.r2_secret_access_key),
        )
    return LocalFileStore(s.file_store_dir)


def _groq(s: Settings) -> GroqChat:
    return GroqChat(_secret(s.groq_api_key), s.groq_model, s.llm_min_interval_seconds)


def build_extractor(s: Settings) -> Extractor:
    if s.extractor is ExtractorKind.GROQ:
        return GroqExtractor(_groq(s))
    return HeuristicExtractor()


def build_skill_proposer(s: Settings) -> SkillProposer:
    # Follows EXTRACTOR: the same LLM (or none, offline) does both jobs.
    if s.extractor is ExtractorKind.GROQ:
        return GroqSkillProposer(_groq(s))
    return NullSkillProposer()


def build_jd_reader(s: Settings) -> JdReader | None:
    # Follows EXTRACTOR like the proposer. None: the rules read job descriptions alone.
    if s.extractor is ExtractorKind.GROQ:
        return GroqJdReader(_groq(s))
    return None


def build_embedder(s: Settings) -> Embedder:
    if s.embedder is EmbedderKind.FASTEMBED:
        threads = min(s.embed_threads, os.cpu_count() or 1)
        return FastEmbedEmbedder(s.embedding_model, s.embedding_dim, threads)
    return HashEmbedder(s.embedding_dim)

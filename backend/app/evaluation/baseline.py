"""Lexical hashing embedder for running the harness where the real model cannot be downloaded.

It hashes tokens into 384 buckets, so it behaves like a bag-of-words matcher and has NO semantic
understanding. Results obtained with it are plumbing checks, not quality numbers, and the report
labels them as such. It is never selected unless `--baseline-embedder` is passed explicitly.
"""

import hashlib
import math
import re


class HashingBaselineEmbedder:
    model_name = "lexical-hashing-baseline"
    dimension = 384

    def _vec(self, text: str) -> list[float]:
        vec = [0.0] * self.dimension
        for token in re.findall(r"[a-z0-9]+", text.lower()):
            vec[int(hashlib.sha256(token.encode()).hexdigest()[:8], 16) % self.dimension] += 1.0
        norm = math.sqrt(sum(x * x for x in vec)) or 1.0
        return [x / norm for x in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)

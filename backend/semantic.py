"""Local FAQ sentence vectors. No network downloads or customer text on disk."""
import logging
import os
import re
from math import sqrt
from functools import lru_cache
from pathlib import Path

logger = logging.getLogger("uvicorn.error.shramii.semantic")

# These are search examples only. All answers come from the approved catalogue.
EXAMPLES = {
    "inspection": ("What do I owe for the technician to diagnose the fault?",
                   "Is there a fee just to look at the appliance?",
                   "What is the price of a home inspection?", "जाँच करने के कितने पैसे लगेंगे"),
    "payment": ("Which payment methods are accepted?", "Can I settle the bill with cash?",
                "How can I pay the technician?", "Can I transfer the money using UPI?",
                "Do you accept electronic payments?"),
    "rescheduling": ("Is there a penalty for moving my appointment?",
                     "Does it cost extra to change my booking time?",
                     "Will I be charged to postpone the visit?", "समय बदलने के कितने पैसे लगेंगे"),
    "slots": ("What time windows can I choose?", "Are there any openings for a visit?",
              "Is a particular appointment slot available?", "Are there any technician openings?"),
}


class MiniLM:
    """CPU inference for the six-layer all-MiniLM-L6-v2 checkpoint, without PyTorch."""
    def __init__(self, folder):
        import numpy as np
        from safetensors.numpy import load_file
        from tokenizers import Tokenizer

        self.np = np
        self.tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self.tokenizer.no_padding()
        self.tokenizer.enable_truncation(max_length=96)
        self.weights = load_file(str(folder / "model.safetensors"))
        self.index = [(topic, self.encode(q)) for topic, questions in EXAMPLES.items()
                      for q in questions if q.isascii()]

    def encode(self, text):
        np, weights = self.np, self.weights
        ids = self.tokenizer.encode(text).ids
        size = len(ids)

        def norm(x, key):
            x = x - x.mean(-1, keepdims=True)
            x /= np.sqrt((x*x).mean(-1, keepdims=True) + 1e-12)
            return x * weights[key + ".weight"] + weights[key + ".bias"]

        def linear(x, key):
            return x @ weights[key + ".weight"].T + weights[key + ".bias"]

        hidden = norm(weights["embeddings.word_embeddings.weight"][ids]
                      + weights["embeddings.position_embeddings.weight"][:size]
                      + weights["embeddings.token_type_embeddings.weight"][0], "embeddings.LayerNorm")
        for layer in range(6):
            base = f"encoder.layer.{layer}."
            attention = base + "attention."
            q, k, v = (linear(hidden, attention + "self." + name).reshape(size, 12, 32).transpose(1, 0, 2)
                       for name in ("query", "key", "value"))
            scores = (q @ k.transpose(0, 2, 1)) / (32 ** 0.5)
            probs = np.exp(scores - scores.max(-1, keepdims=True))
            probs /= probs.sum(-1, keepdims=True)
            context = (probs @ v).transpose(1, 0, 2).reshape(size, 384)
            hidden = norm(hidden + linear(context, attention + "output.dense"), attention + "output.LayerNorm")
            x = linear(hidden, base + "intermediate.dense")
            # Standard tanh approximation to GELU.
            x = 0.5*x*(1 + np.tanh(0.79788456*(x + 0.044715*x*x*x)))
            hidden = norm(hidden + linear(x, base + "output.dense"), base + "output.LayerNorm")
        vector = hidden.mean(0)
        return vector / np.linalg.norm(vector)

    def scores(self, text):
        vector = self.encode(text)
        return {topic: max(float(v @ vector) for key, v in self.index if key == topic)
                for topic in EXAMPLES}


@lru_cache(maxsize=1)
def encoder():
    root = Path(os.getenv("HF_HOME", Path.home() / ".cache/huggingface"))
    repo = root / "hub/models--sentence-transformers--all-MiniLM-L6-v2"
    try:
        folder = (Path(os.environ["SHRAMII_MINILM_DIR"]) if os.getenv("SHRAMII_MINILM_DIR")
                  else repo / "snapshots" / (repo / "refs/main").read_text().strip())
        return MiniLM(folder)
    except Exception as exc:
        logger.info("Local MiniLM unavailable (%s), using domain vectors.", type(exc).__name__)
        return None


# Portable bilingual concept vectors for Devanagari and installations without weights.
CONCEPTS = {
    "price": r"\b(?:pay|owe|fee|cost|extra|surcharge|penalty|charged|charge|kitna|paise)\b|पैसे|शुल्क|खर्च|कीमत",
    "diagnosis": r"\b(?:look(?:ing)?|diagnos\w*|check\w*|examine|inspect\w*)\b|जाँच|जांच|देखने",
    "move": r"\b(?:postpon\w*|shift|move|moving|change|changing|reschedul\w*|badal\w*)\b|बदल|टाल",
    "visit": r"\b(?:appointment|booking|visit|time|slot|date)\b|समय|बुकिंग|तारीख|विज़िट",
    "money": r"\b(?:cash|upi|money|bill|payment|paisa|paise)\b|पैसे|भुगतान|नकद|बिल",
    "method": r"\b(?:settle|how|methods?|ways?|transfer|accept|kaise)\b|कैसे|तरीक",
    "open": r"\b(?:available|availability|openings?|vacant|options?|khali)\b|खाली|उपलब्ध",
}
PROTOTYPES = {"inspection": {"price", "diagnosis"}, "rescheduling": {"price", "move", "visit"},
              "payment": {"money", "method"}, "slots": {"open", "visit"}}


def semantic_scores(text: str) -> dict[str, float]:
    concepts = {k for k, pattern in CONCEPTS.items() if re.search(pattern, text, re.I)}
    scores = {topic: len(concepts & target) / sqrt(max(1, len(concepts)) * len(target))
              for topic, target in PROTOTYPES.items()}
    if re.search(r"[\u0900-\u097f]", text):
        return scores
    model = encoder()
    if model is not None:
        try:
            dense = model.scores(text)
            return {k: max(dense[k], scores[k] * 0.9) for k in scores}
        except Exception as exc:
            logger.warning("FAQ embedding failed (%s). Using domain vectors.", type(exc).__name__)
    return scores

import logging
import os

# Silence ChromaDB's anonymous telemetry (and its noisy posthog errors).
os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")
logging.getLogger("chromadb.telemetry.product.posthog").setLevel(logging.CRITICAL)
# "Add of existing embedding ID" / "Number of requested results" are harmless
# messages from ChromaDB replaying its write-ahead log and small indexes.
logging.getLogger("chromadb").setLevel(logging.ERROR)

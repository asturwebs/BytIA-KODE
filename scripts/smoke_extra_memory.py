"""Smoke del extra ``[memory]``: se instala desde ``uv.lock`` y funciona, sin red.

KODE aún no importa sentence-transformers ni faiss (la memoria vectorial sigue
en el ROADMAP), así que la suite no los ejercita y un salto de versión mayor
pasaría la CI sin que nada los cargara. AST-37 (2026-10-06) puso esta
condición antes de subir sentence-transformers a 6: instalar el extra y hacer
una búsqueda semántica mínima. Este script es esa condición.

Qué comprueba, de punta a punta: torch + transformers + sentence-transformers
codifican frases con un modelo diminuto generado al vuelo (pesos aleatorios
con semilla fija, sin descargas de Hugging Face), y faiss indexa y busca esos
vectores. Con vectores normalizados, la consulta por una frase del índice
devuelve esa misma frase con similitud ~1: el resultado no depende de los
pesos, solo de que la cadena funcione.

Uso (lo ejecuta .github/workflows/extras-smoke.yml):
    uv sync --locked --extra memory --no-dev
    uv run --no-sync python scripts/smoke_extra_memory.py

Sale con rc=0 si todo cuadra; cualquier fallo (import, codificación,
búsqueda) termina con excepción y rc distinto de 0.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

# Antes de importar nada de Hugging Face: cualquier intento de red falla en
# vez de colgarse o de descargar un modelo que el smoke no necesita.
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"

FRASES = [
    "el gato duerme en el sofá",
    "la memoria del agente guarda decisiones",
    "compilar llama.cpp lleva varios minutos",
]
DIM = 32


def _modelo_diminuto(carpeta: Path) -> None:
    """Guarda en ``carpeta`` un BERT de 2 capas y su tokenizador."""
    import torch
    from transformers import BertConfig, BertModel, BertTokenizer

    palabras = sorted({p for f in FRASES for p in f.split()})
    vocab = ["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]", *palabras]
    (carpeta / "vocab.txt").write_text("\n".join(vocab) + "\n", encoding="utf-8")
    BertTokenizer(str(carpeta / "vocab.txt")).save_pretrained(carpeta)

    torch.manual_seed(0)
    config = BertConfig(
        vocab_size=len(vocab),
        hidden_size=DIM,
        num_hidden_layers=2,
        num_attention_heads=2,
        intermediate_size=64,
        max_position_embeddings=64,
    )
    BertModel(config).save_pretrained(carpeta)


def main() -> int:
    import faiss
    import numpy as np
    import sentence_transformers
    import torch
    import transformers
    from sentence_transformers import SentenceTransformer

    # Ruta vigente de los módulos: `sentence_transformers.models` está en
    # desuso (aviso en 5.6 y 6.x) y desaparecerá.
    from sentence_transformers.sentence_transformer.modules import (
        Pooling,
        Transformer,
    )

    print(
        "versiones:",
        f"sentence-transformers {sentence_transformers.__version__},",
        f"transformers {transformers.__version__},",
        f"torch {torch.__version__},",
        f"faiss {faiss.__version__},",
        f"numpy {np.__version__}",
    )

    with tempfile.TemporaryDirectory() as tmp:
        carpeta = Path(tmp)
        _modelo_diminuto(carpeta)
        modelo = SentenceTransformer(
            modules=[
                Transformer(str(carpeta)),
                Pooling(DIM, pooling_mode="mean"),
            ],
            device="cpu",
        )
        vectores = modelo.encode(
            FRASES, convert_to_numpy=True, normalize_embeddings=True
        ).astype("float32")

    if vectores.shape != (len(FRASES), DIM):
        raise AssertionError(f"forma inesperada de los vectores: {vectores.shape}")

    indice = faiss.IndexFlatIP(DIM)
    indice.add(vectores)
    similitud, ids = indice.search(vectores[1:2], k=len(FRASES))
    if int(ids[0][0]) != 1 or not np.isclose(similitud[0][0], 1.0, atol=1e-4):
        raise AssertionError(
            f"búsqueda incoherente: ids={ids[0].tolist()} "
            f"similitud={similitud[0].tolist()}"
        )

    print(f"OK: {len(FRASES)} frases codificadas (dim {DIM}) e indexadas en faiss")
    return 0


if __name__ == "__main__":
    sys.exit(main())

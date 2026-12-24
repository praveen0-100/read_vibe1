`vectors.npy` + `tokenizer.json`: the static embedding model behind library search.

Source: https://huggingface.co/minishlab/potion-base-8M (MIT licence, a Model2Vec distillation of BAAI/bge-base-en-v1.5).
The 29,528 x 256 matrix is stored as int8 (7.5 MB instead of 30 MB); sentence vectors keep a cosine of > 0.999 with the original.
It is shipped with the code so search needs no key, no download and no GPU. English only: see `services/library_search.py` for other languages.

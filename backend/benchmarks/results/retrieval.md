# Library search: measured results

Produced by `python -m benchmarks.retrieval` with model `potion-base-8M-int8` and meaning weight 0.3. The weight was chosen on separate development questions; see the script for how the two are kept apart.

### SQuAD 2.0, 100-question sample (100 questions)

| Method | Right passage first | In the top 5 | MRR@10 (95 % interval) | Time per question |
| --- | --- | --- | --- | --- |
| BM25 (words) | 78.0% | 91.0% | 0.837 (0.769 to 0.897) | 93 ms |
| Embeddings (meaning) | 42.0% | 69.0% | 0.536 (0.451 to 0.618) | 41 ms |
| Combined (used by the app) | 77.0% | 93.0% | 0.835 (0.768 to 0.896) | 152 ms |

- Combined minus BM25 (words): -0.002 MRR (95 % interval -0.041 to +0.037), within chance.
- Combined minus Embeddings (meaning): +0.299 MRR (95 % interval +0.228 to +0.377), a clear gain.

### SQuAD 2.0, all held-out questions (2179 questions)

| Method | Right passage first | In the top 5 | MRR@10 (95 % interval) | Time per question |
| --- | --- | --- | --- | --- |
| BM25 (words) | 78.6% | 93.3% | 0.848 (0.836 to 0.860) | 119 ms |
| Embeddings (meaning) | 55.0% | 77.1% | 0.643 (0.626 to 0.660) | 71 ms |
| Combined (used by the app) | 79.7% | 94.8% | 0.861 (0.849 to 0.873) | 160 ms |

- Combined minus BM25 (words): +0.013 MRR (95 % interval +0.007 to +0.020), a clear gain.
- Combined minus Embeddings (meaning): +0.218 MRR (95 % interval +0.204 to +0.235), a clear gain.

### NFCorpus test split (everyday questions, medical texts) (323 questions)

| Method | Right passage first | In the top 5 | MRR@10 (95 % interval) | Time per question |
| --- | --- | --- | --- | --- |
| BM25 (words) | 41.8% | 62.5% | 0.506 (0.459 to 0.554) | 426 ms |
| Embeddings (meaning) | 35.0% | 54.5% | 0.438 (0.391 to 0.484) | 244 ms |
| Combined (used by the app) | 43.3% | 64.4% | 0.520 (0.472 to 0.566) | 577 ms |

- Combined minus BM25 (words): +0.014 MRR (95 % interval -0.010 to +0.037), within chance.
- Combined minus Embeddings (meaning): +0.082 MRR (95 % interval +0.048 to +0.117), a clear gain.

### Answers and citations (SQuAD 2.0, held-out questions)

| Answer written by | Questions | Right passage retrieved | Answer contains the expected text | Cites the right passage | Citation precision |
| --- | --- | --- | --- | --- | --- |
| AI model | 100 | 95.0% | 69.0% | 79.0% | 92.3% |

Written by Groq · openai/gpt-oss-120b (78), Free AI (22). The app moves to the next model when one reaches its request limit, so this is a mix.

Citation precision is the share of cited passages that contain the expected answer text. An answer in other words counts as wrong in the fourth column, so that column is a lower bound.

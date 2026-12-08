# Learning Roadmap

Learn each topic just before the phase that uses it. Aim to explain the code, not memorise it.

| When | Topic | Learn | Prove it |
|---|---|---|---|
| Before Day 1 | [FastAPI](https://fastapi.tiangolo.com/tutorial/) and REST | Methods, status codes, path and query parameters, Pydantic models, dependencies | Trace one request from router to database |
| Day 1 | [PostgreSQL](https://www.postgresql.org/docs/current/tutorial.html) | Keys, constraints, joins, `GROUP BY`, indexes, migrations | Write the outstanding-per-customer query yourself |
| Day 1 | [Pandas](https://pandas.pydata.org/docs/user_guide/10min.html) | Reading files, types, missing values, `groupby`, rolling windows | Say why a given row was rejected |
| Day 1–2 | [Vue 3](https://vuejs.org/guide/introduction.html) | Composition API, `ref`, `computed`, props and events, Router, Pinia, typed API calls | Add one column to a table unaided |
| Day 2 | [Isolation Forest](https://scikit-learn.org/stable/modules/outlier_detection.html) | Isolation by random splits, contamination, features, median and MAD, false positives | Explain why one record scored high, and why the score is not a probability |
| Day 3 | LLM tool calling | Tool definitions, grounding, citations, prompt injection | Explain why there is no text-to-SQL |
| Day 3 | Deployment | Environment variables, CORS, TLS, logs, cold starts | Fix a CORS error and read a deploy log |

## Habits while building with Claude Code

- Ask for a plan before each phase and read the diff after it.
- For each module, ask: what goes in, what comes out, what can fail?
- Change one rule threshold yourself and observe the effect.
- Keep a short notes file of things you could not explain, and revisit them.

## Questions to be ready for

1. Why combine rules with a model?
2. How do you know the model works? (On synthetic data only.)
3. What stops the assistant inventing a transaction?
4. What changes if there are a million records?

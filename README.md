# NDR Voice AI

Self-hostable Indian-language (Hindi · Gujarati · English · code-switched) voice AI for e-commerce
Non-Delivery Report (NDR) follow-up calls, as a multi-brand SaaS platform.

**Status:** Phase 0 — plan & specification. No paid resources, no real calls, mock integrations only.

| Doc | What it covers |
|---|---|
| [CLAUDE.md](CLAUDE.md) | Standing rules for AI-assisted development (approvals, mocks, isolation) |
| [docs/PROJECT_PLAN.md](docs/PROJECT_PLAN.md) | Phases, tasks, done/pending/blocked |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | System design |
| [docs/AI_MODEL_EVALUATION.md](docs/AI_MODEL_EVALUATION.md) | Model candidates, licences, benchmark results |
| [docs/CLOUD_COST_ESTIMATE.md](docs/CLOUD_COST_ESTIMATE.md) | Cost by profile (free / pilot / production) |
| [docs/APPROVAL_REQUIRED.md](docs/APPROVAL_REQUIRED.md) | Every paid/irreversible action and its decision |
| [docs/COMPLIANCE_CHECKLIST.md](docs/COMPLIANCE_CHECKLIST.md) | TRAI + DPDP checklist before live calls |
| [docs/SECURITY.md](docs/SECURITY.md) · [docs/DATABASE_SCHEMA.md](docs/DATABASE_SCHEMA.md) · [docs/API_DOCUMENTATION.md](docs/API_DOCUMENTATION.md) · [docs/TRAINING_GUIDE.md](docs/TRAINING_GUIDE.md) · [docs/DEPLOYMENT_GUIDE.md](docs/DEPLOYMENT_GUIDE.md) · [CHANGELOG.md](CHANGELOG.md) | |

## Layout
```
backend/        FastAPI control plane (auth, brands, orders, NDR queue, integrations, telephony adapters)
voice_engine/   Real-time call pipeline: audio, VAD, ASR, NLU/dialog, TTS
ai_lab/         Datasets, ASR/TTS/conversation training & benchmarks, model registry, Colab/Kaggle notebooks
frontend/       Next.js + TypeScript + Tailwind dashboard
infra/          Docker Compose, deployment profiles
datasets/       Synthetic test data only (never real customer data)
docs/           Project documentation
```

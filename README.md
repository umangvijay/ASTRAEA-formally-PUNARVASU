# ASTRAEA

ASTRAEA is a control plane for autonomous agents. Inspect a live run, review a pending action and resume work from recorded events.

[Start the application](#quickstart) · [Runs API](#follow-a-run) · [Architecture](docs/ARCHITECTURE.md) · [Operations](docs/RUNBOOK.md)

## Choose what to explore

| Experience | What you’ll see |
| --- | --- |
| **[Full application](#quickstart)** | The project’s [frontend](frontend/) and FastAPI backend. Start them locally to explore the console, run history and approval workflow. |
| **[SQL reward calculator on GitHub Pages](https://umangvijay.github.io/ml-Projects/showcase/astraea/)** | A standalone teaching example for Model Forge. It runs in the browser, without the application’s 3D interface, backend, SQL engine or model. |

In the calculator, compare the three default attempts. Rewards of 1.0, 0.2 and 0.0 give a mean of 0.4. Change one outcome and watch how the relative advantage changes for **all three** attempts.

## Follow a run

The [FastAPI runs router](backend/app/api/runs.py) exposes the following authenticated operations. Start in the console, create an account and open Runs to inspect a workflow.

| Action | Endpoint | Purpose |
| --- | --- | --- |
| Create | `POST /api/runs` | Submit a goal of 3–2,000 characters. |
| Inspect | `GET /api/runs/{run_id}?since=0` | Read run state and events after the cursor. |
| Watch | `GET /api/runs/{run_id}/stream` | Subscribe to server-sent events. |
| Review | `POST /api/runs/{run_id}/approve` | Respond to a pending approval. |
| Continue | `POST /api/runs/{run_id}/resume` | Request resumption of a run. |

```mermaid
flowchart TD
    A[Console] --> B[Runs API]
    B --> C[Workflow engine]
    C --> D[Run state and events]
    D --> E[Event stream]
    E --> A
```

## Platform modules

```
ASTRAEA ─┬─ CORE SERVICES ── SENTINEL (LLM firewall) · LOOM (shared context fabric) · PULSE (telemetry bus)
          ├─ PRODUCTS ─────── MEDIC (AI SRE) · OPERATOR (computer-use) · SHIELD (AI SOC)
          │                   VAANI (voice AI employee) · FORGE (self-evolving) · MODEL-FORGE (our model)
          └─ WORKSPACES ───── SOLO (one module, only it runs) · FUSION (all modules, combined)
```

Full build spec: **[docs/MASTER_SPEC.md](docs/MASTER_SPEC.md)** · Operations: **[docs/RUNBOOK.md](docs/RUNBOOK.md)** ·
Architecture: **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** · Security: **[docs/SECURITY.md](docs/SECURITY.md)** ·
Deploy: **[docs/DEPLOY.md](docs/DEPLOY.md)**

```mermaid
flowchart TB
  ASTRAEA[ASTRAEA] --> CORE[SENTINEL · LOOM · PULSE]
  ASTRAEA --> PROD[MEDIC · OPERATOR · SHIELD · VAANI · FORGE · MODEL-FORGE]
  ASTRAEA --> WS[SOLO · FUSION]
```

## Quickstart

From the project root, check the environment first. Resolve any missing prerequisites before starting the lightweight profile.

```bash
python3 main.py --check
python3 main.py --profile lite
```

The first launch creates a Python environment and installs frontend dependencies. Once the servers are ready, open [localhost:3000](http://localhost:3000), create a local account and open **Runs** in the console. See the [feature guides](frontend/app/docs) for the other modules.

To start the full platform instead, stop the lightweight process and run `python3 main.py`. The `--profile sre` option also starts demo services and a detector heartbeat. You can start without provider keys. Leave paid integrations unconfigured.

## Status

| Phase | Deliverable | Gate | Status |
|---|---|---|---|
| 0 | Skeleton: launcher, auth+tenancy, module registry, Blueprint console | clean clone → `python3 main.py` → login | lab shipped |
| 1 | Core runtime + SENTINEL + LOOM | event-sourced runs; JWT; vault | lab shipped |
| 2 | PULSE + MEDIC | Isolation Forest on demo services (`--profile sre`); ClickHouse optional | lab — not customer OTel |
| 3 | OPERATOR | Playwright + DOM + live `web.research`; OmniParser / OSWorld not default | lab shipped |
| 4 | SHIELD | Synthetic lab playbooks + MITRE map; not Wazuh/Suricata | lab shipped |
| 5 | VAANI | Browser WebSocket; Exotel only if env set | lab shipped |
| 6 | FORGE + MODEL-FORGE | SQL eval loop; not a 50-task public chart | lab shipped |
| 7 | Hardening | Alembic survives reboot; Vertex ADC; honest degrade | in progress |

### Production hardening (Milestones 1-6)

| Area | What shipped |
|---|---|
| Reliability | Durable **run queue + leased workers** — a run survives a worker crash and another worker resumes it from the last event (no rework). |
| Isolation | **Sandboxed tools** — shell/code run in a no-network, read-only, resource-capped Docker/gVisor container; loud host-rlimit fallback. |
| Telemetry | **OTLP/HTTP receiver** (`/api/pulse/v1/{logs,metrics,traces}`) → ClickHouse (sre profile); MEDIC `medic.telemetry` query tool. |
| Security graph | SHIELD attack graph in **Neo4j** (soc profile) + `shield.blast_radius` (Cypher, Postgres-BFS fallback). |
| Voice | VAANI **Exotel AgentStream** leg + optional **Sarvam** Indic STT/TTS; **DPDP** consent at t0 + PII masking before persistence. |
| Post-training | **GRPO** recipe (`notebooks/model_forge_grpo.md`) with an executable-SQL reward; champion registered behind SENTINEL as `pvu-sql`. |

See `docs/RUNBOOK.md` → *Production hardening* for operational detail and all 13 audited-bug fixes.

## The rules (enforced, not aspirational)

1. **Nothing hardcoded** — every threshold, prompt, rule and reference lives in the DB, editable in the console.
2. **Real-time everywhere** — streaming in, streaming out, live latency on every surface.
3. **Durable** — agent runs survive crashes, pause for approval across days, replay from any point.
4. **Provenance** — every learned artifact is stamped where it came from and where it was used.
5. **Benchmarked** — no module is done without its scoreboard.

## Security & memory architecture (v0.3)

- **Passwords**: Argon2id (64MB, time_cost=3), transparent upgrade from scrypt on login,
  escalating lockout (5 fails → 15 min) — every event audited. See [docs/SECURITY.md](docs/SECURITY.md).
- **Secrets vault**: AES-256-GCM at rest (`ASTRAEA_VAULT_KEY` or scrypt-from-JWT;
  do not change the KDF). Reveal is an explicit audited action. See Settings → Vault.
- **Audit trail**: logins, vault access, approvals — Settings → Security.
- **CSP + security headers** on every response; production boot fails fast without
  real secrets.
- **Vector memory (LOOM)**: ChromaDB + MiniLM embeddings — semantic search over
  everything your agents learned (`/api/loom/search`), RAG for MEDIC + VAANI.
- **SOLO/FUSION**: run one module or all — memory is always shared, so switching
  never loses context (Settings → Workspace).

## Evaluation goal and proposed improvements

Compare each optional backend on the same task set. Record the model, configuration and failure cases before drawing conclusions about accuracy.

1. **Vertex on GCloud** (`ASTRAEA_VERTEX_PROJECT`) or a **Gemini Studio key** → VLM + chat
2. **Optional Claude** (`ASTRAEA_ANTHROPIC_API_KEY`) or **Groq** → extra cloud brains
3. **Run Ollama locally** (`ollama pull llama3.2`) → local fallback when the model is available
4. **Train on Colab** → [training script](backend/app/model_forge/train.py) for SFT+GRPO on a T4

## Verify SQL scoring

From the repository root, run the same isolated checks as [GitHub Actions](https://github.com/umangvijay/ASTRAEA-formally-PUNARVASU/actions/workflows/unit-tests.yml).

```bash
PYTHONPATH=backend python3 -m unittest discover -s backend/tests -p 'test_reward_contract.py' -v
```

The [tests](backend/tests/test_reward_contract.py) compare correct, incorrect and invalid SQL against an in-memory SQLite database and check reward normalization. They require no model download.

## Candidate models on Hugging Face

| Purpose | Model | Why |
|---|---|---|
| Vision (OPERATOR) | `Qwen/Qwen2.5-VL-7B-Instruct` | Screen understanding |
| General chat | `Qwen/Qwen2.5-7B-Instruct` | Strong reasoning, tool calling |
| SQL specialist | `defog/sqlcoder-7b-2` | Purpose-built for text-to-SQL |
| STT | `Systran/faster-whisper-base` | Fast, accurate, CPU-friendly |
| TTS | `rhasspy/piper-voices` | Lightweight, streaming, many languages |
| Prompt-injection classifier | `ProtectAI/deberta-v3-prompt-injection` | Detects injections in ms on CPU |
| Embeddings | `sentence-transformers/all-MiniLM-L6-v2` | Fast, good quality, CPU |

## License

The [MIT License](LICENSE) covers Umang Vijay’s original code and accompanying documentation. Third-party code, models, datasets, trademarks and other assets retain their respective terms.

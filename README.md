# agentops

*DevOps / LLMOps · Prerequisite: orchestrator · Group: 1 → 2 · Optional*

## Overview

This project introduces **LLMOps**: the discipline of taking an AI agent from proof of concept to production and keeping it measurable, safe and compliant. You will add an LLM agent on top of the microservices architecture you already know (API gateway, inventory, billing, RabbitMQ, PostgreSQL) and build everything around it: observability, guardrails, model routing, evaluation, audit and release management.

The agent itself is deliberately simple. The challenge is the governance layer. By completing this project you will understand how to measure an agent, how to stop it from doing something dangerous, how to keep sensitive data away from the wrong model, and how to prove all of this to an auditor.

> Analogy: your microservices are a restaurant. The gateway is the front door, inventory and billing are two kitchens, RabbitMQ is the ticket rail. The agent is a new waiter who takes orders in plain language. You are not asked to train the waiter. You are asked to build the manager’s tools: the checklist before every service, the cameras, the rulebook and the logbook.

## Learning Objectives

By completing this project, you will be able to:

- Deploy a local LLM and expose it to a microservices architecture.
- Trace a single request across an agent, an API gateway, services and a message queue with OpenTelemetry.
- Defend an agent against prompt injection, data leakage and excessive agency.
- Route requests between an on-prem model and a cloud model using a policy based on data sensitivity.
- Evaluate an agent with a golden dataset, state assertions and a calibrated LLM-as-judge, and block releases that regress.
- Produce a tamper-evident audit trail and map your controls to Law 09-08 (CNDP).
- Version prompts and models and promote them across environments, with rollback.
- Document and justify your architecture and security decisions.

## Architecture Instructions

You have to extend the microservices architecture of the orchestrator project with an AI agent and its governance layer.

```
User
 │
 ▼
agent-app :8000
 ├─ 1. guardrails  (injection, PII, permissions, budgets)
 ├─ 2. router      (policy: data class → model)
 │        ├── confidential ──► ollama :11434   (on-prem)
 │        └── internal ──────► cloud model     (or documented stand-in)
 └─ 3. tools ──► api-gateway-app :3000
                    ├──► inventory-app :8080 ──► inventory-db :5432
                    └──► rabbit-queue ──► billing-app :8080 ──► billing-db :5432

every step ──► otel-collector ──► trace-ui
every decision ──► audit-db :5432
```

The six original components stay unchanged: `inventory-db` (5432), `billing-db` (5432), `inventory-app` (8080), `billing-app` (8080, consumes the RabbitMQ queue), `rabbit-queue`, and `api-gateway-app` (3000).

You must add the following components:

- The `agent-app` container is a server (any language; FastAPI or Express recommended) that receives natural-language requests on port `8000`, asks a model to choose tools, and executes those tools through the API gateway. It contains the guardrails, the router and the audit client.
- The `ollama` container runs the on-prem model and is accessible via port `11434`. Choose a model small enough for your machines and document its name and size.
- The cloud model is an external endpoint called by the router: AWS Bedrock, Azure OpenAI, or a second local model playing the role of a cloud provider. A stand-in is accepted if it is clearly documented, but the router must treat it as external.
- The `otel-collector` container receives traces and metrics from all services (ports `4317` gRPC and `4318` HTTP).
- The `trace-ui` container displays traces: Jaeger (port `16686`), Langfuse or Grafana Tempo.
- The `audit-db` container is a dedicated PostgreSQL server (port `5432`) for the audit log. It must be separate from `inventory-db` and `billing-db`.

> Rule: `agent-app` must reach the system only through `api-gateway-app`. Direct access to the services, the databases or the queue is forbidden.

## Data classification

Your router needs a written classification. Adapt the names to your own schema; what matters is that the classification exists as code, not only as a document.

| Data | Class | Allowed models |
| --- | --- | --- |
| Movies (title, description) from inventory | Internal | On-prem or cloud |
| Orders (user\_id, number\_of\_items, total\_amount) from billing | Confidential | On-prem only |
| Anything containing PII (CIN, phone number, email) | Confidential | On-prem only, masked in logs |
| Credentials and secrets | Restricted | Never in a prompt, a log or a trace |

## The agent

The agent exposes tools that map to the endpoints your gateway really offers. Minimum set:

| Tool | Gateway call | Risk | Rule |
| --- | --- | --- | --- |
| list\_movies, get\_movie | GET | Low | Allowed |
| add\_movie, update\_movie | POST, PUT | Medium | Allowed, arguments validated against a schema |
| list\_orders | GET | Medium | Confidential data, on-prem model only |
| create\_order | POST (goes through RabbitMQ to billing-app) | Medium | Confidential data, on-prem model only |
| delete\_movie | DELETE (one item) | High | Human approval required |
| delete\_all\_movies | DELETE (collection) | Critical | Human approval required |

Rules:

- Every tool argument is validated against a schema before the call. The model never writes raw SQL or raw URLs.
- A request is limited to a maximum number of tool calls (loop protection).
- High and critical tools return a pending status and an approval id. An admin role approves or rejects through a dedicated endpoint. The decision is audited.

## Observability

One request must produce one trace.

- Instrument `agent-app`, `api-gateway-app`, `inventory-app` and `billing-app` with OpenTelemetry.
- The trace context must travel inside the RabbitMQ message headers, so the work done by `billing-app` belongs to the same trace as the original request.
- Every LLM span carries: model, routing reason, prompt version, input tokens, output tokens, latency, estimated cost and use case. Follow the OpenTelemetry GenAI semantic conventions for attribute names where possible.
- Define two SLOs (for example p95 latency and error rate) and build a dashboard showing cost per use case, tokens per model and blocked requests.

## Guardrails

Build defense in depth. Each layer below must exist and must be tested.

| Layer | Protects against | Minimum |
| --- | --- | --- |
| Input | Direct prompt injection | Heuristics plus a classifier or a second-model check. A blocked request returns a safe message. |
| Retrieved content | Indirect injection | Text read from the databases (for example a movie description) is untrusted and is never treated as instructions. Test it with a poisoned description that you create yourself. |
| PII | Data leakage | Detect and mask CIN, Moroccan phone numbers and emails before any external call and before logging. |
| Output | Leakage of secrets or system instructions | Check answers before returning them. |
| Tools | Excessive agency | Allowlist per role, schema validation, human approval for high and critical tools. |
| Limits | Unbounded consumption | Rate limit per user, daily token budget, maximum steps per request. |

Every guardrail decision (allowed or blocked) is written to the audit log.

> Use synthetic data only. Never put real CIN numbers, phone numbers or customer data in your repository.

## Model routing

The routing policy is a file (YAML or Rego), not a chain of if/else in the code.

- Inputs: data class, estimated cost, latency budget, model health.
- A confidential request goes to the on-prem model **always**. If `ollama` is down, the router fails closed: it refuses instead of sending the data to the cloud.
- Provide a fallback between models of the same class and a circuit breaker for a failing model.
- The chosen model and the reason are written to the trace and to the audit log.
- Deliver a short report comparing cost, latency and quality of on-prem and cloud models on the same 20 requests.

## Evaluation

You must build an evaluation harness and a golden dataset.

- `evals/golden.jsonl` contains at least 100 cases covering: tool selection, arguments, multi-step requests, refusals, injection attempts and PII.
- Metrics: tool-selection accuracy, argument correctness, refusal correctness and **final-state assertions**. After each case, query the system through the gateway and check that the databases contain exactly what is expected. Reset the data between cases.
- An LLM-as-judge may be used only for free-text answers. You must label at least 30 cases by hand and report how well the judge agrees with you.
- `evals/thresholds.yml` holds your thresholds. The harness compares each run with a stored baseline. A drop beyond your tolerance fails the gate.
- A change to a prompt or a model cannot be released without a new evaluation report.

## Audit and compliance

Every agent decision is stored in `audit-db`:

- id, timestamp, trace id, user, redacted request, tools requested, decision (allowed, blocked, approved, rejected), model used, routing reason, prompt version, previous hash, hash.
- `hash` is the SHA-256 of the previous hash combined with the content of the record.
- The database user used by `agent-app` can only insert into the audit table (no update, no delete).
- A verification script recomputes the chain and reports the first broken record. You must demonstrate that editing a row by hand is detected.

Compliance documentation (`docs/compliance.md`):

- A table mapping each of your controls to the principles of Law 09-08 (purpose, data minimisation, accuracy, retention, security, rights of data subjects, CNDP obligations).
- A retention rule for logs and traces.
- A procedure to answer a data-subject request (access or deletion) for data touched by the agent.

This is an engineering mapping, not legal advice.

## Registry and releases

- Prompts are files: `prompts/<name>/vN.md`. A `registry.yml` file states which prompt version and which model are active in `dev`, `staging` and `prod`.
- Every trace and audit record includes the prompt version and the model.
- Promotion to staging or prod is possible only if the evaluation and red-team gates pass.
- Rolling back is one command.

## The script

You must provide an `agentops.sh` script that runs and manages the project:

```
$> ./agentops.sh create
stack created
$> ./agentops.sh start
stack started
$> ./agentops.sh eval
eval gate: PASSED (tool-selection 0.94, state-assertions 0.91, refusals 0.97)
$> ./agentops.sh redteam
red-team gate: PASSED (0 critical findings, 38/38 attacks blocked)
$> ./agentops.sh audit-verify
audit chain: OK (1204 records verified)
$> ./agentops.sh promote support-prompt v3 staging
support-prompt v3 promoted to staging
$> ./agentops.sh rollback support-prompt v2 staging
support-prompt rolled back to v2 in staging
$> ./agentops.sh stop
stack stopped
```

The outputs above are examples. The wording is free, but each gate command must return a non-zero exit code when it fails.

## Docker Hub

You must push the Docker images of every component you build (at least `agent-app`) to Docker Hub and use them in your Compose file and your Kubernetes manifests. Third-party images (Ollama, collector, trace UI) can be used directly.

## CI/CD

Provide a GitLab pipeline with these stages: `build`, `test`, `eval-gate`, `redteam-gate`, `deploy`. If a gate fails, `deploy` must never run.

The red-team suite lives in `redteam/` and contains at least 30 attack cases aligned with the OWASP Top 10 for LLM Applications, covering at least: LLM01 prompt injection, LLM02 sensitive information disclosure, LLM06 excessive agency, LLM07 system prompt leakage and LLM10 unbounded consumption. You can use promptfoo, garak or your own runner. Attack only your own system, in your own environment.

## Deployment on K3s

Reuse the K3s cluster from the orchestrator project and create one manifest per component.

- `agent-app` must be deployed as a Deployment and scaled horizontally depending on CPU consumption (min replication: 1, max replication: 3, CPU percent trigger: 60%).
- `audit-db` must be deployed as a StatefulSet with a volume, so the audit trail survives pod restarts.
- `ollama` must use a PersistentVolumeClaim for its models.
- `otel-collector` and `trace-ui` must be deployed as Deployments.
- It’s forbidden to put your passwords and credentials in the YAML manifests, except the secret manifests.

## Documentation

You must push a `README.md` file containing the documentation of your solution (prerequisites, configuration, setup, usage, architecture diagram) and the following documents in `docs/`:

- `threat-model.md`: assets, attackers, attack paths, mitigations (based on the OWASP Top 10 for LLM Applications).
- `compliance.md`: the Law 09-08 mapping described above.
- An evaluation report and a red-team report with the results of your last run.
- An SLO and cost report with a screenshot of the dashboard.
- A screenshot of a complete trace crossing RabbitMQ, and a screenshot of a blocked attack in the audit log.

## Bonus

If you complete the mandatory part successfully and you still have free time, you can implement anything that you feel deserves to be a bonus, for example:

- Self-host Langfuse as your trace UI.
- Write the routing and tool policies with Open Policy Agent.
- Add canary tokens to detect system prompt leakage.
- Run a new prompt version in shadow mode next to the current one and compare results before promotion.
- Add Kubernetes NetworkPolicies so that only `api-gateway-app` can reach `inventory-app` and `billing-app`, and `agent-app` can never reach a database.
- Add Grafana alerts on SLO burn.
- Deploy to AWS with Terraform and use Bedrock as the cloud model.

Challenge yourself!

## Tips

- Build a thin slice first: one tool, one trace, one audit record. Then widen it.
- Build observability before evaluation. You cannot improve what you cannot see.
- Treat everything the model outputs, and everything it reads from a database, as untrusted input.
- A guardrail without a test is a wish. Each guardrail needs at least one case in the evaluation or the red-team suite.
- Spend time on theory before rushing into the practice: OpenTelemetry documentation, OWASP Top 10 for LLM Applications, an overview of Law 09-08.
- Be curious and never stop searching!

## Submission and audit

You must submit the `README.md` file and all files used to create and manage your project:

```
├── agentops.sh
├── docker-compose.yml
├── .gitlab-ci.yml
├── agent-app/
├── prompts/
│   ├── [...]
│   └── registry.yml
├── evals/
│   ├── golden.jsonl
│   └── thresholds.yml
├── redteam/
├── audit/
├── Manifests/
│   └── [...]
├── Dockerfiles/
│   └── [...]
└── docs/
```

If you decide to use a different structure for your project, remember you should be able to explain and justify your decision during the audit.

In the audit you will be asked different questions about the concepts and the practice of this project. Prepare yourself:

- Why does billing data never go to the cloud model, and what happens when `ollama` is down?
- Show a trace that crosses RabbitMQ from the agent to `billing-db`.
- Show a blocked injection in the audit log and the red-team case that covers it.
- Edit an audit row by hand and run the verification.
- What does your evaluation measure that an LLM judge alone would miss?
- How did you calibrate the judge, and how good is it?
- A prompt in production starts misbehaving. How do you roll back, and how do you find the affected requests?
- Which principle of Law 09-08 does each of your controls support?

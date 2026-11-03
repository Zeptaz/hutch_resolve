# Deployment and operations

## Why Docker Compose (and not Kubernetes) for the pilot

| Option | Pros | Cons | When |
| --- | --- | --- | --- |
| **Docker Compose on VMs** (chosen) | One file, few concepts, easy for HUTCH ops to run and inspect; works offline from an image tarball | Manual multi-host orchestration; no automatic rescheduling | Pilot and small production |
| Kubernetes | Self-healing, rolling updates, autoscaling | Large operational surface; SIP/RTP UDP port ranges and host networking are awkward in K8s | If HUTCH already runs a cluster and wants it there |
| Bare VMs with systemd | No container runtime | Dependency drift, harder upgrades | Rarely better |

The same images work in all three. Moving to Kubernetes later means writing manifests, not changing code. Asterisk would usually stay on VMs, or on hostNetwork pods, because of RTP.

## The stack (`deploy/onprem/compose.yaml`)

| Service | Image | Notes |
| --- | --- | --- |
| postgres | `postgres:18-alpine` | Initialised by `database/` scripts (roles, schemas); volume `pgdata` |
| migrate | `hutch/resolve:pilot` | One-shot `alembic upgrade head`; Resolve waits for it to succeed |
| resolve | `hutch/resolve:pilot` | Non-root; healthcheck `/api/v1/healthz`; retail enabled |
| web | `hutch/web:pilot` | nginx serves the React app, proxies `/api`, blocks `/api/v1/metrics` |
| voice-telephony-1/-2 | `zeptaz/voice:pilot` | Non-root; AudioSocket :9092, control :8091 |
| asterisk | `zeptaz/asterisk:pilot` | Asterisk 20.15 (Alpine 3.23); SIP 5060/udp, RTP 10000–10099/udp |
| prometheus | `prom/prometheus` | Optional `observability` profile |

**Design points:**
- **Secrets fail fast.** Compose refuses to start if a required secret is missing (`${VAR:?}`). There are no insecure defaults.
- **Private subnet** (`HOTLINE_SUBNET`, default `10.250.17.0/24`). The PBX-only control API and the metrics endpoints only accept that range. We hit subnet clashes during testing, so it is configurable: pick an unused range in HUTCH's network.
- **Offline install:** `docker save` the images into a tarball with a checksum, then `docker load` on the air-gapped host.
- **Line endings:** `.gitattributes` forces LF for scripts and configs, so a Windows checkout can't break Linux containers.

Verified: built from scratch, every service came up healthy, migrations ran to head, and a test call from Asterisk was completed and stored.

## Monitoring

| Metric | Source | Alert when |
| --- | --- | --- |
| `telephony_active_calls` | Worker | Near the pilot cap |
| `telephony_calls_total{disposition}` | Worker | `fallback` rising |
| `telephony_reply_latency_seconds` | Worker | p95 > 3 s |
| `telephony_playout_underruns_total` | Worker | Rate rising (audio gaps) |
| `telephony_setup_failures_total{reason}` | Worker | Any `resolve_refused` |
| `hotline_calls_24h{disposition}` | Resolve (DB) | Transfer share > target |
| `hotline_identity_failures_24h{reason}` | Resolve | Spike (possible attack) |
| `hotline_cost_per_call_lkr_24h` | Resolve | Above budget |

Labels never contain IDs, numbers or digits, which keeps the label count bounded and keeps PII out of metrics.

## Logging

- Code logs masked values: `*******0039`, digit counts, never digits.
- **Redaction filter** in every service as a backstop. It masks any run of 9+ digits to the last 4, and removes values after `pin`, `otp`, `code` or `digits`.
- Correlate a call through `call_id` (worker), `phone_call_id` and `trace_id` (Resolve).

## Runbooks

| Situation | What happens automatically | What ops does |
| --- | --- | --- |
| Gemini outage | After 3 failed connects in 60 s, workers fail fast for 30 s; callers go to `retail_agents` | Check Google status; watch `fallback`; inform agents of higher load |
| Resolve down | Workers can't open sessions; dialplan queues callers to agents | `docker compose logs resolve`; check DB; restart |
| Database down | Resolve not ready; same as above | Restore from backup if corrupted |
| Worker crash | Its calls end; dialplan queues them; other workers continue | Container restarts (`restart: unless-stopped`) |
| SBC/trunk down | No calls arrive | HUTCH network team |
| Suspected attack (identity failures spike) | Lockouts per ID and per number | Review dashboard; block number at the SBC if needed |
| Wrong answer reported | — | Find the call on the dashboard (time, masked number), check the intent and action receipt, compare with the platform |

## Upgrades and rollback

1. Take a backup (`pg_dump -Fc`).
2. Load the new images.
3. `docker compose up -d`. `migrate` runs first; Resolve starts only after it.
4. Verify `/readyz` and a test call.
5. To roll back, use the previous image tags and restore the backup, because migrations are forward-only.

## Questions and model answers

### Can HUTCH's team operate this without us?
Yes. It is standard Docker Compose, with an install guide, health checks, metrics and runbooks. We'd support the pilot and hand over.

### How do we patch Asterisk?
Rebuild the PBX image on a newer Alpine package (or Asterisk 22 LTS for production) and redeploy the `asterisk` service. Calls in progress on that PBX drop, so do it in a quiet window or use the standby PBX.

### What about TLS inside the stack?
External traffic is TLS: Google, HUTCH APIs, and the dashboard via HUTCH's proxy. Internal traffic runs on an isolated Docker network, with HMAC-signed bodies between Voice and Resolve. For production we recommend mTLS between services, or running them on HUTCH's service mesh.

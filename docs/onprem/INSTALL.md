# Retail hotline pilot: on-premises installation

Everything runs in HUTCH's data centre except the speech model (Google Gemini Live, outbound HTTPS only).
One Docker host is enough for the pilot; the same images split across VMs for production.

## 1. What you need

| Item | Pilot (≤ 30 concurrent calls) | Notes |
| --- | --- | --- |
| VM | 8 vCPU, 16 GB RAM, 100 GB SSD, Ubuntu 24.04 LTS | Or split: see `docs/pilot` sizing |
| Software | Docker Engine 27+, Docker Compose v2 | No other runtime on the host |
| Time | NTP synchronised | Signed requests are rejected beyond ±60 s clock skew |
| SIP | One SIP trunk / SBC route delivering the hotline number | G.711 A-law, RFC 4733 DTMF |
| Outbound | `generativelanguage.googleapis.com:443` | The only internet access needed |

### Firewall

| Direction | Port | From / to | Purpose |
| --- | --- | --- | --- |
| In | 5060/udp | HUTCH SBC only | SIP signalling |
| In | 10000-10099/udp | HUTCH SBC only | RTP media (50 calls; widen with `rtp.conf`) |
| In | 8081/tcp | TLS reverse proxy only | Agent dashboard and API |
| Out | 443/tcp | Google Gemini API | Speech model |
| Out | retailer API, SMS gateway | HUTCH internal | When `RETAIL_PROVIDER=http` |

Postgres, Resolve, the telephony workers and Prometheus are reachable only on the private Docker network
(`HOTLINE_SUBNET`, default `10.250.17.0/24`; choose a range unused in your network).

## 2. Install

```bash
git clone <resolve repo> hutch_resolve && git clone <voice repo> hutch_zeptazvoice
cd hutch_resolve
cp deploy/onprem/.env.onprem.example deploy/onprem/.env    # fill every value (generation commands inside)
docker compose -f deploy/onprem/compose.yaml --env-file deploy/onprem/.env up -d --build
```

Without internet on the host, build images elsewhere and move them:

```bash
docker save hutch/resolve:pilot hutch/web:pilot zeptaz/voice:pilot zeptaz/asterisk:pilot postgres:18-alpine \
  | gzip > hotline-images.tar.gz
sha256sum hotline-images.tar.gz > hotline-images.sha256          # verify on arrival
gunzip -c hotline-images.tar.gz | docker load
```

## 3. Verify

```bash
docker compose -f deploy/onprem/compose.yaml ps            # postgres, resolve, asterisk healthy; migrate exited 0
curl -s http://127.0.0.1:8081/api/v1/readyz                 # {"status":"ready",...}
docker compose -f deploy/onprem/compose.yaml exec asterisk \
  asterisk -rx "channel originate Local/94785550104@test-dial extension 700156@test-caller"
```

The test call presents a synthetic retailer's number, types its ID and asks three questions. After about a
minute the agent dashboard (`/agent`, then **Phone calls**) shows it with the outcome "Completed by AI".
With `VOICE_LIVE_BACKEND=fake` no model is called and the cost shown is synthetic.

Verified on 2026-11-03 (Docker Desktop, fake model backend): all services healthy, migrations to head, the
test call verified the retailer by keypad, answered balance and transactions, ended with `hangup`, and its
events and cost were stored.

## 4. Operate

* **Logs:** `docker compose logs -f resolve voice-telephony-1 asterisk`. Logs are JSON or plain text with phone
  numbers masked to the last four digits; PINs, codes and typed digits are never logged.
* **Metrics:** `--profile observability` starts Prometheus on 127.0.0.1:9090 scraping Resolve
  (`hotline_*`) and the workers (`telephony_*`). Alert on `telephony_setup_failures_total`,
  `hotline_calls_24h{disposition="fallback"}` and `hotline_identity_failures_24h`.
* **Backup:** daily logical backup, kept 30 days, restore tested monthly:
  ```bash
  docker compose exec -T postgres pg_dump -U hutch_admin -Fc hutch_resolve > backup-$(date +%F).dump
  docker compose exec -T postgres pg_restore -U hutch_admin -d hutch_resolve_restore_test < backup-YYYY-MM-DD.dump
  ```
* **Upgrade:** pull the new tag, `docker compose up -d` (the `migrate` service runs Alembic first; Resolve
  starts only after it succeeds). Migrations are forward-only: take a backup before every upgrade, and roll
  back by restoring it with the previous image tags.
* **Scale:** add `voice-telephony-3` (copy of `-2`) and append it to `VOICE_WORKERS`; plan about 30 concurrent
  calls per worker core.
* **Model outage:** after three failed connections in 60 s the workers stop trying for 30 s and Asterisk sends
  callers straight to the `retail_agents` queue.

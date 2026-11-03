# Integration checklist for the engineering session

Bring this to the meeting with HUTCH engineering. Each item is a decision or a value we need before Phase 0 can finish.

## 1. Telephony (SBC / SIP trunk)

| Question | Why we need it | Answer |
| --- | --- | --- |
| Which SBC/PBX is in front of the hotline today (vendor, model)? | Interoperability settings | |
| How will the hotline number be routed to our Asterisk: SIP trunk by IP, or registration? | PJSIP endpoint and identify rules | |
| SBC IP address(es) and our Asterisk IP | Firewall and identify-by-IP | |
| Codecs offered (we expect G.711 A-law) | Transcoding and quality | |
| DTMF method (we need RFC 4733 telephone-event) | Keypad identity and confirmation | |
| RTP port range and NAT between SBC and our VM | Media path | |
| Is the caller number (ANI) delivered in full, international format, and can it be withheld? | Identity uses the registered number | |
| Where should transfers go: queue extension, SIP URI of the ACD, or SIP REFER? | Agent fallback | |
| Recording or announcement requirements for AI-handled calls | Compliance | |
| Expected calls per day, busiest hour, average call length | Sizing (Erlang) | |

## 2. Retailer platform

| Question | Answer |
| --- | --- |
| API style (REST/SOAP), base URL for test and production, authentication (token, mTLS, VPN) | |
| Look up a retailer by retailer ID; which fields (status, registered number, preferred language)? | |
| Wallet balance endpoint and "as of" time | |
| Transactions endpoint: fields, how many, how far back, masking of customer numbers | |
| PIN reset: who generates the PIN, does the platform send the SMS itself, is an idempotency key supported? | |
| Rate limits, timeouts, maintenance windows | |
| Test retailers we may use | |

## 3. SMS gateway (one-time codes)

| Question | Answer |
| --- | --- |
| Interface (HTTP API or SMPP), sender ID, test access | |
| Delivery receipts and expected delivery time | |
| Message templates in Sinhala/Tamil/English: who approves them? | |

## 4. Infrastructure

| Item | Answer |
| --- | --- |
| VM platform (VMware, Hyper-V, KVM, Kubernetes) and OS image | |
| VMs for the pilot (8 vCPU / 16 GB / 100 GB, or the three-VM option) | |
| Outbound HTTPS to `generativelanguage.googleapis.com` (proxy?) | |
| Internal DNS names, TLS certificates for the dashboard | |
| NTP source | |
| Monitoring platform (Prometheus, Zabbix, other) and log collection | |
| Backup target for PostgreSQL dumps | |
| Who has shell access; change process | |

## 5. Google Cloud and data protection

| Item | Answer |
| --- | --- |
| HUTCH-owned Google Cloud project and billing for Gemini (recommended over our key) | |
| Gemini Live concurrent-session quota for that project (need ≥ 30 for the pilot) | |
| Data processing agreement / approval of audio processing by Google | |
| Data retention: how long to keep call records and receipts | |
| Who can see the dashboard (agent and supervisor accounts) | |

## 6. Pilot operations

| Item | Answer |
| --- | --- |
| Retailer group for the pilot, and how they are told about the AI line | |
| Hours of operation; out-of-hours behaviour when agents are not available | |
| Contacts for incidents on both sides | |
| Weekly review meeting and KPI report recipients | |

"""Diagrams for the pilot proposal and study guide (matplotlib, no external tools).

    python docs/pilot/figures.py        -> docs/pilot/figures/*.png
"""

from __future__ import annotations

import shutil
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

OUT = Path(__file__).resolve().parent / "figures"
OUT.mkdir(exist_ok=True)
INK, MUTED = "#1f2937", "#6b7280"
C = {"onprem": "#e8f1fb", "cloud": "#fdf1e7", "box": "#ffffff", "hutch": "#eef7ee", "edge": "#2b6cb0"}


def box(ax, x, y, w, h, title, sub="", fc=C["box"], ec=INK, size=9):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.08", fc=fc, ec=ec, lw=1.1))
    ax.text(x + w / 2, y + h / 2 + (0.13 if sub else 0), title, ha="center", va="center", fontsize=size,
            fontweight="bold", color=INK)
    if sub:
        ax.text(x + w / 2, y + h / 2 - 0.2, sub, ha="center", va="center", fontsize=size - 2, color=MUTED)


def arrow(ax, a, b, label="", both=False, color=INK, dy=0.12, style="-|>"):
    ax.add_patch(FancyArrowPatch(a, b, arrowstyle=("<|-|>" if both else style), mutation_scale=11, lw=1.1,
                                 color=color, shrinkA=2, shrinkB=2))
    if label:
        ax.text((a[0] + b[0]) / 2, (a[1] + b[1]) / 2 + dy, label, ha="center", va="bottom", fontsize=7, color=MUTED)


def topology():
    fig, ax = plt.subplots(figsize=(11, 6.2))
    ax.set_xlim(0, 14)
    ax.set_ylim(0, 8)
    ax.axis("off")
    ax.add_patch(FancyBboxPatch((0.2, 0.3), 10.6, 7.3, boxstyle="round,pad=0.02", fc=C["onprem"], ec=C["edge"], lw=1.4))
    ax.text(0.45, 7.3, "HUTCH data centre (on-premises)", fontsize=11, fontweight="bold", color=C["edge"])
    ax.add_patch(FancyBboxPatch((11.2, 4.4), 2.6, 3.2, boxstyle="round,pad=0.02", fc=C["cloud"], ec="#c05621", lw=1.4))
    ax.text(11.35, 7.3, "Cloud (Google)", fontsize=11, fontweight="bold", color="#c05621")
    box(ax, 11.4, 5.1, 2.2, 1.4, "Gemini Live", "speech in/out\n(audio only)", fc="#fff")
    box(ax, 11.4, 0.6, 2.2, 1.3, "Retailer phone", "mobile / PSTN", fc="#f5f5f5")
    box(ax, 8.0, 0.6, 2.4, 1.3, "HUTCH SBC", "SIP trunk, G.711 A-law", fc=C["hutch"])
    box(ax, 8.0, 2.9, 2.4, 1.4, "Asterisk 20/22 LTS", "PJSIP, DTMF RFC 4733\nqueue: retail_agents")
    box(ax, 4.4, 2.9, 2.8, 1.4, "Telephony workers ×N", "AudioSocket bridge\n8↔16/24 kHz, keypad")
    box(ax, 4.4, 5.3, 2.8, 1.5, "Resolve API", "identity, intents,\nactions, receipts")
    box(ax, 0.6, 5.3, 2.8, 1.5, "PostgreSQL 18", "calls, events, actions,\nsandbox / audit")
    box(ax, 0.6, 2.9, 2.8, 1.4, "Agent dashboard", "nginx + React\nlive calls, receipts")
    box(ax, 0.6, 0.6, 2.8, 1.3, "Retailer platform + SMS", "HUTCH APIs (HTTP adapter)", fc=C["hutch"])
    box(ax, 4.4, 0.6, 2.8, 1.3, "Human agents", "existing call centre", fc=C["hutch"])
    arrow(ax, (11.4, 1.25), (10.4, 1.25), "call", both=True)
    arrow(ax, (9.2, 1.9), (9.2, 2.9), "SIP + RTP", both=True, dy=0.0)
    arrow(ax, (8.0, 3.6), (7.2, 3.6), "AudioSocket TCP", both=True)
    arrow(ax, (5.8, 4.3), (5.8, 5.3), "HMAC-signed HTTPS", both=True, dy=0.0)
    arrow(ax, (7.2, 4.0), (11.4, 5.6), "WSS audio (only egress)", both=True, color="#c05621")
    arrow(ax, (4.4, 6.05), (3.4, 6.05), "SQL", both=True)
    arrow(ax, (3.4, 3.6), (4.4, 5.5), "", both=True)
    arrow(ax, (4.4, 5.5), (3.0, 1.9), "REST", both=True)
    arrow(ax, (8.6, 2.9), (7.2, 1.5), "queue transfer", dy=-0.05)
    fig.tight_layout()
    fig.savefig(OUT / "fig_topology.png", dpi=170)
    plt.close(fig)


def sequence(name, title, actors, steps, height=7.5):
    fig, ax = plt.subplots(figsize=(11, height))
    n = len(actors)
    xs = [1 + i * (10 / (n - 1)) for i in range(n)]
    top = len(steps) * 0.55 + 1.2
    ax.set_xlim(0, 12)
    ax.set_ylim(0, top + 0.6)
    ax.axis("off")
    for x, a in zip(xs, actors):
        box(ax, x - 0.85, top - 0.2, 1.7, 0.6, a, size=8)
        ax.plot([x, x], [0.2, top - 0.2], color="#cbd5e1", lw=1, ls="--")
    y = top - 0.65
    for frm, to, label in steps:
        if frm == to:
            ax.text(xs[frm] + 0.1, y, label, fontsize=7.5, color=INK, va="center",
                    bbox=dict(fc="#fffbea", ec="#e5c46a", boxstyle="round,pad=0.25"))
        else:
            arrow(ax, (xs[frm], y), (xs[to], y), label, dy=0.04)
        y -= 0.55
    ax.set_title(title, fontsize=11, fontweight="bold", color=INK, loc="left")
    fig.tight_layout()
    fig.savefig(OUT / name, dpi=170)
    plt.close(fig)


def identity_states():
    fig, ax = plt.subplots(figsize=(11, 4.2))
    ax.set_xlim(0, 14)
    ax.set_ylim(0, 5)
    ax.axis("off")
    states = {"AWAITING_ID": (0.3, 2.2), "VERIFIED_CALLER": (3.8, 2.2), "AWAITING_OTP": (7.3, 2.2),
              "VERIFIED_STRONG": (10.8, 2.2), "LOCKED → agent": (5.5, 0.2)}
    for s, (x, y) in states.items():
        box(ax, x, y, 2.8, 1.0, s, fc="#fdecea" if "LOCKED" in s else "#ffffff", size=9)
    arrow(ax, (3.1, 2.7), (3.8, 2.7), "ID typed + number matches")
    arrow(ax, (6.6, 2.7), (7.3, 2.7), "PIN reset asked\n(SMS code sent)")
    arrow(ax, (10.1, 2.7), (10.8, 2.7), "code correct")
    arrow(ax, (1.7, 2.2), (5.6, 1.2), "3 failed IDs / throttled", dy=-0.35)
    arrow(ax, (8.7, 2.2), (8.3, 1.2), "3 wrong codes", dy=-0.3)
    ax.text(5.2, 3.65, "balance + transactions allowed", fontsize=8, color="#2f855a", ha="center")
    ax.text(12.2, 3.65, "PIN reset may be proposed\n(confirm: keypad 1)", fontsize=8, color="#2f855a", ha="center")
    ax.set_title("Step-up identity on a hotline call", fontsize=11, fontweight="bold", loc="left", color=INK)
    fig.tight_layout()
    fig.savefig(OUT / "fig_identity_states.png", dpi=170)
    plt.close(fig)


def latency_budget():
    parts = [("Caller stops; end-of-speech\ndetection (silence 0.7 s)", 0.70, "#93c5fd"),
             ("Model emits tool call", 0.25, "#a5b4fc"),
             ("Resolve: classify + DB + reply", 0.08, "#86efac"),
             ("Model starts speaking\n(first audio)", 0.70, "#fcd34d"),
             ("Jitter buffer + network", 0.10, "#fca5a5")]
    fig, ax = plt.subplots(figsize=(10, 2.6))
    left = 0
    for label, value, color in parts:
        ax.barh([0], [value], left=left, color=color, edgecolor="white")
        ax.text(left + value / 2, 0, f"{label}\n{value:.2f} s", ha="center", va="center", fontsize=7)
        left += value
    ax.set_xlim(0, left + 0.05)
    ax.set_yticks([])
    ax.set_xlabel("seconds from the end of the caller's words to the first syllable of the reply")
    ax.set_title(f"Reply latency budget (about {left:.1f} s; measured p50 1.7-1.8 s, p95 2.0 s with the fake model)",
                 fontsize=10, loc="left")
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    fig.tight_layout()
    fig.savefig(OUT / "fig_latency_budget.png", dpi=170)
    plt.close(fig)


def cost():
    labels = ["Today (cost review,\n3-turn call)", "Speak once\nper turn", "Short replies", "Reply text only",
              "Short memory", "Caching +\nskip easy turns"]
    usd = [0.055, 0.031, 0.022, 0.020, 0.015, 0.013]
    fig, ax = plt.subplots(figsize=(10, 3.6))
    bars = ax.bar(labels, [u * 300 for u in usd], color=["#f87171"] + ["#60a5fa"] * 4 + ["#34d399"])
    for b, u in zip(bars, usd):
        ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 0.3, f"LKR {u * 300:.1f}\n(${u:.3f})",
                ha="center", fontsize=8)
    ax.set_ylabel("Model cost per call, LKR (at 300 LKR/USD)")
    ax.set_ylim(0, 21)
    ax.set_title("Model (API) cost per call: measured baseline and planned reductions (cumulative)", fontsize=10,
                 loc="left")
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    fig.tight_layout()
    fig.savefig(OUT / "fig_cost.png", dpi=170)
    plt.close(fig)


def main():
    topology()
    identity_states()
    latency_budget()
    cost()
    A = ["Retailer", "Asterisk", "Worker", "Gemini Live", "Resolve", "Retail API"]
    sequence("fig_seq_balance.png", "Balance enquiry: identify by keypad, then ask by voice", A, [
        (0, 1, "dials 1717 (SIP INVITE)"), (1, 2, "POST /calls → call UUID"), (1, 2, "Dial(AudioSocket/...)"),
        (2, 4, "open phone session (HMAC)"), (4, 2, "opening + keypad: retailer_id"),
        (2, 3, "speak opening (snapshot)"), (3, 0, "'...type your retailer ID, then #'"),
        (0, 2, "DTMF 700121# (model hears silence)"), (2, 4, "keypad digits (HMAC)"),
        (4, 5, "find retailer; caller number = registered?"), (4, 2, "verified: 'How can I help?'"),
        (0, 3, "'what is my wallet balance?' (audio)"), (3, 2, "transcript + tool call"),
        (2, 4, "voice turn"), (4, 4, "rules: WALLET_BALANCE"), (4, 5, "GET wallet"),
        (4, 2, "'Your wallet balance is LKR 45,230.00 ...'"), (2, 3, "tool response (snapshot)"),
        (3, 0, "spoken reply in caller's language"),
    ], height=9)
    sequence("fig_seq_pin.png", "PIN reset: step-up with SMS code, keypad confirmation, receipt", A, [
        (0, 3, "'I forgot my PIN'"), (2, 4, "voice turn"), (4, 5, "SMS one-time code → registered number"),
        (4, 2, "keypad: otp (6 digits)"), (0, 2, "DTMF code"), (2, 4, "keypad otp"),
        (4, 4, "verify code (HMAC, 5 min, 3 tries)"), (4, 2, "proposal (hash, 5 min) + keypad: decision"),
        (3, 0, "'...Press 1 to confirm, 2 to cancel'"), (0, 2, "DTMF 1"), (2, 4, "decision (proposal id + hash)"),
        (4, 5, "reset PIN (Idempotency-Key)"), (5, 0, "new PIN by SMS to registered number"),
        (4, 4, "receipt + SHA-256 digest"), (4, 2, "'Done. Sent to number ending 0039.'"),
        (3, 0, "spoken confirmation"),
    ], height=8)
    voice_figs = Path(__file__).resolve().parents[3] / "hutch_zeptazvoice_updated_main" / "docs" / "figures"
    for name in ("load_worker_cpu.png", "load_latency.png"):
        if (voice_figs / name).exists():
            shutil.copy(voice_figs / name, OUT / name)
    print("figures:", sorted(p.name for p in OUT.glob("*.png")))


if __name__ == "__main__":
    main()

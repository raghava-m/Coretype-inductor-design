# Voice Co-Pilot for Cashless Pre-Authorization

## 1. Pitch
A real-time, bilingual Voice AI Co-Pilot built for **TPA hospital-desk coordinators** handling cashless health insurance admissions at noisy hospital counters. The coordinator speaks in Hinglish or Hindi (with Telugu tested as a stretch goal), and the agent checks member policy records and English policy clauses, speaks back in the coordinator's language, enforces a mandatory spoken read-back before writing any record, and raises a cashless pre-authorization ticket after explicit verbal confirmation.

## 2. Target User & Friction
- **Primary User:** TPA hospital-desk coordinator at a busy hospital admission/insurance counter.
- **Operational Friction:** Coordinators spend 15–20 minutes per case cross-checking policy records, waiting periods, room-rent caps, proportionate deductions, and non-payables across English documents while helping families under IRDAI's 1-hour cashless decision window.
- **Human Control:** Decision support only—final medical approval stays with the insurer/medical desk, and database writes require verbal confirmation after read-back.

## 3. Scope

### In Scope (Prototype Build)
- **Split-screen voice console:** Voice orb, live TTFB/tool latency counter, ambient-noise toggle, live transcript, cited policy sections/clauses, tool audit log, escalation handoff card, and live pre-auth ticket table.
- **Four tools + deterministic math:** `get_member_policy`, `search_health_policy_clauses`, `prepare_cashless_preauth`, `submit_cashless_preauth`, plus a deterministic `calculate_estimate` helper for room-rent proportionate deduction (the model narrates; Python computes).
- **Light member verification:** One lightweight verification step before exposing member details.
- **Seed dataset:** Two policy documents, a non-payables list, and ~20 mock patients.
- **One escalation path:** Handoff card + spoken transfer message when triggered.
- **Text fallback & backup video:** Text input mode if mic/network fails, plus a recorded backup demo video.

### Out of Scope (Slide Only)
- Telephony/SIP integration, policy renewals, general claim-status chat, Pub/Sub, BigQuery, Redis, reranking, and full Tamil support.
- Bonus items (cut first if time is tight): post-call summary, then per-turn sentiment tag.

## 4. 90-Second Demo Script
1. **0–5s (Noise + Verification):** Turn ambient noise ON. Coordinator performs quick member verification.
2. **5–30s (Hinglish Coverage & Room Rent):** Coordinator asks in Hinglish about `UHID 44910` and `laparoscopic cholecystectomy` cashless coverage and room-rent limit. Agent answers fast, showing clause citations, room-rent cap, and live latency on screen.
3. **30–45s (Mid-Sentence Barge-In):** Coordinator interrupts mid-sentence (`"Haan room rent samajh gaya, bas pre-auth raise kar do"`). Audio playback flushes immediately.
4. **45–70s (Read-Back Gate & Ticket Creation):** Agent reads back policy number, patient, hospital, and procedure. Coordinator confirms (`"Haan, submit kar do"`). A new ticket ID appears live in the ticket table.
5. **70–90s (Escalation & Wrap-Up):** A quick second scenario triggers an escalation (e.g., missing/ambiguous clause or PED/exclusion judgment call) and displays the handoff card. Close on latency and unit-economics assumptions.
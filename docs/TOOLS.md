``markdown
# Agent Tools & Deterministic Helpers

## 1. `get_member_policy`
Retrieves member, policy, and hospital eligibility details from Firestore after light verification.
- **Inputs:**
  - `uhid` (string, required): Member or hospital UHID.
  - `verification_code` (string, optional): Light verification token/DOB/last-4 check completed before exposing member details.
- **Outputs:**
  - `verified` (boolean)
  - `policy_id` (string), `plan_name` (string), `status` (string), `tenure_months` (integer)
  - `sum_insured` (number), `room_rent_limit_per_day` (number), `copay_percent` (number)
  - `hospital_network_status` (`"cashless_active" | "non_network" | "on_hold"`)

## 2. `search_health_policy_clauses`
Searches indexed English policy documents and non-payables rules using normalized English query terms.
- **Inputs:**
  - `english_query` (string, required): Normalized English medical/insurance search query translated from the coordinator's spoken request.
  - `doc_scope` (string, optional): `"all" | "policy_wordings" | "non_payables"` (default `"all"`).
  - `top_k` (integer, optional): Number of matching sections to return (default `3`).
- **Outputs:**
  - `matches` (array of objects):
    - `doc_id` (string)
    - `section_number` (string)
    - `heading` (string)
    - `clause_text` (string)
    - `relevance_score` (number)

## 3. `calculate_estimate` *(Deterministic Python Helper)*
Computes room-rent proportionate deduction and estimated payable amount deterministically in Python. The LLM narrates the result and must not compute arithmetic on its own.
- **Inputs:**
  - `total_estimated_bill` (number, required)
  - `eligible_room_rent_per_day` (number, required)
  - `selected_room_rent_per_day` (number, required)
  - `non_payable_items_amount` (number, optional, default `0`)
  - `copay_percent` (number, optional, default `0`)
- **Outputs:**
  - `proportionate_factor` (number): `min(1.0, eligible_room_rent_per_day / selected_room_rent_per_day)` when `selected_room_rent_per_day > eligible_room_rent_per_day`, else `1.0`.
  - `proportionate_deduction_amount` (number)
  - `net_eligible_before_copay` (number)
  - `copay_deduction_amount` (number)
  - `estimated_payable_amount` (number)

## 4. `prepare_cashless_preauth`
Validates pre-auth inputs, checks escalation thresholds, and issues a short-lived, single-use `confirmation_token` bound to the exact case fields for spoken read-back.
- **Inputs:**
  - `uhid` (string, required)
  - `policy_id` (string, required)
  - `patient_name` (string, required)
  - `hospital_id` (string, required)
  - `hospital_name` (string, required)
  - `procedure` (string, required)
  - `estimated_cost` (number, required)
- **Outputs:**
  - `ready_for_confirmation` (boolean)
  - `escalation_triggered` (boolean)
  - `escalation_reason` (string | null)
  - `confirmation_token` (string | null): Single-use token with TTL and hash of bound fields (`uhid`, `policy_id`, `hospital_id`, `procedure`, `estimated_cost`).
  - `spoken_readback_script` (string): Exact details for the agent to read back in the coordinator's language before submission.

## 5. `submit_cashless_preauth`
Commits a cashless pre-authorization ticket to Firestore only after explicit verbal confirmation (`"Haan"`) and valid `confirmation_token` verification. Any change to bound fields invalidates the token and requires a new `prepare_cashless_preauth` call.
- **Inputs:**
  - `confirmation_token` (string, required)
  - `user_confirmed` (boolean, required): Must be `true` following the spoken read-back.
  - `bound_fields_snapshot` (object, required): `{ "uhid", "policy_id", "hospital_id", "procedure", "estimated_cost" }`.
- **Outputs:**
  - `submitted` (boolean)
  - `ticket_id` (string | null)
  - `status` (`"SUBMITTED_FOR_REVIEW" | "REJECTED_INVALID_TOKEN" | "AWAITING_CONFIRMATION"`)
  - `message` (string)
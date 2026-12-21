export const CONTACT_CONSENT_VERSION = "contact-v1";

const INVALID_STORED_TEXT = /[\u0000\uD800-\uDFFF]/u;
const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
// JS and Python disagree on trimming and matching these code points. Reject
// them before trim so the same submission cannot acquire two identities.
const AMBIGUOUS_EMAIL_WHITESPACE = /[\u001C-\u001F\u0085\uFEFF]/u;

export function isAllowedLeadOrigin(origin) {
  return origin === "https://ai-revenue-agent-seven.vercel.app"
    || origin === "https://apex-content-worker-production.up.railway.app";
}

export function text(value, max = 500) {
  return typeof value === "string" ? value.trim().slice(0, max).replace(/[\uD800-\uDBFF]$/u, "") : "";
}

export function normalizeLeadPayload(value) {
  const payload = value && typeof value === "object" && !Array.isArray(value) ? value : {};
  // Reject oversized addresses before normalization can turn them into a different recipient.
  const emailValue = payload.contact_email ?? payload.email;
  const rawEmail = typeof emailValue === "string" ? emailValue.trim() : "";
  const email = rawEmail.toLowerCase();
  const companyValue = payload.company_name ?? payload.company;
  const rawCompany = typeof companyValue === "string" ? companyValue.trim() : "";
  const company = rawCompany.slice(0, 200).replace(/[\uD800-\uDBFF]$/u, "");
  const problem = typeof payload.pain_point === "string" ? payload.pain_point.trim() : "";
  const errors = [];

  if ((payload.website_confirm != null && typeof payload.website_confirm !== "string")
    || (typeof payload.website_confirm === "string" && payload.website_confirm.trim())) errors.push("spam_check_failed");
  if ((typeof emailValue === "string" && AMBIGUOUS_EMAIL_WHITESPACE.test(emailValue)) || INVALID_STORED_TEXT.test(rawEmail) || rawEmail.length > 320 || email.length > 320 || !EMAIL_PATTERN.test(email)) errors.push("valid_contact_email_required");
  if (!company || INVALID_STORED_TEXT.test(rawCompany)) errors.push("company_name_required");
  if (INVALID_STORED_TEXT.test(problem) || problem.length < 12 || problem.length > 1000) errors.push("problem_description_12_to_1000_characters_required");
  if (["first_name", "last_name", "industry", "website", "campaign"].some((key) =>
    typeof payload[key] === "string" && INVALID_STORED_TEXT.test(payload[key]))) errors.push("invalid_optional_text");
  if (payload.contact_consent !== true) errors.push("affirmative_contact_consent_required");
  if (payload.privacy_acknowledged !== true) errors.push("privacy_acknowledgement_required");

  if (payload.consent_version !== CONTACT_CONSENT_VERSION) errors.push("unsupported_consent_version");

  return { payload, email, company, errors };
}

/** Insert one new request only. A repeated request must never reset an existing
 * lead's processing status, revocation, or original consent audit record.
 * The database has a unique (property_id, email_hash) constraint.
 */
export async function insertUniqueLead(table, record) {
  return table.upsert(record, {
    onConflict: "property_id,email_hash",
    ignoreDuplicates: true,
  }).select("id").maybeSingle();
}


/** Bound actual incoming bytes rather than trusting the Content-Length header.
 * A public intake endpoint must not call request.json() on an unlimited stream.
 * This helper has no network, DB, or customer side effects.
 */
export async function readBoundedJson(request, maxBytes) {
  const lengthHeader = request.headers.get("content-length");
  if (lengthHeader !== null) {
    const declared = Number(lengthHeader);
    if (!Number.isSafeInteger(declared) || declared < 0 || declared > maxBytes) {
      return { ok: false, status: 413, error: "invalid_body_size" };
    }
  }
  if (!request.body) return { ok: false, status: 400, error: "invalid_json" };

  const reader = request.body.getReader();
  const bytes = new Uint8Array(maxBytes);
  let count = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      if (value.byteLength > maxBytes - count) {
        await reader.cancel().catch(() => {});
        return { ok: false, status: 413, error: "invalid_body_size" };
      }
      bytes.set(value, count);
      count += value.byteLength;
    }
    const decoded = new TextDecoder("utf-8", { fatal: true }).decode(bytes.subarray(0, count));
    return { ok: true, value: JSON.parse(decoded) };
  } catch {
    return { ok: false, status: 400, error: "invalid_json" };
  } finally {
    reader.releaseLock();
  }
}

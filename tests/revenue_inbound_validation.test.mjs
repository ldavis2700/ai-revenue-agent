import assert from "node:assert/strict";
import test from "node:test";
import { normalizeLeadPayload, text, insertUniqueLead, readBoundedJson, isAllowedLeadOrigin } from "../supabase/functions/revenue-inbound/lead-intake.mjs";

test("permits only the exact owned offer origins", () => {
  assert.equal(isAllowedLeadOrigin("https://ai-revenue-agent-seven.vercel.app"), true);
  assert.equal(isAllowedLeadOrigin("https://apex-content-worker-production.up.railway.app"), true);
  for (const origin of ["", null, "null", "https://evil.example", "http://apex-content-worker-production.up.railway.app",
    "https://apex-content-worker-production.up.railway.app.evil.example",
    "https://apex-content-worker-production.up.railway.app/", "https://other.up.railway.app"]) {
    assert.equal(isAllowedLeadOrigin(origin), false);
  }
});

test("normalizes a valid consented lead", () => {
  const result = normalizeLeadPayload({
    contact_email: "  Buyer@Example.COM  ",
    company_name: "  Buyer Co  ",
    pain_point: "  We need clearer responses to new inquiries.  ",
    contact_consent: true,
    privacy_acknowledged: true,
    consent_version: "contact-v1",
  });
  assert.deepEqual(result.errors, []);
  assert.equal(result.email, "buyer@example.com");
  assert.equal(result.company, "Buyer Co");
});

test("supports legacy email and company aliases", () => {
  const result = normalizeLeadPayload({
    email: "owner@example.com",
    company: "Owner Co",
    pain_point: "We need help responding to appointment inquiries.",
    contact_consent: true,
    privacy_acknowledged: true,
    consent_version: "contact-v1",
  });
  assert.deepEqual(result.errors, []);
});

test("requires explicit contact consent and privacy acknowledgement", () => {
  const result = normalizeLeadPayload({
    email: "owner@example.com",
    company: "Owner Co",
    pain_point: "Help us respond to new buyers faster.",
    contact_consent: "true",
    privacy_acknowledged: 1,
    consent_version: "contact-v1",
  });
  assert.deepEqual(result.errors, [
    "affirmative_contact_consent_required",
    "privacy_acknowledgement_required",
  ]);
});

test("requires meaningful preview context at the API boundary", () => {
  const base = {
    contact_email: "buyer@example.com",
    company_name: "Buyer Co",
    contact_consent: true,
    privacy_acknowledged: true,
    consent_version: "contact-v1",
  };
  const code = "problem_description_12_to_1000_characters_required";
  for (const pain_point of [undefined, "", "            ", "short", 123, {}, "x".repeat(1001)]) {
    const result = normalizeLeadPayload({ ...base, pain_point });
    assert.ok(result.errors.includes(code), String(pain_point));
  }
  for (const pain_point of ["x".repeat(12), "x".repeat(1000), "  Need help replying to buyers.  "]) {
    assert.deepEqual(normalizeLeadPayload({ ...base, pain_point }).errors, []);
  }
});

test("rejects the honeypot and malformed email addresses", () => {
  for (const email of ["missing-at.example.com", "name@localhost", "two words@example.com"]) {
    const result = normalizeLeadPayload({
      email,
      company: "Example Co",
      website_confirm: "spam",
      contact_consent: true,
      privacy_acknowledged: true,
    consent_version: "contact-v1",
    });
    assert.ok(result.errors.includes("spam_check_failed"));
    assert.ok(result.errors.includes("valid_contact_email_required"));
  }
});

test("handles non-object JSON bodies without throwing", () => {
  for (const value of [null, [], "lead"]) {
    const result = normalizeLeadPayload(value);
    assert.ok(result.errors.includes("valid_contact_email_required"));
    assert.ok(result.errors.includes("company_name_required"));
  }
});

test("trims and bounds stored text", () => {
  assert.equal(text("  abc  ", 10), "abc");
  assert.equal(text("123456", 4), "1234");
});

// Fake table simulates the existing unique (property_id,email_hash) constraint.
// No customer records are read or written by this test.
test("duplicate request preserves a revoked consent and processed status", async () => {
  // The deployed CHECK constraint represents revoked consent with suppressed + contact_allowed=false.
  const original = { id: "existing", status: "suppressed", contact_allowed: false, pain_point: "old" };
  let persisted = { ...original };
  let options, selected;
  const fakeTable = {
    upsert(record, opts) {
      options = opts;
      return { select(column) {
        selected = column;
        return { async maybeSingle() {
          if (persisted && opts.ignoreDuplicates) return { data: null, error: null };
          persisted = { id: "new", ...record };
          return { data: { id: persisted.id }, error: null };
        }};
      }};
    },
  };
  const result = await insertUniqueLead(fakeTable, {
    property_id: "003", email_hash: "hash", status: "new", contact_allowed: true, pain_point: "new",
  });
  assert.deepEqual(options, { onConflict: "property_id,email_hash", ignoreDuplicates: true });
  assert.equal(selected, "id");
  assert.deepEqual(result, { data: null, error: null });
  assert.deepEqual(persisted, original);
});

test("first valid request still inserts and returns its new receipt", async () => {
  let saved = null;
  const fakeTable = {
    upsert(record, opts) {
      return { select() { return { async maybeSingle() {
        assert.equal(opts.ignoreDuplicates, true);
        saved = { id: "new", ...record };
        return { data: { id: saved.id }, error: null };
      }}; }};
    },
  };
  const result = await insertUniqueLead(fakeTable, {
    property_id: "003", email_hash: "newhash", status: "new", contact_allowed: true,
  });
  assert.equal(result.data.id, "new");
  assert.equal(saved.status, "new");
  assert.equal(saved.contact_allowed, true);
});


test("public intake accepts well-formed JSON and an exact-size body", async () => {
  const max = 16 * 1024;
  const body = JSON.stringify({ x: "a".repeat(max - 8) });
  assert.equal(Buffer.byteLength(body), max);
  const req = new Request("https://example.test/", { method: "POST", body });
  const parsed = await readBoundedJson(req, max);
  assert.equal(parsed.ok, true);
  assert.equal(parsed.value.x.length, max - 8);
});

test("public intake rejects oversized stream even with no Content-Length", async () => {
  const max = 16 * 1024;
  const stream = new ReadableStream({
    start(controller) {
      controller.enqueue(new TextEncoder().encode(JSON.stringify({ x: "x".repeat(max) })));
      controller.close();
    },
  });
  const req = new Request("https://example.test/", { method: "POST", body: stream, duplex: "half" });
  assert.equal(req.headers.has("content-length"), false);
  assert.deepEqual(await readBoundedJson(req, max), {
    ok: false, status: 413, error: "invalid_body_size",
  });
});

test("public intake rejects oversized declared length without parsing", async () => {
  const max = 16 * 1024;
  const req = new Request("https://example.test/", {
    method: "POST", body: "{}", headers: { "content-length": String(max + 1) },
  });
  assert.deepEqual(await readBoundedJson(req, max), {
    ok: false, status: 413, error: "invalid_body_size",
  });
});

test("public intake rejects malformed JSON and invalid UTF-8", async () => {
  const max = 16 * 1024;
  const badJson = new Request("https://example.test/", { method: "POST", body: "{oops" });
  assert.deepEqual(await readBoundedJson(badJson, max), {
    ok: false, status: 400, error: "invalid_json",
  });
  const stream = new ReadableStream({
    start(controller) {
      controller.enqueue(new Uint8Array([255, 254]));
      controller.close();
    },
  });
  const invalidUtf8 = new Request("https://example.test/", { method: "POST", body: stream, duplex: "half" });
  assert.deepEqual(await readBoundedJson(invalidUtf8, max), {
    ok: false, status: 400, error: "invalid_json",
  });
});

test("rejects overlength email instead of silently changing the recipient", () => {
  const base = {
    company_name: "Example Co",
    pain_point: "Help us answer new quote requests.",
    contact_consent: true,
    privacy_acknowledged: true,
    consent_version: "contact-v1",
  };
  const overlong = "a".repeat(64) + "@" + "b".repeat(63) + "." +
    "c".repeat(63) + "." + "d".repeat(63) + "." + "e".repeat(63) + ".example.test";
  const atCap = "a".repeat(64) + "@" + "b".repeat(63) + "." +
    "c".repeat(63) + "." + "d".repeat(63) + "." + "e".repeat(58) + ".test";
  assert.equal(atCap.length, 320);
  assert.equal(overlong.length, 333);
  for (const contact_email of [overlong, atCap + "x", "İ".repeat(160) + "@example.test"]) {
    const result = normalizeLeadPayload({ ...base, contact_email });
    assert.ok(result.errors.includes("valid_contact_email_required"));
  }
  const boundary = normalizeLeadPayload({ ...base, contact_email: atCap });
  assert.deepEqual(boundary.errors, []);
  assert.equal(boundary.email, atCap);
  const alias = normalizeLeadPayload({ ...base, email: overlong });
  assert.ok(alias.errors.includes("valid_contact_email_required"));
});

test("rejects non-string identity fields rather than creating coerced recipients or companies", () => {
  const base = {
    contact_email: "buyer@example.test", company_name: "Example Co",
    pain_point: "Help us respond to incoming inquiries.",
    contact_consent: true, privacy_acknowledged: true,
    consent_version: "contact-v1",
  };
  for (const invalid of [["buyer@example.test"], {}, 123, true, {toString: "not callable"}]) {
    assert.ok(normalizeLeadPayload({...base, contact_email: invalid}).errors.includes("valid_contact_email_required"));
    assert.ok(normalizeLeadPayload({...base, company_name: invalid}).errors.includes("company_name_required"));
    assert.ok(normalizeLeadPayload({...base, contact_email: undefined, email: invalid}).errors.includes("valid_contact_email_required"));
    assert.ok(normalizeLeadPayload({...base, company_name: undefined, company: invalid}).errors.includes("company_name_required"));
    assert.equal(text(invalid), "");
  }
  assert.deepEqual(normalizeLeadPayload(base).errors, []);
});

test("malformed honeypot values are rejected without conversion exceptions", () => {
  const base = {
    contact_email: "buyer@example.test", company_name: "Example Co",
    pain_point: "Help us respond to incoming inquiries.",
    contact_consent: true, privacy_acknowledged: true,
    consent_version: "contact-v1",
  };
  for (const website_confirm of [[], {}, false, 0, {toString: "not callable"}]) {
    assert.ok(normalizeLeadPayload({...base, website_confirm}).errors.includes("spam_check_failed"));
  }
  for (const website_confirm of [undefined, null, "", "  "]) {
    assert.deepEqual(normalizeLeadPayload({...base, website_confirm}).errors, []);
  }
});

test("requires explicit current consent version, rejects missing or stale versions", () => {
  const base = { email: "buyer@example.test", company: "Buyer Co", pain_point: "Need help with inquiry replies.", contact_consent: true, privacy_acknowledged: true };
  assert.deepEqual(normalizeLeadPayload(base).errors, ["unsupported_consent_version"]);
  assert.deepEqual(normalizeLeadPayload({ ...base, consent_version: "contact-v1" }).errors, []);
  for (const consent_version of [undefined, null, "", " contact-v1 ", "contact-v2", 1, {}, ["contact-v1"]]) {
    assert.deepEqual(normalizeLeadPayload({ ...base, consent_version }).errors, ["unsupported_consent_version"]);
  }
});

test("rejects malformed Unicode in required fields without rejecting valid supplementary characters", () => {
  const base = { contact_email: "synthetic@example.test", company_name: "Synthetic test only", pain_point: "Need help responding to inquiries", contact_consent: true, privacy_acknowledged: true, consent_version: "contact-v1" };
  for (const [field, value, error] of [
    ["contact_email", "\ud800@example.test", "valid_contact_email_required"],
    ["company_name", "Synthetic\udfff", "company_name_required"],
    ["pain_point", "Need help with\ud800 inquiries", "problem_description_12_to_1000_characters_required"],
  ]) {
    assert.deepEqual(normalizeLeadPayload({ ...base, [field]: value }).errors, [error]);
  }
  assert.deepEqual(normalizeLeadPayload({ ...base, company_name: "Synthetic \u{1F680}", pain_point: "Need help with \u{1F680} inquiries" }).errors, []);
});

test("company cap preserves whole characters and rejects malformed input even past the cap", () => {
  const base = { contact_email: "synthetic@example.test", pain_point: "Need help responding to inquiries", contact_consent: true, privacy_acknowledged: true, consent_version: "contact-v1" };
  for (const [company_name, expected] of [
    ["x".repeat(199) + "\u{1F680}tail", "x".repeat(199)],
    ["x".repeat(198) + "\u{1F680}tail", "x".repeat(198) + "\u{1F680}"],
  ]) {
    const result = normalizeLeadPayload({ ...base, company_name });
    assert.deepEqual(result.errors, []);
    assert.equal(result.company, expected);
  }
  assert.deepEqual(normalizeLeadPayload({ ...base, company_name: "x".repeat(201) + "\ud800" }).errors, ["company_name_required"]);
});

test("rejects NUL and malformed optional text before storage, preserves complete Unicode at caps", () => {
  const base = { contact_email: "synthetic@example.test", company_name: "Synthetic only", pain_point: "Need help with inquiry replies", contact_consent: true, privacy_acknowledged: true, consent_version: "contact-v1" };
  for (const [field, error] of [["contact_email", "valid_contact_email_required"], ["company_name", "company_name_required"], ["pain_point", "problem_description_12_to_1000_characters_required"]]) {
    for (const bad of ["\0", "\ud800"]) {
      assert.deepEqual(normalizeLeadPayload({ ...base, [field]: base[field] + bad }).errors, [error]);
    }
  }
  for (const [field, max] of [["first_name", 100], ["last_name", 100], ["industry", 120], ["website", 500], ["campaign", 120]]) {
    for (const bad of ["\0", "\ud800"]) {
      assert.deepEqual(normalizeLeadPayload({ ...base, [field]: "x".repeat(max + 1) + bad }).errors, ["invalid_optional_text"]);
    }
    for (const n of [max - 1, max - 2]) {
      const value = "x".repeat(n) + "\u{1F680}";
      assert.deepEqual(normalizeLeadPayload({ ...base, [field]: value }).errors, []);
      assert.equal(text(value, max), n === max - 1 ? "x".repeat(n) : value);
    }
  }
  assert.deepEqual(normalizeLeadPayload({ ...base, website_confirm: "\ud800" }).errors, ["spam_check_failed"]);
  assert.deepEqual(normalizeLeadPayload(base).errors, []);
});

test("rejects ambiguous email whitespace before trim in both aliases", () => {
  const base = { company_name: "Synthetic only", pain_point: "Need help with inquiry replies", contact_consent: true, privacy_acknowledged: true, consent_version: "contact-v1" };
  for (const field of ["contact_email", "email"]) {
    for (const ch of ["\u001c", "\u001d", "\u001e", "\u001f", "\u0085", "\ufeff"]) {
      for (const value of [ch + "buyer@example.test", "buyer@example.test" + ch, "buy" + ch + "er@example.test"]) {
        assert.deepEqual(normalizeLeadPayload({ ...base, [field]: value }).errors, ["valid_contact_email_required"]);
      }
    }
    const valid = normalizeLeadPayload({ ...base, [field]: " Buyer@Example.TEST " });
    assert.deepEqual(valid.errors, []);
    assert.equal(valid.email, "buyer@example.test");
  }
});

test("rejects ambiguous whitespace in raw company, context, honeypot and optional text", () => {
  const base = { email: "synthetic@example.test", pain_point: "Need help with inquiry replies", contact_consent: true, privacy_acknowledged: true, consent_version: "contact-v1" };
  const fields = [
    ["company_name", "company_name_required"], ["company", "company_name_required"],
    ["pain_point", "problem_description_12_to_1000_characters_required"],
    ["website_confirm", "spam_check_failed"],
    ...["first_name", "last_name", "industry", "website", "campaign"].map(key => [key, "invalid_optional_text"]),
  ];
  for (const [field, error] of fields) {
    for (const ch of ["\u001c", "\u001d", "\u001e", "\u001f", "\u0085", "\ufeff"]) {
      for (const value of [ch, ch + "x".repeat(11), "x".repeat(501) + ch]) {
        assert.deepEqual(normalizeLeadPayload({ ...base, company: "Synthetic only", [field]: value }).errors, [error], field);
      }
    }
  }
  const control = { ...base, company_name: "  Café \u{1F680}  ", pain_point: "  Need help with café inquiries  ", website_confirm: "\u00a0\t ", first_name: "  Zoë  " };
  assert.deepEqual(normalizeLeadPayload(control).errors, []);
  assert.equal(normalizeLeadPayload(control).company, "Café \u{1F680}");
  assert.equal(text(control.first_name), "Zoë");
});

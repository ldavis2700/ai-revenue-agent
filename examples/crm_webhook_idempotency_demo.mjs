// Synthetic, offline CRM webhook review demonstration. No network or real records.
// This models an atomic uniqueness constraint; Map is NOT a distributed lock.
// In a real CRM require a provider-supported unique key/upsert or durable atomic
// reservation plus recovery/reconciliation. Never blindly retry a timed-out create.
function model() {
  const contacts = new Map(), deliveries = new Map();
  return {
    handle(event) {
      if (!event || typeof event.id !== "string" || !event.id.trim()) return "review_missing_event_id";
      if (typeof event.email !== "string") return "review_missing_email";
      const email = event.email.trim().toLowerCase();
      if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) return "review_invalid_email";
      if (deliveries.has(event.id)) {
        return deliveries.get(event.id) === email ? "replay_noop" : "review_conflicting_replay";
      }
      const exists = contacts.has(email);
      contacts.set(email, {email});
      deliveries.set(event.id, email);
      return exists ? "existing_noop" : "created";
    },
    size() { return contacts.size; }
  };
}
function runTests() {
  const m = model();
  const cases = [
    [{id:"mock-1",email:"person@example.invalid"},"created"],
    [{id:"mock-1",email:"person@example.invalid"},"replay_noop"],
    [{id:"mock-2",email:" PERSON@example.invalid "},"existing_noop"],
    [{id:"mock-1",email:"other@example.invalid"},"review_conflicting_replay"],
    [{id:"mock-3"},"review_missing_email"],
    [{id:"mock-4",email:"invalid"},"review_invalid_email"],
    [{email:"other@example.invalid"},"review_missing_event_id"],
    [{id:"mock-5",email:"other@example.invalid"},"created"],
    [{id:"mock-5",email:"other@example.invalid"},"replay_noop"]
  ];
  for (const [input, expected] of cases) {
    const actual = m.handle(input);
    if (actual !== expected) throw new Error("Expected "+expected+", got "+actual);
  }
  if (m.size() !== 2) throw new Error("Expected exactly two synthetic contacts");
  return {passed:cases.length+1,contacts:m.size(),externalCalls:0};
}
export {model,runTests};
console.log(runTests());

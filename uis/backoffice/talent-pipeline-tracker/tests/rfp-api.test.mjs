import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { ACCESS_TOKEN_KEY, NexovaApiClient } from "../lib/nexova-api.ts";
import { getRfpTicket, uploadRfp } from "../lib/rfp-api.ts";

class MemoryStorage {
  values = new Map();
  getItem(key) { return this.values.get(key) ?? null; }
  setItem(key, value) { this.values.set(key, value); }
  removeItem(key) { this.values.delete(key); }
}

describe("RFP API client", () => {
  it("uploads a PDF with authenticated multipart form data and no forced content type", async () => {
    const storage = new MemoryStorage();
    storage.setItem(ACCESS_TOKEN_KEY, "test-token");
    const client = new NexovaApiClient({ storage });
    client["fetcher"] = async (url, init) => {
      assert.equal(url, "http://localhost:8000/api/rfp/tickets");
      assert.equal(init.method, "POST");
      assert.equal(new Headers(init.headers).get("Authorization"), "Bearer test-token");
      assert.equal(new Headers(init.headers).has("Content-Type"), false);
      assert.ok(init.body instanceof FormData);
      return Response.json({ id: "ticket-1", status: "analizando" }, { status: 202 });
    };
    const file = new File(["%PDF-1.7"], "request.pdf", { type: "application/pdf" });
    assert.deepEqual(await uploadRfp(file, client), { id: "ticket-1", status: "analizando" });
    assert.equal(client.getAccessToken(), "test-token");
  });

  it("encodes ticket ids in detail lookups", async () => {
    const client = new NexovaApiClient({
      storage: new MemoryStorage(),
      fetcher: async (url, init) => {
        assert.equal(url, "http://localhost:8000/api/rfp/tickets/id%2Fwith%20space");
        assert.equal(new Headers(init.headers).get("Authorization"), null);
        return Response.json({ id: "id/with space", status: "analizando" });
      },
    });
    const result = await getRfpTicket("id/with space", client);
    assert.equal(result.id, "id/with space");
  });
});

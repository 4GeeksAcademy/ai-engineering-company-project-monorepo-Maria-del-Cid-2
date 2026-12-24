import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { requiresAuthentication } from "../lib/auth-navigation.ts";

describe("RFP route authentication", () => {
  it("protects the RFP intake and nested ticket pages", () => {
    assert.equal(requiresAuthentication("/rfps"), true);
    assert.equal(requiresAuthentication("/rfps/new"), true);
    assert.equal(requiresAuthentication("/rfps/ticket-123"), true);
  });
});

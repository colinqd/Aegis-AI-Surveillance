import {describe, expect, it, vi, afterEach} from "vitest";
import {apiClient, ApiError} from "../src/api";

/**
 * The console used to replace every 401/403 reason with generic text, so an operator saw
 * "no permission" when the real cause was "no executor bound". These tests pin the server code
 * reaching the UI.
 */
const session = {baseUrl: "", siteId: "site-1", userId: "user-1", token: "t", role: "viewer" as const};

function mockFetch(status: number, body: unknown) {
  vi.stubGlobal("fetch", vi.fn(async () =>
    new Response(JSON.stringify(body), {status, headers: {"Content-Type": "application/json"}})
  ));
}

afterEach(() => vi.unstubAllGlobals());

describe("api error reporting", () => {
  it("passes a server reason through unchanged", async () => {
    mockFetch(409, {detail: "ptz_executor_not_configured"});
    const api = apiClient(session);
    await expect(api.get("/x")).rejects.toSatisfy(
      (e: unknown) => e instanceof ApiError && e.message.includes("ptz_executor_not_configured")
    );
  });

  it("keeps the server reason when adding the 403 hint", async () => {
    mockFetch(403, {detail: "site_scope_mismatch"});
    const api = apiClient(session);
    try {
      await api.get("/x");
      throw new Error("expected a rejection");
    } catch (error) {
      const message = (error as ApiError).message;
      expect(message).toContain("site_scope_mismatch");
      expect(message).toContain("权限");
    }
  });

  it("flattens FastAPI's validation array instead of rendering an object", async () => {
    // A raw array reaching JSX crashes React with "Objects are not valid as a React child".
    mockFetch(422, {detail: [{msg: "field required"}, {msg: "too long"}]});
    const api = apiClient(session);
    try {
      await api.get("/x");
      throw new Error("expected a rejection");
    } catch (error) {
      const message = (error as ApiError).message;
      expect(typeof message).toBe("string");
      expect(message).toContain("field required");
      expect(message).toContain("too long");
    }
  });

  it("falls back to a status message when the body has no detail", async () => {
    mockFetch(500, {});
    const api = apiClient(session);
    await expect(api.get("/x")).rejects.toBeInstanceOf(ApiError);
  });
});

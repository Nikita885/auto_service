const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

function clientWith(fetch) {
  const data = new Map([["client.access", "expired"], ["client.refresh", "valid-refresh"]]);
  const localStorage = { getItem: k => data.get(k) || null, setItem: (k,v) => data.set(k,v), removeItem: k => data.delete(k) };
  const sandbox = { window: {}, fetch, localStorage, setTimeout, clearTimeout, AbortController };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../../apps/web/static/web/js/core.js"), "utf8"), sandbox);
  return { api: sandbox.window.App.createClient("client"), data };
}
const response = (status, data = {}) => ({ status, ok: status < 400, statusText: "error", json: async () => data });

test("temporary refresh failure preserves both tokens", async () => {
  for (const fail of [() => { throw new TypeError("offline"); }, () => response(502)]) {
    let n = 0;
    const { api, data } = clientWith(async () => ++n === 1 ? response(401) : fail());
    await assert.rejects(api.get("/auth/me/"));
    assert.equal(data.get("client.refresh"), "valid-refresh");
    assert.equal(data.get("client.access"), "expired");
  }
});

test("invalid refresh clears tokens", async () => {
  const { api, data } = clientWith(async () => response(401));
  await assert.rejects(api.get("/auth/me/"));
  assert.equal(data.size, 0);
});

test("late refresh cannot sign back in or clear a newer login", async () => {
  for (const status of [200, 401]) {
    for (const relogin of [false, true]) {
      const started = Promise.withResolvers(), delayed = Promise.withResolvers();
      const { api, data } = clientWith(async url => {
        if (url.endsWith("/logout/")) return response(204);
        if (!url.endsWith("/refresh/")) return response(401);
        started.resolve();
        return delayed.promise;
      });
      const pending = api.get("/auth/me/");
      await started.promise;
      await api.signOut();
      if (relogin) api.store.save("new-access", "new-refresh");
      delayed.resolve(response(status, { access: "old-access", refresh: "old-refresh" }));
      await assert.rejects(pending);
      assert.equal(data.get("client.access"), relogin ? "new-access" : undefined);
      assert.equal(data.get("client.refresh"), relogin ? "new-refresh" : undefined);
    }
  }
});

test("two late 401 responses rotate once and replay only in the same session", async () => {
  let count = 0;
  const delayed = Promise.withResolvers();
  const { api } = clientWith(async (url, options) => {
    if (url.endsWith("/refresh/")) {
      count++;
      return response(200, { access: "updated", refresh: "rotated" });
    }
    if (options.headers.Authorization === "Bearer updated") return response(200, "ok");
    return url.endsWith("/slow/") ? delayed.promise : response(401);
  });
  const slow = api.get("/slow/");
  assert.equal(await api.get("/fast/"), "ok");
  delayed.resolve(response(401));
  assert.equal(await slow, "ok");
  assert.equal(count, 1);
});

test("a stale write is never replayed under another account", async () => {
  for (const status of [200, 401]) {
    let requests = 0;
    const delayed = Promise.withResolvers();
    const { api, data } = clientWith(() => { requests++; return delayed.promise; });
    const pending = api.post("/bookings/", {});
    data.set("client.access", "another-account");
    data.set("client.refresh", "another-refresh");
    delayed.resolve(response(status));
    await assert.rejects(pending);
    assert.equal(requests, 1);
  }
});

test("logout submits refresh for server revocation and clears local state", async () => {
  const calls = [];
  const { api, data } = clientWith(async (url, options) => { calls.push([url, options]); return response(204); });
  await api.signOut();
  assert.equal(data.size, 0);
  assert.equal(calls[0][0], "/api/v1/auth/logout/");
  assert.equal(JSON.parse(calls[0][1].body).refresh, "valid-refresh");
});

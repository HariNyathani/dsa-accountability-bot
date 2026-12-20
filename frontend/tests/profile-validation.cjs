// Run after npm run build with playwright-core on NODE_PATH. All requests are local fixtures.
const { chromium } = require("playwright-core");
const assert = require("node:assert/strict");
const path = require("node:path");
const origin = "http://127.0.0.1:47982";
const owner = "123456789012345678";
const peer = "223456789012345678";
const entry = { user_id: peer, username: "other_user", discord_username: "Peer",
  current_streak: 7, longest_streak: 23, total_messages: 97, consistency_pct: 65, days_posted: 46, rank: 1 };

(async () => {
  const browser = await chromium.launch({ channel: "chrome" });
  try {
    for (const isMobile of [false, true]) {
      const context = await browser.newContext({ isMobile,
        viewport: isMobile ? { width: 390, height: 844 } : { width: 1366, height: 830 } });
      const page = await context.newPage();
      const calls = [];
      let signedIn = true;
      page.setDefaultTimeout(6500);
      // Count date formatting operations to catch expensive rerenders on pointer movement.
      await page.addInitScript(() => {
        const getter = Object.getOwnPropertyDescriptor(Intl.DateTimeFormat.prototype, "format").get;
        window.dayFormats = 0;
        Object.defineProperty(Intl.DateTimeFormat.prototype, "format", { get() {
          const format = getter.call(this);
          return value => { window.dayFormats++; return format(value); };
        }});
      });
      await page.route("**/*", route => {
        const url = new URL(route.request().url());
        const p = url.pathname;
        if (url.origin !== origin) return route.abort();
        if (p.startsWith("/assets/")) return route.fulfill({ path: path.resolve("dist" + p) });
        if (p === "/auth/me") return route.fulfill(signedIn ?
          { json: { authenticated: true, user: { id: owner, username: "Owner" } } } :
          { status: 401, json: { authenticated: false, user: null } });
        if (!p.startsWith("/api/")) return route.fulfill({ path: path.resolve("dist/index.html") });
        calls.push(p);
        const send = data => route.fulfill({ json: { data } });
        if (p === "/api/leaderboard") return send({ entries: [entry], total_users: 1, active_streaks: 1 });
        if (p === "/api/users/other_user" || p === "/api/users/" + peer) return send(entry);
        if (p === "/api/users/" + owner) return send({ user_id: owner, discord_username: "Owner" });
        if (p === "/api/users/" + owner + "/dashboard-aggregate") return send({
          stats: { ...entry, user_id: owner, posted_today: true }, topics: { frequency: [] },
          difficulty: { easy: 0, medium: 0, hard: 0 }
        });
        if (p === "/api/users/" + owner + "/heatmap") return send({ window_end: "2024-02-29", dates: {"2024-02-29": 2}, rest_dates: [], active_days: 1 });
        if (p === "/api/summaries/" + owner) return send({ summaries: [] });
        return route.fulfill({ status: 403, json: { detail: "Private" } });
      });
      await page.goto(origin + "/leaderboard");
      await page.getByRole("link", { name: "Peer" }).click();
      await page.getByText("97", { exact: true }).waitFor();
      assert.equal(calls.filter(p => p === "/api/leaderboard").length, 1);
      await page.reload();
      await page.getByText("46", { exact: true }).waitFor();
      await page.getByText(/private to the profile owner/).waitFor();
      assert.equal(await page.getByRole("grid").count(), 0);
      assert.equal(await page.getByText("No topics yet").count(), 0);
      signedIn = false;
      await page.goto(origin + "/u/" + peer);
      await page.getByText("97", { exact: true }).waitFor();
      assert(calls.every(p => ["/api/leaderboard", "/api/users/other_user", "/api/users/" + peer].includes(p)));
      signedIn = true;
      await page.goto(origin + "/u/" + owner);
      await page.getByRole("grid").waitFor();
      await page.getByText("Total Questions", { exact: true }).waitFor();
      await page.getByText(/Unenrolled/).waitFor();
      assert.equal(calls.filter(p => p.endsWith("/stats")).length, 0);
      const cells = page.getByRole("gridcell");
      assert.equal(await cells.count(), 365);
      assert.match(await cells.last().getAttribute("aria-label"), /2 questions on Feb 29, 2024/);
      const before = await page.evaluate(() => window.dayFormats);
      for (let i = 0; i < 6; i++) await cells.nth(i).hover();
      assert.equal(await page.evaluate(() => window.dayFormats), before);
      console.log("PASS", isMobile ? "mobile" : "desktop", "leaderboard, reload, guest, owner, SRS default, hover");
      await context.close();
    }
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });

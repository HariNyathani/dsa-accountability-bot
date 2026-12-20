// Run against an isolated Vite build. Requests never leave the browser.
// Supply playwright-core via NODE_PATH and pass the build directory as argv[2].
const { chromium } = require("playwright-core");
const assert = require("node:assert/strict");
const path = require("node:path");
const root = path.resolve(process.argv[2] || "dist");
const origin = "http://127.0.0.1:47982";
const user = { id: "123456789012345678", username: "Fixture" };
const cookie = { url: origin, name: "dsa_session", value: "synthetic", httpOnly: true };

(async () => {
  const browser = await chromium.launch({ channel: "chrome" });
  try {
    for (const isMobile of [false, true]) {
      const context = await browser.newContext({ isMobile,
        viewport: isMobile ? {width: 390, height: 844} : {width: 1366, height: 830} });
      const page = await context.newPage();
      page.setDefaultTimeout(8000);
      let status = 200, calls = 0, target = "/auth/me";
      await context.addCookies([cookie]);
      await page.route("**/*", async route => {
        const url = new URL(route.request().url());
        const p = url.pathname;
        if (url.origin !== origin) return route.abort();
        if (p === "/me") return route.fulfill({path: path.join(root, "index.html")});
        if (p.startsWith("/assets/")) return route.fulfill({path: path.join(root, p)});
        if (p.endsWith(target)) {
          calls++;
          if (status === 0) return route.abort("connectionreset");
          if (status !== 200) return route.fulfill({status, json: {error: "test failure"}});
        }
        if (p === "/auth/logout") {
          assert.equal(route.request().method(), "POST");
          return route.fulfill({json: {success: true}});
        }
        if (p === "/auth/me") return route.fulfill({json: {authenticated: true, user}});
        if (p.startsWith("/api/")) return route.fulfill({json: {data: {
          user_id: user.id, dates: {}, rest_dates: [], active_days: 0, recent_logs: [],
          summaries: [], discord_username: user.username
        }}});
        return route.abort();
      });
      const grid = page.getByRole("grid");
      await page.goto(origin + "/me");
      await grid.waitFor();
      const sameCookie = async () => assert.equal(
        (await context.cookies()).find(c => c.name === cookie.name)?.value, cookie.value);
      for (target of ["/auth/me", "/heatmap"]) {
        for (const error of [500, 502, 503, 504, 0, 403, 401]) {
          status = error;
          calls = 0;
          await page.reload();
          const guest = target === "/auth/me" && error === 401;
          if (guest) await page.getByText("Authentication Required").waitFor();
          else if (target === "/auth/me") await page.getByText("Retry session check").waitFor();
          else await page.getByText("Activity could not be loaded.").waitFor();
          assert.equal(calls, [401, 403].includes(error) ? 1 : 2);
          if (!guest) assert.equal(await page.getByText("Authentication Required").count(), 0);
          await sameCookie();
          status = 200;
          if (guest) await page.reload();
          else if (target === "/auth/me") await page.getByText("Retry session check").click();
          else await page.getByRole("button", {name:"Retry",exact:true}).click();
          await grid.waitFor();
          await sameCookie();
          console.log("PASS", isMobile ? "mobile" : "desktop", target, error || "connectionreset");
        }
      }
      for (const [suffix, label] of [
        ["/dashboard-aggregate", "Stats and charts"],
        ["/activity", "Recent activity"],
        ["/summaries/" + user.id, "Weekly summaries"],
        ["/reminders/" + user.id, "Reminder settings"],
      ]) {
        target = suffix;
        status = 503;
        calls = 0;
        await page.reload();
        const message = page.getByText(label + " could not be loaded.", { exact: true });
        await message.waitFor();
        await grid.waitFor();
        assert.equal(calls, 2);
        if (suffix === "/dashboard-aggregate") {
          assert.equal(await page.getByText(/No topics yet|No difficulty data|No data yet/).count(), 0);
        }
        if (suffix.startsWith("/summaries/")) assert.equal(await page.getByText("No summaries yet").count(), 0);
        status = 200;
        await page.getByRole("button", {name: "Retry", exact: true}).click();
        await page.waitForLoadState("networkidle");
        await message.waitFor({state: "hidden"});
        assert.equal(calls, 3);
        await sameCookie();
        console.log("PASS", isMobile ? "mobile" : "desktop", label, "503 recovery");
      }
      if (!isMobile) {
        target = "/auth/logout";
        for (status of [503, 0, 200]) {
          const dialog = status === 200 ? null : page.waitForEvent("dialog").then(async d => {
            assert.match(d.message(), /Sign out failed/);
            await d.accept();
          });
          await page.locator("#user-menu-btn:visible").first().click();
          await page.getByRole("option", {name: /Log Out/}).click();
          if (dialog) {
            await dialog;
            await sameCookie();
            await grid.waitFor();
          } else {
            await page.getByText("Authentication Required").waitFor();
          }
          console.log("PASS desktop explicit logout", status || "connectionreset");
        }
      }
      await context.close();
    }
  } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });

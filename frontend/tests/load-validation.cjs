// Local synthetic traffic only. Run after npm run build with playwright-core available.
const {chromium} = require("playwright-core");
const assert = require("node:assert/strict");
const path = require("node:path");
const origin = "http://127.0.0.1:47982";
const user = {id:"123456789012345678",username:"Fixture"};
const root = path.resolve(process.argv[2] || "dist");
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
(async () => {
  const browser = await chromium.launch({channel:"chrome"});
  try {
    for (const width of [1366,390]) {
      const page = await browser.newPage({viewport:{width,height:820}});
      page.setDefaultTimeout(8000);
      await page.addInitScript(() => {
        const fetch = window.fetch.bind(window);
        window.fetch = (url, init) => {
          if (String(url).startsWith("/api/")) window.started ??= performance.now();
          return fetch(url, init);
        };
        new MutationObserver(() => {
          if (document.querySelector('[role=gridcell]')) window.heat ??= performance.now();
          if (document.body?.textContent.includes("Email Setup:")) window.lower ??= performance.now();
        }).observe(document,{childList:true,subtree:true});
      });
      let slots = 3, busy = 0, start, calls = [], waiting = [];
      await page.route("**/*", async route => {
        const url = new URL(route.request().url()), p = url.pathname;
        if (url.origin !== origin) return route.abort();
        if (p === "/me" || p === "/revision") return route.fulfill({path:path.join(root,"index.html")});
        if (p.startsWith("/assets/")) return route.fulfill({path:path.join(root,p)});
        if (p === "/auth/me") return route.fulfill({json:{authenticated:true,user}});
        if (!p.startsWith("/api/")) return route.abort();
        start ??= Date.now();
        calls.push([p.split("/").pop(),Date.now()-start]);
        if (busy >= slots) await new Promise(resolve => waiting.push(resolve));
        busy++;
        await wait(100);
        busy--;
        waiting.shift()?.();
        if (p.endsWith("/due")) return route.fulfill({json:[{problem_id:42,revision_id:4,
          title:"Fixture problem",confidence_last:3,days_remaining:0,topics:["Arrays"],difficulty:"Easy"}]});
        if (p.endsWith("/all")) return route.fulfill({json:{items:[],total_count:0}});
        if (p.endsWith("/review")) return route.fulfill({json:{success:true}});
        return route.fulfill({json:{data:{user_id:user.id,dates:{},rest_dates:[],active_days:0,
          recent_logs:[],summaries:[],discord_username:user.username}}});
      });
      for (slots of [3,6]) {
        const samples = [];
        for (let i=0;i<3;i++) {
          calls=[]; start=undefined;
          await page.goto(origin+"/me");
          await page.getByRole("gridcell").last().waitFor();

          await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
          await page.getByText("Email Setup:",{exact:false}).first().waitFor();
          const times = await page.evaluate(() => [Math.round(window.heat-window.started),
            Math.max(0, Math.round(window.lower-window.heat))]);
          samples.push([calls.filter(([,t])=>t<90).length, ...times]);
          assert.equal(calls.length,6);
        }
        console.log(width,slots,"[burst, heatmap ms, additional scroll wait ms]",JSON.stringify(samples));
      }
      await page.goto(origin+"/revision");
      await page.getByRole("button",{name:"Open review for Fixture problem"}).click();
      calls=[];
      await Promise.all([
        page.waitForResponse(r => r.url().includes("/revision/due")),
        page.waitForResponse(r => r.url().includes("/revision/all")),
        page.getByRole("button",{name:/Mastered/}).click(),
      ]);
      await page.waitForLoadState("networkidle");
      console.log(width,"review",calls);
      assert.deepEqual(calls.map(([name])=>name).sort(),["all","due","review"]);
      await page.close();
    }
  } finally {await browser.close();}
})().catch(error => {console.error(error);process.exitCode=1;});

// Renders the three figure pages written by update.py to PNG files.
// Run  NODE_PATH=$(npm root -g) node render.js WORKDIR/figures
// Needs Playwright with Chromium. In Claude's cloud workspace both are preinstalled.
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

(async () => {
  const dir = path.resolve(process.argv[2] || '.');
  const manifest = JSON.parse(fs.readFileSync(path.join(dir, 'manifest.json'), 'utf8'));
  const launch = {};
  if (process.env.HTTPS_PROXY) launch.proxy = { server: process.env.HTTPS_PROXY };
  const browser = await chromium.launch(launch);
  const ctx = await browser.newContext({ viewport: { width: 760, height: 900 }, deviceScaleFactor: 3 });
  const page = await ctx.newPage();
  for (const item of manifest) {
    await page.goto('file://' + path.join(dir, item.html), { waitUntil: 'networkidle', timeout: 60000 });
    await page.evaluate(() => document.fonts.ready);
    const fontOk = await page.evaluate(() => document.fonts.check('16px "Source Sans 3"'));
    const el = await page.$('#fig');
    await el.screenshot({ path: path.join(dir, item.png) });
    console.log('wrote', item.png, fontOk ? '' : '(Source Sans 3 not loaded, fallback font used)');
  }
  await browser.close();
})().catch((e) => { console.error('RENDER_FAILED', e.message); process.exit(1); });

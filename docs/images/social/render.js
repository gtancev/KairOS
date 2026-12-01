// Renders social-preview.html to a 1280x640 PNG: node render.js "$PWD/social-preview.html" "$PWD/social-preview.png"
const { chromium } = require('playwright');
(async () => { const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1280, height: 640 }, deviceScaleFactor: 1 });
await p.goto('file://' + process.argv[2]); await p.waitForTimeout(300); await p.screenshot({ path: process.argv[3] }); await b.close(); })();

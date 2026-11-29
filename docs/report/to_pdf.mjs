// Render docs/report/MasteryLoop_Report.html to PDF (needs Playwright's Chromium).
import { chromium } from "playwright";
import { fileURLToPath, pathToFileURL } from "url";
import path from "path";

const here = path.dirname(fileURLToPath(import.meta.url));
const exe = process.env.CHROMIUM_PATH || undefined;
const browser = await chromium.launch(exe ? { executablePath: exe } : {});
const page = await browser.newPage();
await page.goto(pathToFileURL(path.join(here, "MasteryLoop_Report.html")).href, { waitUntil: "networkidle" });
await page.pdf({
  path: path.join(here, "MasteryLoop_Report.pdf"), format: "A4", printBackground: true,
  displayHeaderFooter: true, headerTemplate: "<span></span>",
  footerTemplate: '<div style="font-size:8px;color:#888;width:100%;text-align:center;">MasteryLoop · MLOps course project · page <span class="pageNumber"></span> of <span class="totalPages"></span></div>',
  margin: { top: "16mm", bottom: "18mm", left: "15mm", right: "15mm" },
});
await browser.close();
console.log("pdf written");

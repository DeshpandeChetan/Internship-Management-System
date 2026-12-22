const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const rules = fs.readFileSync(path.resolve(__dirname, '../../templates/includes/break_date_rules.html'), 'utf8');

(async () => {
    const browser = await chromium.launch({executablePath: process.env.IMS_BROWSER_PATH || undefined});
    try {
        for (const width of [390, 1440]) {
            const page = await browser.newPage({viewport: {width, height: 900}});
            const errors = [];
            page.on('pageerror', error => errors.push(error.message));
            await page.setContent(`<form>
                <select name="student"><option value="full" data-programme-start="2022-06-01" data-programme-end="2027-05-31">Five years</option>
                <option value="short" data-programme-start="2022-06-01" data-programme-end="2025-05-31">Three years</option>
                <option value="missing">Missing dates</option></select>
                <select name="break_type"><option value="regular">Regular Internship Break</option><option value="assessment">Assessment Break</option></select>
                <input name="start_date" type="date"><input name="end_date" type="date">
                </form>${rules}`);
            const start = page.locator('[name="start_date"]');
            const end = page.locator('[name="end_date"]');
            const type = page.locator('[name="break_type"]');
            assert.equal(await start.getAttribute('min'), '2022-06-01');
            assert.equal(await end.getAttribute('max'), '2026-05-31');
            await type.selectOption('assessment');
            assert.equal(await start.getAttribute('min'), '2026-06-01');
            assert.equal(await end.getAttribute('max'), '2027-05-31');
            await start.fill('2023-06-01');
            await start.dispatchEvent('change');
            assert.equal(await start.evaluate(input => input.checkValidity()), false);
            await page.locator('[name="student"]').selectOption('short');
            assert.equal(await type.locator('[value="assessment"]').isDisabled(), true);
            await type.selectOption('regular');
            assert.equal(await end.getAttribute('max'), '2025-05-31');
            await page.locator('[name="student"]').selectOption('missing');
            assert.equal(await start.isDisabled(), true);
            assert.equal(await end.isDisabled(), true);
            assert.deepEqual(errors, []);
            await page.close();
            process.stdout.write(`Break date-picker checks passed at width ${width}\n`);
        }
    } finally {
        await browser.close();
    }
})().catch(error => {console.error(error); process.exitCode = 1;});

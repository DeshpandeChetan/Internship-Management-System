const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const root = path.resolve(__dirname, '../..');
const read = file => fs.readFileSync(path.join(root, 'templates/includes', file), 'utf8');
const popup = read('action_popup.html');
const handler = read('form_handling.html');
const css = fs.readFileSync(path.join(process.env.TEMP, 'ims-login-bootstrap.css'), 'utf8');
const bootstrapJS = fs.readFileSync(path.join(process.env.TEMP, 'ims-table-bootstrap.js'), 'utf8');
const script = html => html.match(/<script>([\s\S]*)<\/script>/)[1];

(async () => {
    const browser = await chromium.launch({executablePath: process.env.IMS_BROWSER_PATH || undefined});
    try {
        for (const width of [390, 1440]) {
            const page = await browser.newPage({viewport: {width, height: 900}});
            const errors = [];
            const submissions = [];
            page.on('pageerror', error => errors.push(error.message));
            await page.route('http://ims.test/**', route => {
                if (route.request().method() !== 'POST') return route.fulfill({body: '<html><body></body></html>'});
                submissions.push(route.request().postData());
                return route.fulfill({status: 400, contentType: 'application/json', body: JSON.stringify({errors: {marks_awarded: ['Please correct these marks.']}})});
            });
            await page.goto('http://ims.test/');
            await page.setContent(`<style>${css}</style><div class="modal" id="entry" tabindex="-1"><div class="modal-dialog"><div class="modal-content"><div class="modal-body">
                <form method="post" action="/save" data-ims-final-submit="Submit these marks? Changes after submission require Admin approval.">
                    <select name="status"><option value="draft">Draft</option><option value="submitted">Submitted</option></select>
                    <input name="marks_awarded" type="number" value="80" required>
                    <button type="submit" data-ims-marks-save><span data-ims-marks-label>Save Draft</span></button>
                </form></div></div></div></div>`);
            await page.addScriptTag({content: bootstrapJS});
            await page.locator('body').evaluate((el, html) => el.insertAdjacentHTML('beforeend', html.replace(/<script>[\s\S]*<\/script>/, '')), popup);
            await page.addScriptTag({content: script(popup)});
            await page.addScriptTag({content: script(handler)});
            await page.evaluate(() => bootstrap.Modal.getOrCreateInstance(document.querySelector('#entry')).show());
            await page.getByRole('button', {name: 'Save Draft', exact: true}).click();
            await page.locator('#entry .invalid-feedback').waitFor();
            assert.equal(submissions.length, 1);
            assert.equal(await page.locator('#imsActionPopup').isVisible(), false);
            await page.locator('select[name="status"]').selectOption('submitted');
            await page.getByRole('button', {name: 'Submit Marks', exact: true}).click();
            await page.locator('#imsActionPopup.show').waitFor();
            assert.equal(submissions.length, 1);
            assert.equal(await page.locator('#entry').isVisible(), false);
            await page.getByRole('button', {name: 'Cancel', exact: true}).click();
            await page.locator('#entry.show').waitFor();
            assert.equal(submissions.length, 1);
            assert.equal(await page.locator('[name="marks_awarded"]').inputValue(), '80');
            await page.getByRole('button', {name: 'Submit Marks', exact: true}).click();
            await page.locator('#imsActionPopup.show').waitFor();
            await page.getByRole('button', {name: 'Confirm', exact: true}).click();
            await page.locator('#entry .invalid-feedback').waitFor();
            await page.waitForFunction(() => document.querySelector('#entry').classList.contains('show'));
            assert.equal(submissions.length, 2);
            assert.ok(submissions[1].includes('submitted'));
            assert.equal(await page.locator('[name="marks_awarded"]').inputValue(), '80');
            assert.deepEqual(errors, []);
            await page.close();
            console.log('Marks confirmation checks passed at width', width);
        }
    } finally { await browser.close(); }
})().catch(error => {console.error(error); process.exitCode = 1;});

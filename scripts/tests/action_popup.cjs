const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const root = path.resolve(__dirname, '../..');
const popup = fs.readFileSync(path.join(root, 'templates/includes/action_popup.html'), 'utf8');
const bootstrap = fs.readFileSync(process.env.IMS_BOOTSTRAP_JS || path.join(process.env.TEMP, 'ims-table-bootstrap.js'), 'utf8');
const css = fs.readFileSync(process.env.IMS_BOOTSTRAP_CSS || path.join(process.env.TEMP, 'ims-login-bootstrap.css'), 'utf8');

(async () => {
    const browser = await chromium.launch({executablePath: process.env.IMS_BROWSER_PATH || undefined});
    try {
        for (const width of [390, 1440]) {
            const page = await browser.newPage({viewport: {width, height: 900}});
            const errors = [];
            page.on('pageerror', error => errors.push(error.message));
            page.on('dialog', async dialog => { errors.push('Native dialog: ' + dialog.message()); await dialog.dismiss(); });
            await page.setContent(`<style>${css}</style><form method="post" id="delete" data-ims-confirm="Permanently delete this record? This cannot be undone."><input type="hidden" name="csrfmiddlewaretoken" value="test"><button>Delete Permanently</button></form>
                <form method="post" id="decision"><button name="action" value="faculty">Approve</button><button name="action" value="reject" data-ims-confirm="Reject this registration?">Reject</button></form>`);
            await page.addScriptTag({content: bootstrap});
            await page.evaluate(() => {
                window.submissions = [];
                document.addEventListener('submit', event => {
                    event.preventDefault();
                    window.submissions.push({form: event.target.id, action: event.submitter.value});
                });
            });
            await page.locator('body').evaluate((body, html) => body.insertAdjacentHTML('beforeend', html.replace(/<script>[\s\S]*<\/script>/, '')), popup);
            await page.addScriptTag({content: popup.match(/<script>([\s\S]*)<\/script>/)[1]});
            await page.getByRole('button', {name: 'Delete Permanently', exact: true}).click();
            await page.locator('#imsActionPopup.show').waitFor();
            assert.deepEqual(await page.evaluate(() => submissions), []);
            await page.getByRole('button', {name: 'Cancel', exact: true}).click();
            await page.locator('#imsActionPopup').waitFor({state: 'hidden'});
            assert.deepEqual(await page.evaluate(() => submissions), []);
            await page.getByRole('button', {name: 'Reject', exact: true}).click();
            await page.locator('#imsActionPopup.show').waitFor();
            await page.getByRole('button', {name: 'Confirm', exact: true}).click();
            await page.waitForFunction(() => submissions.length === 1);
            assert.deepEqual(await page.evaluate(() => submissions[0]), {form: 'decision', action: 'reject'});
            await page.getByRole('button', {name: 'Approve', exact: true}).click();
            assert.equal(await page.evaluate(() => submissions.length), 2);
            await page.evaluate(() => { IMSPopup.show('<img src=x onerror=alert(1)>'); });
            await page.locator('#imsActionPopup.show').waitFor();
            assert.equal(await page.locator('#imsActionPopupMessage img').count(), 0);
            const bounds = await page.locator('#imsActionPopup .modal-content').boundingBox();
            assert.ok(bounds.x >= 0 && bounds.x + bounds.width <= width);
            await page.getByRole('button', {name: 'OK', exact: true}).click();
            await page.locator('#imsActionPopup').waitFor({state: 'hidden'});
            assert.deepEqual(errors, []);
            await page.close();
            console.log('Bootstrap confirmation checks passed at width', width);
        }
    } finally { await browser.close(); }
})().catch(error => {console.error(error); process.exitCode = 1;});

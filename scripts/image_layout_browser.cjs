const {chromium}=require('playwright'),fs=require('node:fs/promises'),assert=require('node:assert/strict'),{createHash}=require('node:crypto');
(async()=>{const browser=await chromium.launch({headless:true});try{
const page=await browser.newPage({acceptDownloads:true});const errors=[];page.on('pageerror',e=>errors.push(e.message));
const path=process.argv[2],buf=await fs.readFile(path),project=JSON.parse(buf);
await page.goto('http://127.0.0.1:8765/matrix.html');
await page.locator('#load').setInputFiles({name:'assay-matrix.json',mimeType:'application/json',buffer:buf});
await page.waitForFunction(n=>document.querySelectorAll('#preview image').length===n&&!document.querySelector('#open').disabled,project.sources.length);
assert.equal(await page.locator('#scaleOn').isChecked(),false);
assert.equal(await page.locator('#fit').inputValue(),'contain');
const [saved]=await Promise.all([page.waitForEvent('download'),page.locator('#save').click()]);
const doc=JSON.parse(await fs.readFile(await saved.path(),'utf8'));
assert.deepEqual(doc.cells,project.cells);
for(const s of doc.sources){const orig=project.sources.find(x=>x.id===s.id);assert.equal(s.sha256,orig.sha256);assert.equal(createHash('sha256').update(Buffer.from(s.data.split(',')[1],'base64')).digest('hex'),orig.sha256)}
await page.goto('http://127.0.0.1:8765/app.html');
await page.locator('[data-a="assayMatrix"]').evaluate(e=>e.click());
const frame=page.frameLocator('#assayMatrixFrame');
await frame.locator('#load').setInputFiles({name:'assay-matrix.json',mimeType:'application/json',buffer:buf});
await frame.locator('#preview image').first().waitFor({state:'attached'});
await frame.locator('#export').click();
await page.waitForFunction(n=>document.querySelectorAll('image[data-sci-source^="matrix-bioslide-"]').length===n&&!document.querySelector('#assayMatrixDialog').open,project.sources.length);
const [fig]=await Promise.all([page.waitForEvent('download'),page.locator('[data-a="sciSaveProject"]').evaluate(e=>e.click())]);
const f=JSON.parse(await fs.readFile(await fig.path(),'utf8'));
assert.equal(f.sources.filter(s=>s.id.startsWith('matrix-bioslide-')).length,project.sources.length);
assert.equal(f.untrackedImageCount,0);assert.deepEqual(errors,[]);
console.log('PASS BioSlide display PNG -> image-layout matrix -> editable figure, original display bytes retained');
}finally{await browser.close()}})().catch(e=>{console.error(e);process.exit(1)});

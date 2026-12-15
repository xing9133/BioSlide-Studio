const {chromium}=require('playwright'),fs=require('node:fs/promises'),path=require('node:path'),assert=require('node:assert/strict'),{createHash}=require('node:crypto');
(async()=>{const root=process.argv[2],browser=await chromium.launch({headless:true});
try{
const page=await browser.newPage({acceptDownloads:true});const errors=[];page.on('pageerror',e=>errors.push(e.message));
await page.goto('http://127.0.0.1:8765/app.html');
const expected=new Map();
for(const folder of ['native-figure','svs-figure','native-overview','svs-overview']){
  const buf=await fs.readFile(path.join(root,folder,'assay-matrix.json'));const p=JSON.parse(buf);
  for(const s of p.sources){assert(!expected.has(s.id),'duplicate asset ID');expected.set(s.id,s.sha256)}
  await page.locator('[data-a="assayMatrix"]').evaluate(e=>e.click());
  const frame=page.frameLocator('#assayMatrixFrame');
  await frame.locator('#load').setInputFiles({name:'assay-matrix.json',mimeType:'application/json',buffer:buf});
  await frame.locator('#preview image').first().waitFor({state:'attached'});
  await frame.locator('#export').click();
  await page.waitForFunction(n=>document.querySelectorAll('image[data-sci-source^="matrix-bioslide-"]').length===n&&!document.querySelector('#assayMatrixDialog').open,expected.size);
}
const [file]=await Promise.all([page.waitForEvent('download'),page.locator('[data-a="sciSaveProject"]').evaluate(e=>e.click())]);
const buf=await fs.readFile(await file.path());const doc=JSON.parse(buf);
assert.equal(doc.sources.filter(s=>expected.has(s.id)).length,expected.size);
for(const s of doc.sources.filter(s=>expected.has(s.id))){assert.equal(s.sha256,expected.get(s.id));assert.equal(createHash('sha256').update(Buffer.from(s.data.split(',')[1],'base64')).digest('hex'),expected.get(s.id))}
assert.equal(doc.untrackedImageCount,0);assert.deepEqual(errors,[]);
await fs.writeFile(path.join(root,'combined-figure.json'),buf);
const report={scope:'Actual mixed matrix import and editable source integrity; no manual layout or journal acceptance claim',source_count:expected.size,matrices:4,original_display_bytes_retained:true,untracked_images:0};
await fs.writeFile(path.join(root,'combined-figure-report.json'),JSON.stringify(report,null,2));console.log(JSON.stringify(report));
}finally{await browser.close()}})().catch(e=>{console.error(e);process.exit(1)});

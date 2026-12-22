const {chromium}=require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const assert=require('node:assert/strict')
const origin='http://127.0.0.1:'+Number(process.argv[2])
async function test(){
    const browser=await chromium.launch({channel:'chrome'})
    const errors=[]
    async function page(path, width=1100){
        const p=await browser.newPage({viewport:{width,height:900}})
        p.setDefaultTimeout(22000)
        p.on('pageerror',e=>errors.push(e.message))
        p.on('dialog',d=>d.accept())
        await p.route('**/*',route=>{
            const url=new URL(route.request().url())
            if(url.origin===origin && !url.pathname.endsWith('mascot3d.js'))return route.continue()
            return route.fulfill({contentType:'application/javascript',body:''})
        })
        await p.goto(origin+path)
        return p
    }
    try {
        const admin=await page('/admin.html')
        const guest=await page('/',390)
        const mode=async(m,label)=>{
            await admin.check('input[name=guestMode][value='+m+']')
            await admin.click('#guestApply')
            await admin.locator('#guestState').filter({hasText:label}).waitFor()
        }
        await guest.getByText(/Solo play is paused/).waitFor()
        assert(await guest.isDisabled('#soloStart'))
        await mode('open','Open')
        await guest.reload()
        await guest.click('#soloStart')
        await guest.waitForURL('**/allocation.html?mode=solo')
        await guest.waitForFunction(()=>document.querySelector('#soloIntro')?.textContent.includes('Month 2'))
        await guest.click('#btnSubmit')
        await guest.waitForURL('**/dashboard.html?mode=solo')
        const month=async m=>guest.locator('#monthBadge').filter({hasText:'Month '+m}).waitFor()
        await month(2)
        await mode('paused','Paused')
        await guest.getByText(/Solo play is paused/).waitFor()
        assert(await guest.locator('#mainContent').evaluate(el=>el.inert))
        await mode('finish','Finish current')
        await guest.waitForFunction(()=>!document.querySelector('#mainContent').inert)
        const other=await page('/')
        await other.getByText(/Only games already/).waitFor()
        assert(await other.isDisabled('#soloStart'))
        await guest.click('#logoutBtn')
        await guest.getByText('Resume Month 2').click()
        await month(2)
        for(let m=2;m<=12;m++){
            await month(m)
            if(m===6){
                await guest.click('#staySingleBtn')
                await guest.locator('#relationshipVal').filter({hasText:/single/i}).waitFor()
            }
            await guest.click('[data-tab=invest]')
            if(await guest.isVisible('#allocSection')){
                await guest.click('#allocSubmit')
                await guest.locator('#allocSection').waitFor({state:'hidden'})
            }
            await guest.click('#endTurnBtn')
        }
        await guest.getByText('12 months complete').waitFor()
        assert.match(await guest.innerText('#soloScore'),/\/ 100/)
        await guest.click('#soloResults a')
        await guest.getByText('View my results').waitFor()
        assert(!await guest.isVisible('#soloReplay'))
        assert.deepEqual(errors,[])
        console.log('PASS guest mobile 12 months, controls, pause, finish-only, resume and results')
    } finally {await browser.close()}
}
test().catch(e=>{console.error(e);process.exitCode=1})

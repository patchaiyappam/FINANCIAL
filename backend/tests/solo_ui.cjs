const {chromium}=require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const {loanInSix,discussion}=require('./family_budget_ui.cjs')
const assert=require('node:assert/strict')
const origin='http://127.0.0.1:'+Number(process.argv[2])
async function test(){
    const browser=await chromium.launch({channel:'chrome'})
    const errors=[]
    async function page(path, width=1100){
        const p=await browser.newPage({viewport:{width,height:900}})
        p.setDefaultTimeout(22000)
        p.on('pageerror',e=>{console.error(e.message);errors.push(e.message)})
        p.on('console',msg=>{if(msg.type()==='error')console.error(msg.text())})
        p.on('dialog',d=>d.type()==='prompt' ? d.accept('1000') : d.accept())
        await p.route('**/*',route=>{
            const url=new URL(route.request().url())
            if(url.origin===origin && !url.pathname.endsWith('mascot3d.js'))return route.continue()
            return route.fulfill({contentType:'application/javascript',body:''})
        })
        // The interactive release test uses a real model. Simulate the native
        // API locally so automated tests never download weights or need a GPU.
        await p.addInitScript(() => {
            window.testPrompts = []
            Object.defineProperty(window, 'LanguageModel', {configurable:true,value:{
                availability:async()=> 'available',
                create:async()=>({
                    destroy(){},
                    clone:async()=>({
                        destroy(){},
                        async prompt(text) {
                            window.testPrompts.push(text)
                            if(text.includes('unavailable now')) throw Error('offline')
                            if(text.includes('family worry')) return "I'm worried we can't pay them back."
                            if(text.includes('bad quote')) return 'I have already spent ₹64000.'
                            return 'I would love to cook together at home.'
                        }
                    })
                })
            }})
        })
        await p.goto(origin+path)
        return p
    }
    try {
        const admin=await page('/admin.html')
        const guest=await page('/',390)
        async function inspect(name) {
            const overflow=await guest.evaluate(()=>document.documentElement.scrollWidth-innerWidth)
            if(process.env.MM_SNAPSHOTS) await guest.screenshot({path:'.test-runtime/flow-'+name+'.png'})
            assert(overflow<=1, name+' overflows by '+overflow+'px')
        }
        const mode=async(m,label)=>{
            await admin.check('input[name=guestMode][value='+m+']')
            await admin.click('#guestApply')
            await admin.locator('#guestState').filter({hasText:label}).waitFor()
        }
        await guest.getByText(/Solo play is paused/).waitFor()
        assert(await guest.isDisabled('#soloStart'))
        await inspect('lobby')
        await guest.setViewportSize({width:1366,height:880})
        await inspect('desktop')
        await guest.setViewportSize({width:390,height:850})
        await mode('open','Open')
        await guest.reload()
        await guest.click('#soloStart')
        await guest.waitForURL('**/allocation.html?mode=solo')
        await guest.waitForFunction(()=>document.querySelector('#soloIntro')?.textContent.includes('Month 2'))
        await guest.locator('#btnSubmit:enabled').waitFor()
        await guest.locator('#openingPlan[data-ready=yes]').waitFor()
        await inspect('opening')
        await guest.click('#radioOuter')
        await guest.locator('.toggle-slider').click()
        await guest.locator('.toggle-slider').click()
        await guest.fill('#valStocks','120000')
        assert(await guest.isDisabled('#btnSubmit'))
        await guest.fill('#valStocks','10000')
        assert(await guest.isEnabled('#btnSubmit'))
        await guest.click('#btnSubmit')
        await guest.waitForURL('**/dashboard.html?mode=solo')
        const month=async m=>guest.locator('#chapterNumber').filter({hasText:'Month '+String(m).padStart(2,'0')+' / 12'}).waitFor()
        await month(2)
        await guest.locator('#goalCard').waitFor()
        await guest.click('#viewHistory')
        await guest.locator('#tab-history.active').waitFor()
        await guest.click('[data-tab=home]')
        await guest.evaluate(()=>window.scrollTo(0,0))
        await inspect('overview')
        await guest.setViewportSize({width:1366,height:880})
        await inspect('wide')
        await guest.setViewportSize({width:390,height:850})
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
        let lastWorth
        for(let m=2;m<=12;m++){
            await month(m)
            if(m===6){
                assert(!await guest.isVisible('#endTurnBtn'))
                await guest.click('#actionBannerBtn')
                await inspect('offers')
                if(process.env.MM_MARRY) {
                    await loanInSix(guest)
                    await guest.click('#actionBannerBtn')
                    await guest.getByRole('button',{name:/Marry The Earner/i}).click()
                    await guest.locator('#relationshipVal').filter({hasText:/earner/i}).waitFor()
                } else {
                    await guest.click('#staySingleBtn')
                    await guest.locator('#relationshipVal').filter({hasText:/single/i}).waitFor()
                }
            }
            if(m===7 && process.env.MM_MARRY){
                await guest.click('#actionBannerBtn')
                await guest.locator('#spouseAiPanel[data-active=true]').waitFor()
                const requests=[]
                guest.on('request',r=>{if (r.method()==='POST') requests.push(r.url())})
                const chat=async text=>{
                    await guest.fill('#negoInput',text)
                    await guest.click('#negoSend')
                    await guest.locator('#negoSend:enabled').waitFor()
                }
                await chat('My parents offered to help')
                await chat('What about cooking at home?')
                const prompts=await guest.evaluate(()=>window.testPrompts)
                assert.equal(prompts.length,2)
                assert.match(prompts[1],/My parents offered to help/)
                assert.match(prompts[1],/Generous and outgoing/)
                assert.match(prompts[1],/loan to repay|bills are already/)
                assert.equal(await guest.locator('.ai-voice').count(),2)
                await chat('bad quote')
                assert(!((await guest.innerText('#negoChat')).includes('64000')))
                await chat('family worry test')
                assert(!((await guest.innerText('#negoChat')).includes('pay them back')))
                await chat('unavailable now')
                assert.equal(await guest.locator('#spouseAiPanel').getAttribute('data-active'),'false')
                assert.deepEqual(requests,[])
                assert.equal(await guest.innerText('#negoRound'),'1 / 3')
                console.log('PASS native AI simulation, local chat, context, malformed replies, fallback')
                await discussion(guest)
            }
            if(await guest.isVisible('#actionBannerBtn')){
                await guest.click('#actionBannerBtn')
                await guest.locator('#allocSection').waitFor()
                await guest.waitForFunction(()=>document.querySelector('#cashVal').textContent ===
                    document.querySelector('#allocAvailable').textContent)
                if(m===6 && process.env.MM_MARRY) {
                    const available = Number((await guest.innerText('#allocAvailable')).replace(/[^\d.]/g,''))
                    await guest.fill('#allocStocks',String(Math.floor(available)))
                }
                if(m===2){
                    await guest.click('[data-plan=reserve]')
                    assert(Number(await guest.inputValue('#allocEf'))>0)
                    await inspect('invest')
                    await guest.click('[data-plan=growth]')
                    assert(Number(await guest.inputValue('#allocStocks'))>0)
                    await guest.click('[data-plan=cash]')
                    assert.equal(await guest.inputValue('#allocStocks'),'0')
                    await guest.fill('#allocStocks','-50')
                    assert(await guest.isDisabled('#allocSubmit'))
                    await guest.fill('#allocStocks','500')
                    await guest.locator('#allocSection details').first().locator('summary').click()
                    await guest.fill('#allocLiquidFund','1500')
                }
                await guest.click('#allocSubmit')
                await guest.locator('#allocSection').waitFor({state:'hidden'})
            }
            if(m===2){
                await guest.locator('#endTurnBtn').waitFor()
                await guest.click('[data-tab=invest]')
                const holdings=await guest.innerText('#investmentPortfolioList')
                assert.match(holdings,/Liquid Mutual Fund/)
                assert.match(holdings,/current monthly fee/)
                assert.doesNotMatch(holdings,/NaN/)
                await guest.click('[data-tab=home]')
            }
            if(m===12){
                await guest.locator('#endTurnBtn').waitFor()
                await guest.waitForFunction(()=>!document.querySelector('#netWorthVal').classList.contains('ticking'))
                lastWorth=await guest.innerText('#netWorthVal')
            }
            await guest.click('#endTurnBtn')
        }
        await guest.getByText('12 months complete').waitFor()
        await guest.locator('#yearRecap .year-bars').waitFor()
        assert.equal(await guest.locator('.year-bars div').count(),12)
        assert.equal(await guest.innerText('#soloWorth'),lastWorth)
        assert((await guest.locator('.year-bars div').last().getAttribute('title')).endsWith(lastWorth))
        await inspect('results')
        assert.match(await guest.innerText('#soloScore'),/\/ 100/)
        await guest.click('#soloResults a')
        await guest.getByText('View my results').waitFor()
        assert(!await guest.isVisible('#soloReplay'))
        assert.deepEqual(errors,[])
        console.log('PASS guest mobile 12 months, controls, pause, finish-only, resume and results')
    } finally {await browser.close()}
}
test().catch(e=>{console.error(e);process.exitCode=1})

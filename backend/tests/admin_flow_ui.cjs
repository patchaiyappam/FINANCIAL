// Run with Chrome and PLAYWRIGHT_MODULE pointing to Playwright. All requests stay in fixtures.
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const assert = require('node:assert/strict')
const path = require('node:path')
const origin = 'http://money.test'
const game = {current_month: 1, game_status: 'active'}

async function check() {
    const browser = await chromium.launch({channel: process.env.PLAYWRIGHT_CHANNEL || 'chrome'})
    try {
        const page = await browser.newPage()
        page.setDefaultTimeout(5000)
        const errors = []
        const changes = []
        let admin = false
        let absent = false
        let committed = null
        let waiting = false
        page.on('pageerror', err => errors.push(err.message))
        page.on('console', msg => {
            if (msg.type() === 'error' && /load error/i.test(msg.text())) errors.push(msg.text())
        })
        await page.route('**/*', async route => {
            const req = route.request()
            const url = new URL(req.url())
            const name = url.pathname
            if (url.origin !== origin || name.endsWith('mascot3d.js'))
                return route.fulfill({contentType:'application/javascript',body:''})
            if (name === '/js/config.js') return route.fulfill({contentType:'application/javascript', body: `
                const API_BASE_URL = '/api'
                window.supabase = {auth: {
                    getSession: async () => ({data: {session: ${admin ? "{access_token:'fixture',user:{email:'demo@example.test'}}" : 'null'}}}),
                    resetPasswordForEmail: async (email, opts) => {window.recovery = [email,opts.redirectTo];return {}},
                    updateUser: async () => {sessionStorage.setItem('saved','yes');return {}},
                    onAuthStateChange: () => {}
                }}
            `})
            if (!name.startsWith('/api/')) return route.fulfill({path: path.join('frontend', name)})
            if (name === '/api/admin/attendance') {
                const change = req.postDataJSON()
                changes.push(change)
                absent = change.absent
            }
            if (name === '/api/negotiate/commit') committed = req.postDataJSON()
            const responses = {
                '/api/negotiate': {pending_id:42,intent:'REFUSE',params:{},confirmation:'Decline this request?'},
                '/api/negotiate/commit': {resolved:true,outcome:'refused',spouse_line:'Understood.',
                    reason:'Declined', round:1, max_rounds:3},
                '/api/game-status': game,
                '/api/admin/roster': {can_mark:true,roster:[{user_id:'p1',username:'test',absent}]},
                '/api/admin/attendance': {message:'Updated'},
                '/api/admin/players': {game,players:[]},
                '/api/admin/events': [], '/api/leaderboard': game.game_status === 'ended'
                    ? [4,3,2,1].map(n => ({users:{name:'Team '+n},financial_health_score:n,net_worth:100*n}))
                    : [],
                '/api/dashboard': {
                    game:{game_status:'active',current_month:7},
                    player:{month:7,spouse_archetype:'teacher',cash:50000,net_worth:65000,status:waiting?'waiting':'active'},
                    allocation:{required:true,done:false,available_cash:50000},
                    negotiation:{active:!committed,round:1,max_rounds:3,satisfaction:60,
                        proposal:{title:'Family function',description:'Decide together',ask:30000}},
                    event_logs:[]
                }
            }
            return route.fulfill({json:responses[name] || {}})
        })

        await page.goto(origin + '/admin-login.html')
        await page.fill('#email','admin@example.test')
        await page.click('#forgotPassword')
        await page.waitForSelector('#loginStatus')
        const recovery = origin + '/admin-login.html?recovery=1'
        assert.deepEqual(await page.evaluate(() => window.recovery),['admin@example.test', recovery])
        await page.goto(recovery)
        await page.getByText(/invalid or expired/).waitFor()
        assert(await page.isDisabled('#submitBtn'))
        admin = true
        await page.reload()
        await page.fill('#password','fixture123')
        await page.fill('#confirmPassword','different')
        await page.click('#submitBtn')
        await page.getByText(/must match/).waitFor()
        await page.fill('#confirmPassword','fixture123')
        await page.click('#submitBtn')
        await page.waitForURL(origin + '/admin.html')
        assert.equal(await page.evaluate(() => sessionStorage.saved),'yes')
        await page.click('[data-tab="players"]')
        await page.click('[data-absent="true"]')
        await page.click('[data-absent="false"]')
        await page.waitForSelector('[data-absent="true"]')
        assert.deepEqual(changes,[{user_id:'p1',absent:true},{user_id:'p1',absent:false}])
        await page.goto(origin + '/dashboard.html')
        await page.getByText('Discuss the budget',{exact:true}).click()
        await page.waitForSelector('#tab-protect.active #negotiationSection')
        await page.fill('#negoInput','no')
        await page.click('#negoSend')
        await page.getByText('Decline this request?').waitFor()
        assert.equal(committed, null)
        await page.click('#negoConfirmYes')
        await page.waitForSelector('#negotiationSection',{state:'hidden'})
        assert.equal(committed.pending_id,42)
        assert.equal(committed.message,'no')
        await page.locator('#actionBanner[data-task=allocate]').waitFor()
        waiting = true
        await page.reload()
        await page.getByText('Turn locked',{exact:true}).waitFor()
        assert(!await page.isVisible('#endTurnBtn'))
        assert(!await page.isVisible('#actionBannerBtn'))
        await page.click('[data-tab=invest]')
        assert(!await page.isVisible('#allocSection'))
        game.game_status = 'ended'
        await page.goto(origin + '/leaderboard.html')
        await page.getByText('Final Results',{exact:true}).waitFor()
        await page.getByText('Score',{exact:true}).waitFor()
        await page.getByText('Team 1',{exact:true}).waitFor()
        game.game_status = 'waiting'
        await page.getByRole('heading',{name:'Leaderboard',exact:true}).waitFor({timeout:12000})
        await page.getByText('No players yet.').waitFor()
        assert.equal(await page.locator('#liveIndicator').isVisible(),false)
        game.game_status = 'active'
        await page.getByText('Live Leaderboard',{exact:true}).waitFor({timeout:12000})
        assert.equal(await page.locator('#liveIndicator').isVisible(),true)
        assert.deepEqual(errors,[])
        console.log('PASS admin recovery, attendance, Month 7 decision and leaderboard reset')
    } finally {
        await browser.close()
    }
}
check().catch(err => {console.error(err); process.exitCode = 1})

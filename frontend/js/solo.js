// The URL identifies the screen only. The private resume key stays in this browser.
window.solo = (() => {
    const key = 'mm.solo.game';
    const active = new URLSearchParams(location.search).get('mode') === 'solo';
    let token;
    let revision = 0;

    let paused = false;
    const descriptions = {
        open: 'Play at your pace. Resume in this browser while its site data is saved.',
        finish: 'Only games already in progress can continue.',
        paused: 'Solo play is paused. Saved games will be here when play resumes.'
    };
    const url = name => name + '.html?mode=solo';
    const headers = () => ({
        Authorization: 'Solo ' + token,
        'X-Solo-Revision': String(revision),
        'Content-Type': 'application/json'
    });
    const saved = () => localStorage.getItem(key);
    function create() {
        token = Array.from(crypto.getRandomValues(new Uint8Array(32)),
            n => n.toString(16).padStart(2, '0')).join('');
        localStorage.setItem(key, token);
    }
    async function access() {
        const res = await fetch(API_BASE_URL + '/solo/access', {cache:'no-store'});
        if (!res.ok) throw new Error('Cannot check solo play.');
        const {mode} = await res.json();
        if (!Object.hasOwn(descriptions, mode)) throw new Error('Invalid mode');
        return mode;
    }
    function state(mode) {
        const intro = document.getElementById('soloIntro');
        if (document.getElementById('soloResults')?.hidden === false) return;
        const content = document.getElementById('mainContent') || document.querySelector('.allocation-grid');
        const opening = !!document.querySelector('.allocation-grid');
        const wasPaused = paused;
        paused = mode === 'paused' || (opening && mode === 'finish');
        if (content) content.inert = paused || (opening && content.dataset.ready !== 'yes');
        if (paused && !wasPaused) window.scrollTo({top:0,behavior:'instant'});
        if (intro) {
            intro.hidden = !paused && !opening;
            intro.textContent = paused ? descriptions[mode] :
                (opening ? 'Solo play · Confirm your budget to start Month 2 automatically.' :
                 'Solo play · Complete each month at your own pace. Progress is saved for this browser.');
        }
        if (wasPaused && !paused && !opening && revision && typeof loadDashboard === 'function') loadDashboard();
    }
    async function initialize() {
        token = saved();
        if (!token) { location.replace('/'); return false; }
        const exit = document.getElementById('logoutBtn');
        if (exit) exit.textContent = 'Save & exit';
        const standings = document.getElementById('eventBoard');
        if (standings) standings.style.display = 'none';
        const update = async () => {
            try { state(await access()); }
            catch { state('paused'); }
        };
        await update();
        const poll = async () => {
            if (!document.hidden) await update();
            setTimeout(poll, 5000);
        };
        setTimeout(poll, 5000);
        return true;
    }
    async function send(endpoint, options={}) {
        const res = await fetch(API_BASE_URL + '/solo/' + endpoint,
            {...options, headers: options.headers || headers(), cache:'no-store'});
        if (options.method === 'POST') {
            const data = await res.clone().json();
            if (res.ok && data.revision) revision = data.revision;
            if (data.mode) state(data.mode);
            if (res.status === 409 && typeof loadDashboard === 'function') loadDashboard();
        }
        return res;
    }
    function render(data) {
        revision = data.revision;
        state(data.game.solo_mode);
        const button = document.getElementById('endTurnBtn');
        const m = data.player.month;
        button.textContent = m === 12 ? 'Finish & see my score' : 'Complete Month ' + m + ' → Month ' + (m+1);
        if (data.game.game_status !== 'ended') return false;
        const summary = document.getElementById('soloResults');
        document.getElementById('mainContent').hidden = true;
        document.getElementById('soloIntro').hidden = true;
        document.getElementById('monthBadge').textContent = 'Month 12';
        summary.hidden = false;
        document.getElementById('soloWorth').textContent = formatINR(data.player.net_worth);
        document.getElementById('soloScore').textContent = Number(data.player.financial_health_score).toFixed(1) + ' / 100';
        return true;
    }
    async function home() {
        const button = document.getElementById('soloStart');
        const hint = document.getElementById('soloHint');
        if (!button) return;
        let busy = false;
        async function check() {
            if (busy) return;
            busy = true;
            try {
                const mode = await access();
                token = saved();
                if (token) {
                    const res = await send('game-status');
                    if (!res.ok) throw new Error('Resume failed');
                    const {game} = await res.json();
                    if (!game) { token = null; delete button.dataset.month; }
                    else {
                        button.dataset.ended = String(game.game_status === 'ended');
                        button.dataset.month = game.current_month;
                    }
                }
                if (!token) delete button.dataset.month;
                const ended = token && button.dataset.ended === 'true';
                hint.textContent = ended ? 'You finished all 12 months. Your results are saved here.' :
                    token && mode !== 'paused' ? 'Resume here. Clearing browser data loses this game.' : descriptions[mode];
                button.textContent = ended ? 'View my results' : token ? 'Resume Month ' + button.dataset.month : 'Play solo';
                button.disabled = !ended && (mode === 'paused' || (!token && mode !== 'open'));
                button.onclick = () => {
                    if (!token) create();
                    location.href = url(button.dataset.month ? 'dashboard' : 'allocation');
                };
                const replay = document.getElementById('soloReplay');
                replay.hidden = !(ended && mode === 'open');
                replay.onclick = () => {
                    if (!confirm('Start a new game? This replaces the saved result on this browser.')) return;
                    create();
                    location.href = url('allocation');
                };
            } catch {
                hint.textContent = 'Solo play is unavailable. Checking again shortly.';
                button.disabled = true;
            } finally {
                busy = false;
            }
        }
        await check();
        setInterval(() => { if (!document.hidden) check(); }, 10000);
    }
    document.addEventListener('DOMContentLoaded', home);
    return { active, initialize, headers, url, send, render, access, get paused() {return paused;} };
})();

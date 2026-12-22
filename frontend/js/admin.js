// ============================================================================
// ADMIN PANEL — Game control, event management, leaderboard
// ============================================================================

// Treat player names and other submitted values as untrusted text.
function escapeHtml(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, (c) => (
        { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
    ));
}

function showToast(message, type = 'info') {
    let container = document.getElementById('toastContainer');
    const toast = document.createElement('div');
    toast.className = `toast-glass toast-${type}`;
    const icons = { error: 'fa-circle-xmark', success: 'fa-circle-check', info: 'fa-circle-info' };
    toast.innerHTML = `<i class="fa-solid ${icons[type] || icons.info}"></i><span>${escapeHtml(message)}</span>`;
    container.appendChild(toast);
    setTimeout(() => {
        toast.style.opacity = '0';
        toast.style.transform = 'translateX(100px)';
        toast.style.transition = 'all 0.3s ease';
        setTimeout(() => toast.remove(), 300);
    }, 5000);
}

function showSystemLog(msg, type = 'success') {
    const el = document.getElementById('systemLog');
    const text = document.getElementById('systemLogText');
    el.className = `alert-glass alert-${type} mb-section animate-slide-down`;
    text.innerText = msg;
    el.style.display = 'flex';
    setTimeout(() => { el.style.display = 'none'; }, 6000);
}

function formatINR(val) {
    return `₹${Math.floor(val || 0).toLocaleString('en-IN')}`;
}

// ============================================================================
// ADMIN AUTH — every privileged call carries the admin's Supabase session token.
// The backend checks the server-only public.admins table. No session, or a
// session that isn't an admin, bounces the user to the admin login page.
// ============================================================================
function goToAdminLogin() {
    window.location.href = '/admin-login.html';
}

// Drop-in replacement for fetch() on protected admin endpoints.
// On a 401, silently refreshes the session and retries ONCE before bouncing
// to login — an expired access token mid-event never kicks the admin out.
async function adminFetch(url, options = {}, _retried = false) {
    const { data: { session } } = await window.supabase.auth.getSession();
    if (!session) { goToAdminLogin(); throw new Error('Not signed in'); }
    const headers = Object.assign({}, options.headers || {}, {
        'Authorization': 'Bearer ' + session.access_token
    });
    const res = await fetch(url, Object.assign({}, options, { headers }));
    if (res.status === 401) {
        if (!_retried) {
            const { data, error } = await window.supabase.auth.refreshSession();
            if (!error && data?.session) return adminFetch(url, options, true);
        }
        if (typeof showToast === 'function') showToast('Not authorized as admin. Redirecting to login…', 'error');
        setTimeout(goToAdminLogin, 1200);
    }
    return res;
}

document.addEventListener('DOMContentLoaded', () => {
    let currentServerMonth = null;
    let currentStatus = null;

    // ── Page gate: must be a signed-in admin (adminFetch redirects otherwise) ──
    adminFetch(`${API_BASE_URL}/admin/me`).catch(() => {});

    // ── Logout ──
    const logoutBtn = document.getElementById('logoutBtn');
    if (logoutBtn) logoutBtn.addEventListener('click', async () => {
        await window.supabase.auth.signOut();
        goToAdminLogin();
    });

    // ── Players: load + render editable table ──
    async function loadPlayers() {
        const box = document.getElementById('playersContainer');
        try {
            const res = await adminFetch(`${API_BASE_URL}/admin/players`);
            if (!res || !res.ok) return;
            const data = await res.json();
            const players = data.players || [];
            box.innerHTML = players.length
                ? renderPlayersTable(players, data.game)
                : '<p style="color:var(--text-muted); font-size:0.85rem; padding:1rem;">No players have joined yet.</p>';
        } catch (e) {
            box.innerHTML = '<p style="color:var(--accent-rose); font-size:0.85rem; padding:1rem;">Failed to load players.</p>';
        }
    }
    window._reloadPlayers = loadPlayers;   // let the global save/reset refresh the list
    document.getElementById('refreshPlayersBtn').addEventListener('click', loadPlayers);
    loadPlayers();

    // ── Poll game status ──
    let statusPending = false;
    let statusQueued = false;
    async function tickStatus() {
        if (statusPending) {
            statusQueued = true;
            return;
        }
        statusPending = true;
        try {
            const res = await fetch(`${API_BASE_URL}/game-status?watch=1`, {signal: AbortSignal.timeout(30000)});
            if (res.ok) {
                const status = await res.json();
                const data = status.game || status;
                const badge = data.game_status === 'active'
                    ? `<span style="color: var(--accent-emerald);">● ACTIVE</span>`
                    : data.game_status === 'ended'
                        ? '<span style="color: var(--accent-rose);">■ ENDED</span>'
                        : data.game_status === 'processing'
                            ? '<span>Processing…</span>'
                            : '<span style="color: var(--accent-amber);">◌ WAITING</span>';
                document.getElementById('gameStatusLabel').innerHTML =
                    `${badge} — Month ${data.current_month} of 12`;
                if (currentServerMonth !== data.current_month || currentStatus !== data.game_status) {
                    const firstPoll = currentServerMonth === null;
                    currentServerMonth = data.current_month;
                    currentStatus = data.game_status;
                    const next = currentStatus === 'active' ? currentServerMonth + 1 : 2;
                    for (const id of ['evMonth', 'mktMonth']) {
                        const field = document.getElementById(id);
                        field.min = next;
                        if (Number(field.value) < next) field.value = next <= 12 ? next : '';
                    }
                    document.getElementById('eventForm').querySelector('button[type=submit]').disabled = next > 12;
                    document.getElementById('mktSave').disabled = next > 12;
                    if (!firstPoll) {
                        loadPlayers();
                        window._reloadRoster?.();
                        loadMarket();
                    }
                    loadEvents();
                }
            }
        } catch (e) { console.error('Status poll failed', e); }
        finally {
            statusPending = false;
            if (statusQueued) {
                statusQueued = false;
                tickStatus();
            }
        }
    }

    setInterval(() => { if (!statusPending) tickStatus(); }, 3000);
    tickStatus();

    // ── Start Game ──
    document.getElementById('startBtn').addEventListener('click', async () => {
        if (!confirm('Start/restart the game? This will clear all hosted player progress!')) return;
        try {
            const res = await adminFetch(`${API_BASE_URL}/start-game`, { method: 'POST' });
            const data = await res.json();
            showSystemLog(data.message || data.error, res.ok ? 'success' : 'danger');
            showToast(res.ok ? 'Game started!' : 'Failed', res.ok ? 'success' : 'error');
            tickStatus();
            await Promise.all([loadLeaderboard(), loadPlayers(), window._reloadRoster?.(), loadEvents()]);
        } catch (e) {
            showToast('Error starting game', 'error');
        }
    });

    // ── Next Month ──
    document.getElementById('nextBtn').addEventListener('click', async () => {
        const btn = document.getElementById('nextBtn');
        btn.disabled = true;
        btn.innerHTML = '<div class="spinner-glass" style="width:16px;height:16px;border-width:2px;margin:0 auto;"></div>';

        try {
            const res = await adminFetch(`${API_BASE_URL}/next-month`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ expected_month: currentServerMonth })
            });
            const data = await res.json();

            if (res.ok) {
                showSystemLog(data.message, 'success');
                showToast(`Month processed! ${data.events_triggered || 0} events triggered.`, 'success');

                // Show event details
                if (data.event_details && data.event_details.length > 0) {
                    const box = document.getElementById('eventResults');
                    box.innerHTML = `<strong style="color: var(--accent-primary);">📊 Events this round:</strong>\n` +
                        data.event_details.map(e =>
                            `  [${escapeHtml(e.category || 'event')}] ${escapeHtml(e.event)} (value: ${e.value})`
                        ).join('\n');
                    box.style.display = 'block';
                }
            } else {
                showSystemLog(data.error || 'Failed to advance month', 'danger');
                showToast(data.error || 'Month processing failed', 'error');
            }

            tickStatus();
            await loadLeaderboard();
        } catch (e) {
            showToast('Network error during month processing', 'error');
        } finally {
            btn.disabled = false;
            btn.innerHTML = '<i class="fa-solid fa-forward-step"></i> Next Month';
        }
    });

    // ── End Game ──
    document.getElementById('endBtn').addEventListener('click', async () => {
        if (!confirm('End the game now? This will show the final leaderboard to all players.')) return;
        try {
            const res = await adminFetch(`${API_BASE_URL}/end-game`, { method: 'POST' });
            const data = await res.json();
            showSystemLog(data.message || data.error, res.ok ? 'success' : 'danger');
            tickStatus();
        } catch (e) {
            showToast('Error ending game', 'error');
        }
    });

    // ── Load Events List ──
    async function loadEvents() {
        try {
            const res = await adminFetch(API_BASE_URL + '/admin/events');
            if (!res.ok) throw new Error('Events unavailable');
            const data = await res.json();
            const list = document.getElementById('eventList');
            if (!data || data.length === 0) {
                list.innerHTML = '<p style="color: var(--text-muted); font-size: 0.85rem;">No events added yet.</p>';
                return;
            }
            list.innerHTML = data.map(ev => `
                <div class="event-chip">
                    <span style="color: var(--text-secondary);">
                        <strong style="color: var(--text-primary);">M${ev.month}</strong>
                        ${escapeHtml(ev.event_name)}
                        <span style="color: var(--text-muted);">(${ev.event_type} / ${escapeHtml(ev.impact_target)}: ${ev.value})</span>
                    </span>
                    ${currentStatus === 'active' && ev.month <= currentServerMonth
                        ? '<span>Released</span>'
                        : `<button aria-label="Delete event" onclick="delEvent(${ev.id})" class="btn-ghost">Delete</button>`}
                </div>
            `).join('');
        } catch (e) { console.error('Events load failed', e); }
    }

    // ── Load Leaderboard ──
    async function loadLeaderboard() {
        const tbody = document.getElementById('leaderboardTbody');
        try {
            const res = await fetch(`${API_BASE_URL}/leaderboard`);
            const data = await res.json();

            if (!data || data.length === 0) {
                tbody.innerHTML = '<p style="color: var(--text-muted); font-size: 0.85rem; padding: 1rem;">No players yet.</p>';
                return;
            }

            const trophies = ['🏆', '🥈', '🥉'];
            tbody.innerHTML = data.map((row, idx) => {
                const name = escapeHtml(row.users?.name || 'Anonymous');
                const trophy = idx < 3 ? trophies[idx] + ' ' : '';
                return `
                    <div class="lb-row">
                        <span style="color: var(--text-muted); font-family: var(--font-mono); font-size:0.85rem;">${idx + 1}</span>
                        <span style="font-weight: 600;">${trophy}${name}</span>
                        <span style="color: var(--accent-emerald); font-family: var(--font-mono); font-size: 0.9rem;">${Number(row.financial_health_score).toFixed(1)} pts · ${formatINR(row.net_worth)}</span>
                    </div>
                `;
            }).join('');
        } catch (e) {
            tbody.innerHTML = '<p style="color: var(--accent-rose); font-size: 0.85rem; padding: 1rem;">Error loading standings.</p>';
        }
    }

    // ── Event Form Submit ──
    document.getElementById('eventForm').addEventListener('submit', async (e) => {
        e.preventDefault();
        const payload = {
            month: parseInt(document.getElementById('evMonth').value),
            event_name: document.getElementById('evName').value,
            event_type: document.getElementById('evType').value,
            category: document.getElementById('evCategory').value,
            impact_target: document.getElementById('evImpact').value,
            value: parseFloat(document.getElementById('evValue').value),
            description: document.getElementById('evDesc').value
        };

        const res = await adminFetch(`${API_BASE_URL}/event`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });

        if (res.ok) {
            showToast(`Event added for Month ${payload.month}`, 'success');
            e.target.reset();
            await loadEvents();
        } else {
            showToast((await res.json()).error || 'Failed to add event', 'error');
        }
    });

    window.delEvent = async function(id) {
        const res = await adminFetch(API_BASE_URL + '/event/' + id, { method: 'DELETE' });
        if (!res.ok) return showToast((await res.json()).error, 'error');
        await loadEvents();
    };

    document.getElementById('refreshLeaderboardBtn').addEventListener('click', loadLeaderboard);

    window._reloadLeaderboard = loadLeaderboard;
    loadLeaderboard();
});


// ============================================================================
// PLAYERS — editable table + save/reset (all via the admin-gated backend)
// ============================================================================
function renderPlayersTable(players, game) {
    const num = (v) => (v == null ? 0 : v);
    const field = (key, uid, val) =>
        `<input class="input-glass" style="padding:0.3rem 0.4rem; font-size:0.8rem; width:92px;" type="number" id="${key}_${uid}" value="${num(val)}">`;

    const row = (p) => {
        const uid = p.user_id;
        const name = (p.users && p.users.name) || 'Player';
        const email = (p.users && p.users.email) || '';
        const original = {month: p.month};
        for (const key of ['cash','stocks','gold','emergency_fund','loans']) original[key] = Number(p[key]);
        const canReset = game.game_status === 'active' && game.current_month === 1;
        return `
        <tr style="border-bottom:1px solid rgba(59,130,246,0.10);">
            <td style="padding:0.5rem; min-width:150px;">
                <div style="font-weight:600; font-size:0.85rem;">${escapeHtml(name)}</div>
                <div style="color:var(--text-muted); font-size:0.72rem;">${escapeHtml(email)}</div>
            </td>
            <td style="padding:0.5rem; text-align:center; font-size:0.8rem;">M${num(p.month)}</td>
            <td style="padding:0.4rem;">${field('cash', uid, p.cash)}</td>
            <td style="padding:0.4rem;">${field('stocks', uid, p.stocks)}</td>
            <td style="padding:0.4rem;">${field('gold', uid, p.gold)}</td>
            <td style="padding:0.4rem;">${field('emergency_fund', uid, p.emergency_fund)}</td>
            <td style="padding:0.4rem;">${field('loans', uid, p.loans)}</td>
            <td>${escapeHtml(p.spouse_archetype || 'Undecided')}</td>
            <td>${p.status === 'waiting' ? 'Locked' : 'Playing'}</td>
            <td style="padding:0.5rem; text-align:right; color:var(--accent-emerald); font-family:var(--font-mono); font-size:0.82rem;">${formatINR(p.net_worth)}</td>
            <td style="padding:0.4rem; white-space:nowrap;">
                <button class="btn-glow" data-original='${JSON.stringify(original)}' onclick="savePlayer('${uid}', this)" ${game.game_status !== 'active' ? 'disabled' : ''}>Save</button>
                ${canReset ? `<button class="btn-glow-danger" onclick="resetPlayer('${uid}')">Reset</button>` : ''}
            </td>
        </tr>`;
    };

    return `
    <table style="width:100%; border-collapse:collapse; font-size:0.8rem;">
        <thead>
            <tr style="color:var(--text-muted); font-size:0.72rem; text-transform:uppercase; letter-spacing:0.05em;">
                <th style="text-align:left; padding:0.5rem;">Player</th>
                <th style="padding:0.5rem;">Month</th>
                <th style="padding:0.5rem;">Cash</th>
                <th style="padding:0.5rem;">Stocks</th>
                <th style="padding:0.5rem;">Gold</th>
                <th style="padding:0.5rem;">Emerg.</th>
                <th style="padding:0.5rem;">Loans</th>
                <th style="padding:0.5rem;">Spouse</th>
                <th style="padding:0.5rem;">Status</th>
                <th style="padding:0.5rem; text-align:right;">Net Worth</th>
                <th style="padding:0.5rem;">Actions</th>
            </tr>
        </thead>
        <tbody>${players.map(row).join('')}</tbody>
    </table>`;
}

window.savePlayer = async function (uid, button) {
    const val = (k) => { const el = document.getElementById(`${k}_${uid}`); return el ? el.value : undefined; };
    const payload = {
        user_id: uid,
        cash: val('cash'), stocks: val('stocks'), gold: val('gold'),
        emergency_fund: val('emergency_fund'), loans: val('loans'),
        original: JSON.parse(button.dataset.original)
    };
    const res = await adminFetch(`${API_BASE_URL}/admin/update-player`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload)
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok) { showToast('Player updated', 'success'); window._reloadPlayers?.(); window._reloadLeaderboard?.(); }
    else showToast(data.error || 'Update failed', 'error');
};

window.resetPlayer = async function (uid, name) {
    if (!confirm(`Reset ${name || 'this player'}? This wipes their game data and lets them allocate again.`)) return;
    const res = await adminFetch(`${API_BASE_URL}/admin/reset-player`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ user_id: uid })
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok) { showToast('Player reset', 'success'); window._reloadPlayers?.(); window._reloadRoster?.(); window._reloadLeaderboard?.(); }
    else showToast(data.error || 'Reset failed', 'error');
};


// Create a player login (username + password). Backend makes the auth user via
// the service_role admin API; the player then logs in from the landing page.
document.addEventListener('DOMContentLoaded', () => {
    const form = document.getElementById('createPlayerForm');
    if (!form) return;
    form.addEventListener('submit', async (e) => {
        e.preventDefault();
        const username = (document.getElementById('cpUsername').value || '').trim().toLowerCase();
        const password = document.getElementById('cpPassword').value || '';
        const name = (document.getElementById('cpName').value || '').trim();
        if (!username || password.length < 6) {
            showToast('Enter a username and a password of at least 6 characters.', 'error');
            return;
        }
        const btn = form.querySelector('button[type="submit"]');
        if (btn) btn.disabled = true;
        try {
            const res = await adminFetch(`${API_BASE_URL}/admin/create-player`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ username, password, name })
            });
            const data = await res.json().catch(() => ({}));
            if (res.ok) {
                showToast(data.message || 'Player created', 'success');
                form.reset();
                if (window._reloadPlayers) window._reloadPlayers();
                if (window._reloadRoster) window._reloadRoster();
            } else {
                showToast(data.error || 'Create failed', 'error');
            }
        } catch (err) {
            showToast(err.message || 'Create failed', 'error');
        } finally {
            if (btn) btn.disabled = false;
        }
    });
});

// Player roster - every provisioned login and whether they have started playing.
document.addEventListener('DOMContentLoaded', () => {
    const box = document.getElementById('rosterContainer');
    if (!box) return;
    async function loadRoster() {
        try {
            const res = await adminFetch(`${API_BASE_URL}/admin/roster`);
            if (!res || !res.ok) return;
            const data = await res.json();
            const roster = data.roster || [];
            if (!roster.length) {
                box.innerHTML = '<p style="color:var(--text-muted); font-size:0.85rem; padding:1rem;">No players created yet. Use Create Player above.</p>';
                return;
            }
            const rows = roster.map(p => {
                const badge = p.played
                    ? '<span style="color:var(--accent-emerald);">&#9679; Playing</span>'
                    : p.absent ? '<span style="color:var(--text-muted);">Absent this game</span>'
                    : '<span style="color:var(--accent-amber);">&#9676; Waiting</span>';
                return `<tr>
                    <td style="padding:0.5rem; font-weight:600;">${escapeHtml(p.username)}</td>
                    <td style="padding:0.5rem;">${escapeHtml(p.name)}</td>
                    <td style="padding:0.5rem;">${badge}</td>
                    <td>${data.can_mark && !p.played ? `<button class="btn-ghost" data-player="${p.user_id}" data-absent="${!p.absent}">${p.absent ? 'Restore' : 'Mark absent'}</button>` : ''}</td>
                </tr>`;
            }).join('');
            box.innerHTML = `<table style="width:100%; border-collapse:collapse; font-size:0.82rem;">
                <thead><tr style="color:var(--text-muted); font-size:0.72rem; text-transform:uppercase; letter-spacing:0.05em;">
                    <th style="text-align:left; padding:0.5rem;">Username</th>
                    <th style="text-align:left; padding:0.5rem;">Name</th>
                    <th style="text-align:left; padding:0.5rem;">Status</th>
                    <th style="text-align:left; padding:0.5rem;">Attendance</th>
                </tr></thead><tbody>${rows}</tbody></table>`;
        } catch (e) {
            box.innerHTML = '<p style="color:var(--accent-rose); font-size:0.85rem; padding:1rem;">Failed to load roster.</p>';
        }
    }
    box.addEventListener('click', async event => {
        const button = event.target.closest('button[data-player]');
        if (!button) return;
        button.disabled = true;
        try {
            const res = await adminFetch(API_BASE_URL + '/admin/attendance', {
                method: 'POST', headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({user_id: button.dataset.player, absent: button.dataset.absent === 'true'})
            });
            const result = await res.json();
            showToast(result.message || result.error, res.ok ? 'success' : 'error');
            await loadRoster();
        } catch {
            showToast('Refresh the roster to check attendance.', 'error');
        } finally {
            button.disabled = false;
        }
    });
    window._reloadRoster = loadRoster;
    const btn = document.getElementById('refreshRosterBtn');
    if (btn) btn.addEventListener('click', loadRoster);
    loadRoster();
});


// Game Controls - toggle the automatic layer (auto events / auto market).
// Both OFF = full manual admin control (the default). Reads current state from
// /game-status and writes changes to /admin/settings.
document.addEventListener('DOMContentLoaded', () => {
    const evEl = document.getElementById('toggleAutoEvents');
    const mkEl = document.getElementById('toggleAutoMarket');
    const hint = document.getElementById('settingsHint');
    if (!evEl || !mkEl) return;

    function renderHint() {
        if (!hint) return;
        const manual = !evEl.checked && !mkEl.checked;
        hint.innerText = manual
            ? 'Full manual control: only the events YOU add fire, and markets move only when you set them.'
            : `Automatic: random events ${evEl.checked ? 'ON' : 'off'}, market ${mkEl.checked ? 'ON' : 'off'}.`;
    }
    async function loadSettings() {
        try {
            const res = await fetch(`${API_BASE_URL}/game-status`);
            if (!res.ok) return;
            const g = await res.json();
            evEl.checked = !!g.auto_events;
            mkEl.checked = !!g.auto_market;
            renderHint();
        } catch (e) { /* ignore */ }
    }
    async function save(field, value) {
        try {
            const res = await adminFetch(`${API_BASE_URL}/admin/settings`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ [field]: value })
            });
            const data = await res.json().catch(() => ({}));
            if (res.ok) { showToast('Setting saved', 'success'); renderHint(); }
            else { showToast(data.error || 'Save failed', 'error'); loadSettings(); }
        } catch (err) { showToast('Save failed', 'error'); loadSettings(); }
    }
    evEl.addEventListener('change', () => save('auto_events', evEl.checked));
    mkEl.addEventListener('change', () => save('auto_market', mkEl.checked));
    loadSettings();
});


// ============================================================================
// MARKET SCENARIO EDITOR
// One authored row per month drives stocks AND gold together, plus the reason
// players are shown. Replaces the old model where the two moved independently
// from unrelated RNG ranges and no cause was ever surfaced.
// ============================================================================

async function loadMarket() {
    const presetWrap = document.getElementById('marketPresets');
    const pathWrap = document.getElementById('marketPath');
    if (!presetWrap) return;

    try {
        const res = await adminFetch(`${API_BASE_URL}/admin/market`);
        const d = await res.json();
        if (!res.ok) { presetWrap.innerHTML = `<span style="color:var(--accent-rose);">${escapeHtml(d.error)}</span>`; return; }

        presetWrap.innerHTML = (d.presets || []).map(p =>
            `<button class="btn-ghost" style="font-size:0.72rem; padding:0.3rem 0.6rem;"
                     data-preset='${JSON.stringify(p).replace(/'/g, "&apos;")}'>${p.name}</button>`
        ).join('');

        presetWrap.querySelectorAll('button').forEach(b => {
            b.addEventListener('click', () => {
                const p = JSON.parse(b.getAttribute('data-preset').replace(/&apos;/g, "'"));
                document.getElementById('mktName').value = p.name;
                document.getElementById('mktReason').value = p.reason;
                document.getElementById('mktStock').value = (p.stock_pct * 100).toFixed(1);
                document.getElementById('mktGold').value = (p.gold_pct * 100).toFixed(1);
            });
        });
    } catch (e) {
        presetWrap.innerHTML = '<span style="color:var(--accent-rose);">Failed to load presets.</span>';
    }

    // Resolved path — shows exactly what each month will do, authored or auto.
    try {
        const res = await adminFetch(`${API_BASE_URL}/admin/market/preview`);
        const d = await res.json();
        if (!res.ok) return;
        pathWrap.innerHTML = (d.path || []).map(m => {
            const col = v => v > 0.0005 ? 'var(--accent-emerald)' : v < -0.0005 ? 'var(--accent-rose)' : 'var(--text-muted)';
            const fmt = v => `${v >= 0 ? '+' : ''}${(v * 100).toFixed(1)}%`;
            const tag = m.source === 'admin'
                ? '<span style="color:var(--accent-primary);">authored</span>'
                : m.source === 'flat' ? '<span style="color:var(--text-muted);">flat</span>'
                : '<span style="color:var(--text-muted);">auto</span>';
            const del = m.source === 'admin' && m.month >= Number(document.getElementById('mktMonth').min)
                ? `<button class="btn-ghost" style="font-size:0.65rem; padding:0.1rem 0.4rem;" onclick="delMarket(${m.month})">clear</button>`
                : '';
            return `<div style="display:flex; gap:0.6rem; align-items:center; padding:0.25rem 0; border-bottom:1px solid rgba(59,130,246,0.08);">
                <span style="width:34px; color:var(--text-muted);">M${m.month}</span>
                <span style="flex:1; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">${escapeHtml(m.name)}</span>
                <span style="width:58px; text-align:right; color:${col(m.stock_pct)};">${fmt(m.stock_pct)}</span>
                <span style="width:58px; text-align:right; color:${col(m.gold_pct)};">${fmt(m.gold_pct)}</span>
                <span style="width:60px; font-size:0.7rem;">${tag}</span>${del}
            </div>`;
        }).join('');
    } catch (e) { /* preview is non-critical */ }
}

window.delMarket = async function (month) {
    if (!confirm(`Clear the authored scenario for Month ${month}? It will fall back to auto.`)) return;
    const res = await adminFetch(`${API_BASE_URL}/admin/market/${month}`, { method: 'DELETE' });
    const d = await res.json();
    alert(d.message || d.error);
    loadMarket();
};

document.addEventListener('DOMContentLoaded', () => {
    const btn = document.getElementById('mktSave');
    if (!btn) return;
    loadMarket();

    btn.addEventListener('click', async () => {
        const payload = {
            month: parseInt(document.getElementById('mktMonth').value, 10),
            name: document.getElementById('mktName').value.trim(),
            reason: document.getElementById('mktReason').value.trim(),
            // UI collects whole percent; the API stores fractions.
            stock_pct: (parseFloat(document.getElementById('mktStock').value) || 0) / 100,
            gold_pct: (parseFloat(document.getElementById('mktGold').value) || 0) / 100
        };
        btn.disabled = true;
        try {
            const res = await adminFetch(`${API_BASE_URL}/admin/market`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });
            const d = await res.json();
            alert(d.message || d.error);
            if (res.ok) loadMarket();
        } catch (e) {
            alert('Failed to save scenario.');
        }
        btn.disabled = false;
    });
});


// ============================================================================
// REAL-WORLD NEWS PICKER
// Curated historical events. Selecting one fills the scenario form with the real
// headline, the real context, and the impact that actually occurred.
// ============================================================================

let NEWS_CACHE = [];

async function loadNews() {
    const picker = document.getElementById('newsPicker');
    if (!picker) return;
    try {
        const res = await adminFetch(`${API_BASE_URL}/admin/news`);
        const d = await res.json();
        if (!res.ok) return;
        NEWS_CACHE = d.events || [];

        const byCat = d.by_category || {};
        picker.innerHTML = '<option value="">— choose a real event —</option>' +
            Object.keys(byCat).sort().map(cat =>
                `<optgroup label="${cat.toUpperCase()}">` +
                byCat[cat].map(e =>
                    `<option value="${e.key}">${e.date} — ${e.headline}</option>`
                ).join('') + '</optgroup>'
            ).join('');
    } catch (e) { /* picker is optional */ }
}

document.addEventListener('DOMContentLoaded', () => {
    const picker = document.getElementById('newsPicker');
    if (!picker) return;
    loadNews();

    picker.addEventListener('change', () => {
        const ev = NEWS_CACHE.find(e => e.key === picker.value);
        const detail = document.getElementById('newsDetail');
        if (!ev) { detail.innerHTML = ''; return; }

        document.getElementById('mktName').value = `${ev.headline} (${ev.date})`;
        document.getElementById('mktReason').value =
            `${ev.context}\n\nWhat actually happened: ${ev.real_note}`;
        document.getElementById('mktStock').value = (ev.stock_pct * 100).toFixed(1);
        document.getElementById('mktGold').value = (ev.gold_pct * 100).toFixed(1);

        const col = v => v >= 0 ? 'var(--accent-emerald)' : 'var(--accent-rose)';
        const fmt = v => `${v >= 0 ? '+' : ''}${(v * 100).toFixed(1)}%`;
        detail.innerHTML =
            `<div style="padding:0.6rem 0.75rem; border-radius:8px; background:rgba(59,130,246,0.07);">
                <div style="margin-bottom:0.35rem;">
                    Stocks <strong style="color:${col(ev.stock_pct)}">${fmt(ev.stock_pct)}</strong> ·
                    Gold <strong style="color:${col(ev.gold_pct)}">${fmt(ev.gold_pct)}</strong>
                </div>
                <div style="margin-bottom:0.35rem;"><em>${ev.real_note}</em></div>
                <div style="color:var(--accent-primary);">Lesson: ${ev.lesson}</div>
            </div>`;
    });
});


// ── ADMIN TABS ──
document.addEventListener('DOMContentLoaded', () => {
    const bar = document.getElementById('adminTabBar');
    if (!bar) return;
    bar.querySelectorAll('.tab-btn').forEach(btn => {
        btn.addEventListener('click', () => {
            bar.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
            document.querySelectorAll('.tab-panel').forEach(pn => pn.classList.remove('active'));
            btn.classList.add('active');
            const panel = document.getElementById('tab-' + btn.dataset.tab);
            if (panel) panel.classList.add('active');
        });
    });
});

// Independent of the hosted competition and its automatic market settings.
document.addEventListener('DOMContentLoaded', async () => {
    const choices = document.getElementById('guestModes');
    const save = document.getElementById('guestApply');
    const status = document.getElementById('guestState');
    const labels = {open:'Open', finish:'Finish current games only', paused:'Paused'};
    let current;
    function show(mode) {
        current = mode;
        choices.querySelector('input[value="' + mode + '"]').checked = true;
        status.textContent = 'Guest access · ' + labels[mode];
        choices.disabled = false;
        save.disabled = true;
    }
    choices.onchange = () => {
        save.disabled = choices.querySelector(':checked').value === current;
    };
    save.onclick = async () => {
        const mode = choices.querySelector(':checked').value;
        choices.disabled = save.disabled = true;
        status.textContent = 'Saving…';
        try {
            const response = await adminFetch(API_BASE_URL + '/admin/solo', {
                method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({mode})
            });
            if (!response.ok) throw new Error();
            show((await response.json()).mode);
        } catch {
            status.textContent = 'Could not confirm the setting. Reload to check.';
        }
    };
    try { show(await window.solo.access()); }
    catch { status.textContent = 'Guest controls unavailable. Reload to check.'; }
});

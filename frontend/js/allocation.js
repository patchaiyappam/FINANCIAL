// ============================================================================
// ALLOCATION PAGE — Month 1 Budget Distribution
// ============================================================================

let isCity = true;
let hasBike = false;

document.addEventListener('DOMContentLoaded', async () => {
    // ── Auth Check ──
    const waitForSession = async () => {
        let retries = 5;
        while (retries--) {
            const { data: { session } } = await window.supabase.auth.getSession();
            if (session) return session;
            await new Promise(res => setTimeout(res, 500));
        }
        alert("Unauthorized — Please login first.");
        window.location.href = '/';
        return null;
    };

    const guest = window.solo?.active;
    if (guest) {
        if (!await window.solo.initialize()) return;
        document.getElementById('guestBack').hidden = false;
    }
    const session = guest ? {} : await waitForSession();
    if (!session) return;
    let economy;
    try {
        const response = await fetch(`${API_BASE_URL}/case-study`);
        if (!response.ok) throw new Error('Expense data unavailable');
        economy = await response.json();
        for (const [type, costs] of Object.entries(economy.lifestyles)) {
            const id = type === 'city' ? 'radioCity' : 'radioOuter';
            document.querySelector(`#${id} .radio-desc`).textContent =
                `Base monthly living: ₹${costs.total.toLocaleString('en-IN')}`;
        }
    } catch (error) {
        showToast('Cannot load current living costs. Reload before allocating.', 'error');
        document.getElementById('btnSubmit').disabled = true;
        return;
    }

    // ── Check if already allocated ──
    try {
        const res = guest ? await window.solo.send('game-status') : await fetch(`${API_BASE_URL}/dashboard`, {
            headers: { 'Authorization': `Bearer ${session.access_token}` }
        });
        if (res.ok && (!guest || (await res.json()).game)) {
            // Already allocated! Send to dashboard.
            window.location.href = guest ? window.solo.url('dashboard') : 'dashboard.html';
            return;
        }
    } catch (err) {
        console.warn("Initial status check failed", err);
    }

    if (!guest) window.supabase.auth.onAuthStateChange((event, session) => {
        if (event === 'SIGNED_OUT') window.location.href = '/';
    });

    // ── DOM References ──
    const valRent = document.getElementById('valRent');
    const valTransport = document.getElementById('valTransport');
    const valBikeDp = document.getElementById('valBikeDp');
    const bikeDpwContainer = document.getElementById('bikeDpwContainer');
    const inputs = document.querySelectorAll('.user-input');
    const totalText = document.getElementById('totalText');
    const btnSubmit = document.getElementById('btnSubmit');
    const errorMsg = document.getElementById('errorMsg');
    const statusText = document.getElementById('statusText');
    const totalRing = document.getElementById('totalRing');

    // ── Bike Toggle ──
    document.getElementById('bikeStatus').addEventListener('change', (e) => {
        hasBike = e.target.checked;
        bikeDpwContainer.style.display = hasBike ? 'block' : 'none';
        updateFixedExpenses();
        balance();
    });

    function updateFixedExpenses() {
        const costs = economy.lifestyles[isCity ? 'city' : 'outer'];
        valRent.value = costs.rent;
        valTransport.value = costs.transport;

        if (hasBike) {
            valBikeDp.value = 10000;
            // Bike halves transport cost
            valTransport.value = Math.floor(parseInt(valTransport.value) * 0.5);
        } else {
            valBikeDp.value = 0;
        }
    }

    const plan = document.getElementById('openingPlan');
    function setReady(ready) {
        plan.setAttribute?.('data-ready',ready ? 'yes' : 'no');
        plan.inert = !ready || !!(guest && window.solo.paused);
    }
    const misc = document.getElementById('valMisc');
    const budget = economy.initial_budget;
    const money = n => '₹' + n.toLocaleString('en-IN');
    const planned = () => Number(valRent.value) + Number(valTransport.value) +
        Number(valBikeDp.value) + [...inputs].reduce((sum, input) =>
            input === misc ? sum : sum + Number(input.value), 0);

    function balance() {
        misc.value = Math.max(0, budget - planned());
        calculateTotal();
    }

    function calculateTotal() {
        const total = planned() + Number(misc.value);
        const diff = budget - total;
        const invalid = [...inputs].some(input => input.validity?.badInput ||
            !Number.isSafeInteger(Number(input.value)) || Number(input.value) < 0);
        totalText.innerText = money(total);
        const pct = Math.max(0, Math.min(total / budget * 100, 100));
        document.getElementById('totalBar').style.width = pct + '%';
        totalRing.style.setProperty('--pct', pct + '%');
        btnSubmit.disabled = invalid || diff !== 0;
        btnSubmit.textContent = guest ? 'Confirm & start Month 2 →' : 'Lock Month 1 budget';
        document.getElementById('openingCash').innerText = btnSubmit.disabled ? '—' :
            money(Number(misc.value) + Number(valRent.value) + Number(valTransport.value) +
                  Number(document.getElementById('valFood').value) + Number(document.getElementById('valFamily').value));
        errorMsg.style.display = btnSubmit.disabled ? 'block' : 'none';
        errorMsg.innerText = invalid ? 'Use whole rupees, zero or more.' : diff < 0 ?
            'Reduce your plan by ' + money(-diff) : 'Assign another ' + money(diff);
        statusText.innerText = btnSubmit.disabled ? 'Review your budget' : '✓ Every rupee accounted for';
        totalText.className = 'total-amount ' + (btnSubmit.disabled ? 'text-rose' : 'text-emerald');
    }

    document.getElementById('balance').addEventListener('click', balance);
    document.getElementById('allocationForm').addEventListener('submit', event => event.preventDefault());
    inputs.forEach(input => input.addEventListener('input', input === misc ? calculateTotal : balance));

    // ── Submit Allocation ──
    btnSubmit.addEventListener('click', async () => {
        btnSubmit.disabled = true;
        setReady(false);
        btnSubmit.innerHTML = '<div class="spinner-glass" style="width:20px;height:20px;border-width:2px;margin:0 auto;"></div>';

        inputs.forEach(input => { if (!input.value) input.value = 0; });
        const payload = {
            rent: valRent.value,
            transport: valTransport.value,
            lifestyle_type: isCity ? 'city' : 'outer',
            bike_status: hasBike,
            bike_down_payment: valBikeDp.value,
            food: document.getElementById('valFood').value,
            family: document.getElementById('valFamily').value,
            stocks: document.getElementById('valStocks').value,
            gold: document.getElementById('valGold').value,
            emergency_fund: document.getElementById('valEmergency').value,
            bank_fd_3m: document.getElementById('valBankFd').value,
            treasury_bill_6m: document.getElementById('valTreasuryBill').value,
            liquid_fund: document.getElementById('valLiquidFund').value,
            arbitrage_fund: document.getElementById('valArbitrageFund').value,
            gold_etf: document.getElementById('valGoldEtf').value,
            business_venture: document.getElementById('valBusinessVenture').value,
            index_fund: document.getElementById('valIndexFund').value,
            flexi_cap_fund: document.getElementById('valFlexiCap').value,
            balanced_advantage_fund: document.getElementById('valBalancedAdvantage').value,
            ppf: document.getElementById('valPpf').value,
            nps: document.getElementById('valNps').value,
            misc: document.getElementById('valMisc').value
        };

        try {
            const freshSession = guest ? null : (await window.supabase.auth.getSession()).data.session;
            const res = guest ? await window.solo.send('allocate', {method:'POST',body:JSON.stringify(payload)}) :
                await fetch(`${API_BASE_URL}/allocate`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'Authorization': `Bearer ${freshSession.access_token}`
                },
                body: JSON.stringify(payload)
            });

            if (res.ok) {
                window.location.href = guest ? window.solo.url('dashboard') : 'dashboard.html';
            } else {
                const data = await res.json();
                showToast(data.error || 'Allocation failed', 'error');
                calculateTotal();
                setReady(true);
            }
        } catch (err) {
            console.error(err);
            showToast('Failed to connect to server', 'error');
            calculateTotal();
            setReady(true);
        }
    });

    // Initial calc
    window.selectLifestyle = function(type) {
        isCity = type === 'city';
        document.getElementById('radioCity').classList.toggle('selected', isCity);
        document.getElementById('radioOuter').classList.toggle('selected', !isCity);
        document.getElementById('radioCity').setAttribute?.('aria-pressed', String(isCity));
        document.getElementById('radioOuter').setAttribute?.('aria-pressed', String(!isCity));
        updateFixedExpenses();
        balance();
    };
    window.selectLifestyle('city');
    setReady(true);
});

// ── Toast Notification ──
function showToast(message, type = 'info') {
    let container = document.querySelector('.toast-container');
    if (!container) {
        container = document.createElement('div');
        container.className = 'toast-container';
        document.body.appendChild(container);
    }

    const toast = document.createElement('div');
    toast.className = `toast-glass toast-${type}`;
    const icon = type === 'error' ? 'fa-circle-xmark' : type === 'success' ? 'fa-circle-check' : 'fa-circle-info';
    toast.innerHTML = `<i class="fa-solid ${icon}"></i><span></span>`;
    toast.querySelector("span").textContent = message;
    container.appendChild(toast);

    setTimeout(() => {
        toast.style.opacity = '0';
        toast.style.transform = 'translateX(100px)';
        setTimeout(() => toast.remove(), 300);
    }, 4000);
}

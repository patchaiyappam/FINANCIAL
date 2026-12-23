// The dashboard response is the only source of progress. Drafts stay in the form.
const journey = (() => {
    const byId = id => document.getElementById(id);
    const chapters = [
        'First payday', 'The first market move', 'Building a buffer', 'Risk and reward',
        'Room for a wedding?', 'The marriage decision', 'The family function',
        'A fresh balance', 'The long game', 'Three months left', 'The home stretch', 'The final call'
    ];
    let lastStep;

    function jump(tab, id) {
        switchTab(tab);
        const target = byId(id);
        target.tabIndex = -1;
        target.focus({preventScroll:true});
        target.scrollIntoView({block:'start', behavior:'instant'});
    }

    function nextTask(data) {
        const {player:p, game, courtship, negotiation, allocation} = data;
        const month = p.month;
        if (p.status === 'waiting' || game.game_status !== 'active') {
            return {key:'waiting', title:game.game_status === 'paused' ? 'Play paused' : 'Turn locked',
                text:'Your progress is saved. This page updates when play resumes.'};
        }
        if (month === courtship?.marriage_month && !p.spouse_archetype) {
            if (!game.marriage_round_active) return {key:'waiting',title:'Family offers are coming',
                text:'Your organizer needs to open marriage offers before you can continue.'};
            return {key:'family', title:'Marry or stay single?',
                text:'Compare incomes and debts. A wedding costs ' + formatINR(courtship.wedding_cost) + ' now.',
                button:'Meet the candidates', go:() => jump('home','courtshipSection')};
        }
        if (negotiation?.active) return {key:'family', title:'Agree on a family budget',
            text:'Your spouse proposes ' + formatINR(negotiation.proposal.ask) +
                '. Discuss funding, make an offer, decline or postpone.',
            button:'Discuss the budget', go:() => jump('protect','negotiationSection')};
        if (month === 7 && p.spouse_archetype && p.spouse_archetype !== 'single' &&
            game.negotiation_enabled === false) {
            return {key:'waiting',title:'Family discussion on hold',
                text:'Your organizer needs to open the conversation before you can continue.'};
        }
        if (allocation?.required && !allocation.done) {
            return {key:'allocate', title:'How much will you keep in cash?',
                text:'You have ' + formatBalance(allocation.available_cash) +
                    '. Invest part of it or keep it all for expenses. You can confirm once this month.',
                button:'Plan my cash →', go:() => jump('invest','allocSection')};
        }
        return {key:'ready', title:month === 12 ? 'Ready for the finish?' : 'Your decisions are in',
            text:guest ? (month === 12 ? 'Finish to reveal your financial health score.' :
                'Review your balances or move ahead to see what happens next.') :
                'Lock your turn when you’re ready. Your organizer advances the group.'};
    }

    // Optional goals use real balances and never alter score, rewards or access.
    function goal(data) {
        const p = data.player;
        const cost = Number(data.expenses?.current);
        const wedding = Number(data.courtship?.wedding_cost);
        if (!cost) return;
        const reserve = Number(p.emergency_fund || 0);
        const cash = Number(p.cash || 0);
        let amount = reserve;
        let target = cost / 2;
        let label = 'Set aside half a month of expenses';
        if ([4,5].includes(p.month) && wedding > 0) {
            amount = cash;
            target = wedding;
            label = 'Keep the wedding option open';
        } else if (p.month === 6 || p.month === 7) {
            amount = cash + reserve;
            target = cost;
            label = 'Keep a month in cash and reserves';
        } else if (p.month > 7) {
            target = cost;
            label = 'Build a one-month emergency fund';
        }
        const progress = Math.max(0,Math.min(100, Math.floor(amount / target * 100)));
        byId('goalCard').hidden = false;
        byId('goalTitle').textContent = (progress === 100 ? '✓ Goal met · ' : 'Challenge · ') + label;
        byId('goalText').textContent = formatINR(amount) + ' of ' + formatINR(target) +
            ' at your current balances. Optional, with no extra points.';
        byId('goalProgress').value = progress;
        byId('goalPct').textContent = progress + '%';
        byId('healthScore').textContent = Number.isFinite(p.financial_health_score)
            ? 'Last score ' + p.financial_health_score.toFixed(1) + ' / 100' : '';
    }

    function recap(data) {
        const month = data.player.month;
        const entries = (data.event_logs || []).filter(row => row.month === month)
            .flatMap(row => (row.summary || '').split(/ \| (?!Gold [+-]|Liquidity |Debt |Protection |Discipline )/))
            .map(line => line.trim()).filter(line => line && !line.includes('═══'));
        // Lead with exceptional events, while keeping recurring transactions in the log.
        const priority = line => {
            if (/⚠|deficit|💍|function|CRITICAL|emergency fund covered/i.test(line)) return 0;
            if (/Your (gold|stocks)|Spouse:|Spouse expenses/i.test(line)) return 2;
            if (/Salary received|Living expenses|Emergency Fund Interest|📊|Market this month|📰/.test(line)) return 3;
            return 1;
        };
        const selected = entries.sort((a,b) => priority(a) - priority(b)).slice(0,3);
        const previous = (data.event_logs || []).filter(row => row.month === month-1 && row.net_worth != null).at(-1);
        const delta = previous ? Math.round(data.player.net_worth - previous.net_worth) : 0;
        const change = byId('worthChange');
        change.textContent = previous ? (delta < 0 ? '−' : '+') + formatINR(Math.abs(delta)) +
            ' net worth since Month ' + (month-1) : '';
        change.classList.toggle('loss',delta < 0);
        byId('monthRecap').hidden = !selected.length;
        byId('monthEvents').replaceChildren(...selected.map(line => {
            const li = document.createElement('li');
            li.textContent = line;
            return li;
        }));
    }

    function render(data) {
        const p = data.player;
        const m = p.month;
        const task = nextTask(data);
        const banner = byId('actionBanner');
        const button = byId('actionBannerBtn');
        const step = m + '-' + task.key;
        const title = m === 7 && p.spouse_archetype === 'single' ? 'Going solo' : chapters[m-1];
        byId('chapterNumber').textContent = 'Month ' + String(m).padStart(2,'0') + ' / 12';
        byId('chapterTitle').textContent = title;
        byId('timeline').replaceChildren(...chapters.map((name,i) => {
            const item = document.createElement('li');
            item.textContent = i+1;
            item.title = 'Month ' + (i+1) + (i+1 === m ? ' · ' + title : '');
            item.className = i+1 < m ? 'past' : '';
            if (i+1 === m) item.setAttribute('aria-current','step');
            return item;
        }));
        recap(data);
        goal(data);
        byId('viewHistory').onclick = () => jump('history','eventLogContainer');
        const pending = task.key === 'allocate';
        byId('allocSection').style.display = pending ? 'block' : 'none';
        updateTabBadges(pending ? data.allocation : null);
        byId('endTurnBtn').hidden = task.key !== 'ready';
        button.hidden = !task.button;
        button.onclick = task.go || null;
        banner.hidden = false;
        banner.dataset.task = task.key;
        for (const [id, text] of Object.entries({
            taskLabel:{family:'Life decision', allocate:'Your move', waiting:'On hold', ready:'Ready to finish'}[task.key],
            actionBannerTitle:task.title, actionBannerText:task.text, actionBannerBtn:task.button || ''
        })) {
            if (byId(id).textContent !== text) byId(id).textContent = text;
        }
        if (lastStep && lastStep !== step) {
            switchTab('home');
            banner.tabIndex = -1;
            banner.focus({preventScroll:true});
            window.scrollTo({top:0,behavior:'instant'});
            window.fx?.revealEvent('actionBanner');
        }
        lastStep = step;
    }

    function finish(data) {
        const box = byId('yearRecap');
        if (box.childElementCount) return;
        const player = data.player;
        const first = data.event_logs?.find(row => row.month === 1 && row.net_worth != null);
        const change = first && player.net_worth - Number(first.net_worth);
        const values = new Map((data.event_logs || []).filter(row => row.net_worth != null)
            .map(row => [row.month, Number(row.net_worth)]));
        values.set(12,Number(player.net_worth));
        if (values.size === 12) {
            const chart = document.createElement('div');
            chart.className = 'year-bars';
            chart.setAttribute('role','img');
            const peak = Math.max(1, ...values.values());
            const floor = Math.min(0, ...values.values());
            const range = peak - floor;
            const zero = -floor / range * 100;
            const labels = [];
            for (let month=1; month<=12; month++) {
                const value = values.get(month);
                const bar = document.createElement('div');
                bar.style.height = Math.max(1,Math.abs(value)/range*100) + '%';
                bar.style.bottom = (zero + Math.min(value,0)/range*100) + '%';
                bar.classList.toggle('loss',value < 0);
                bar.title = 'Month ' + month + ' · ' + formatINR(value);
                labels.push(bar.title);
                chart.append(bar);
            }
            chart.setAttribute('aria-label', labels.join(', '));
            const scale = document.createElement('div');
            scale.className = 'chart-label';
            scale.innerHTML = '<span>Month 1</span><span>Net worth</span><span>Month 12</span>';
            box.append(chart,scale);
        }
        const lines = [
            first && 'Since Month 1   ' + (change < 0 ? '−' : '+') + formatINR(Math.abs(change)),
            'Emergency fund   ' + formatINR(player.emergency_fund),
            'Remaining debt   ' + formatINR(player.loans)
        ];
        for (const line of lines.filter(Boolean)) {
            const row = document.createElement('p');
            row.textContent = line;
            box.append(row);
        }
        window.scrollTo({top:0,behavior:'instant'});
        window.fx?.confetti(65);
    }

    // Sample allocations only. No transactions until the player confirms.
    const plans = {cash:[0,0,0], reserve:[0,10,40], growth:[50,10,10]};
    document.addEventListener('DOMContentLoaded', () => {
        const buttons = document.querySelectorAll('[data-plan]');
        buttons.forEach(button => button.addEventListener('click', () => {
            const split = plans[button.dataset.plan];
            ALLOC_IDS.forEach(id => { byId(id).value = 0; });
            ['allocStocks','allocGold','allocEf'].forEach((id,i) => {
                byId(id).value = Math.floor(allocAvailableRaw * split[i] / 100);
            });
            buttons.forEach(b => b.setAttribute('aria-pressed',String(b === button)));
            recalcAllocation();
        }));
        byId('allocSection').addEventListener('input', () => {
            buttons.forEach(b => b.setAttribute('aria-pressed','false'));
        });
    });
    return {render, finish};
})();

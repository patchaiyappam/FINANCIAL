// All inference is local. The model writes dialogue only. It has no tools.
window.spouseAI = (() => {
    const el = id => document.getElementById(id);
    const voices = {
        saver: 'Thrifty and affectionate. You enjoy cooking together and hate wasting money.',
        earner: 'Generous and outgoing. You want both families to feel welcome and care about appearances.',
        investor: 'Independent and thoughtful. You would rather keep investments growing than put on a show.',
        anchor: 'Calm and protective. You worry about emergencies and want a cash buffer.',
        teacher: 'Patient and imaginative. You value shared time and homemade touches over expensive gifts.',
        healthcare: 'Caring and practical. You want a special evening without exhausting either of you.'
    };
    const options = {expectedInputs:[{type:'text', languages:['en']}],
        expectedOutputs:[{type:'text', languages:['en']}]};
    let state = 'closed', household, model, worker, controller, pending, timer, epoch = 0;
    let native = false;
    const memory = [];

    function display(next, label, status, action) {
        state = next;
        el('spouseAiPanel').dataset.active = String(next === 'ready');
        el('spouseAiLabel').textContent = label;
        el('spouseAiStatus').textContent = status;
        el('spouseAiToggle').hidden = !action;
        el('spouseAiToggle').textContent = action || '';
    }
    function finish(line) {
        clearTimeout(timer);
        el('spouseThinking').hidden = true;
        pending?.(line);
        pending = null;
    }
    function stop() {
        epoch++;
        finish(null);
        controller?.abort();
        worker?.terminate();
        model?.destroy();
        controller = worker = model = null;
    }
    function offer(reason = '') {
        if (!native && !(window.Worker && window.WebAssembly && window.isSecureContext)) {
            display('off','Standard conversation','This browser cannot run local AI. All game decisions are available.');
            return;
        }
        const detail = native ? 'Uses your browser’s local model. A large download may be required.' :
            'Optional local AI · About 550 MB to download. Replies can take a while on slower devices.';
        display('off','Standard conversation',reason + detail, native ? 'Enable on-device AI' : 'Download AI · 550 MB');
    }
    function failed() {
        stop();
        native = false;
        offer('AI unavailable. Standard replies are active. ');
    }
    function ready() {
        clearTimeout(timer);
        display('ready','On-device AI · English','Local replies may make mistakes. Offers and funding questions go to the game server. Use plain English and keep personal details private.', 'Turn off AI');
    }
    async function start() {
        const id = ++epoch;
        display('loading','Preparing on-device AI','Standard replies still work while the model loads.', 'Cancel');
        timer = setTimeout(failed, 300000);
        try {
            if (native) {
                controller = new AbortController();
                const session = await window.LanguageModel.create({...options, signal:controller.signal,
                    monitor(m) { m.addEventListener('downloadprogress', e => {
                        if (id === epoch) el('spouseAiStatus').textContent = 'Downloading · ' + Math.round(e.loaded * 100) + '%';
                    }); }
                });
                if (id !== epoch) { session.destroy(); return; }
                model = session;
                ready();
            } else {
                worker = new Worker('./js/spouse-worker.js');
                worker.onerror = e => { e.preventDefault(); if (id === epoch) failed(); };
                worker.onmessage = ({data}) => {
                    if (id !== epoch) return;
                    if (data.type === 'progress') el('spouseAiStatus').textContent =
                        'Loading model · ' + data.size + ' of 512 MB';
                    if (data.type === 'ready') ready();
                    if (data.type === 'failed') failed();
                    if (data.type === 'answer') finish(clean(data.text));
                };
                worker.postMessage({type:'load'});
            }
        } catch { if (id === epoch) failed(); }
    }
    async function detect() {
        const id = ++epoch;
        state = 'checking';
        let availability;
        try { availability = await window.LanguageModel?.availability(options); } catch { /* portable option */ }
        if (id !== epoch) return;
        native = ['available','downloadable','downloading'].includes(availability);
        if (availability === 'available') start();
        else offer();
    }
    function update(data) {
        const n = data?.negotiation;
        if (!n?.active) {
            if (state !== 'closed') {
                stop();
                state = 'closed';
                household = null;
                memory.length = 0;
                el('spouseAiToggle').hidden = true;
            }
            return;
        }
        const p = data.player;
        household = {
            voice:voices[p.spouse_archetype], mood:n.satisfaction < 40 ? 'hurt and cautious' :
                n.satisfaction >= 65 ? 'warm and trusting' : 'hopeful but unsure',
            ask:n.proposal.ask, cash:p.cash, stocks:p.stocks, reserve:p.emergency_fund,
            income:n.income, living:Math.round(data.expenses.current) +
                (data.insurance?.plans?.find(plan => plan.id === data.insurance.current)?.premium || 0),
            debt:data.loan_info.outstanding, emi:data.loan_info.monthly_emi,
            canBorrow:data.loan_info.can_borrow_this_month && data.loan_info.borrowing_headroom >= data.loan_info.min_amount
        };
        if (state === 'closed') detect();
    }
    function remember(who,text) {
        if (!household || !text) return;
        memory.push({role:who === 'you' ? 'user' : 'assistant',content:text.slice(0,240)});
        if (memory.length > 6) memory.shift();
    }
    function messages(text, event) {
        const h = household;
        const room = h.cash < h.ask ? 'We are short of cash for the party.' :
            h.cash < h.ask*1.2 ? 'The party would use almost all our cash.' : 'We can afford the party.';
        const pressure = h.emi + h.living >= h.income ? 'Our monthly bills are already hard to cover.' :
            h.debt ? 'We still have a loan to repay.' : 'We have no debt.';
        const system = `You are my wife, planning a party with me. ${h.voice} You feel ${h.mood}. Respond warmly in one complete line of casual English. No numbers or narration.`;
        const last = memory.slice(0,-1).filter(m=>m.role==='user').slice(-2).map(m=>m.content.slice(0,110).replace(/[<>]/g,''));
        // Don't make a bank loan sound like a debt to either family.
        const context = [room];
        if (!/parents|disappoint|embarrass/i.test(text)) context.push(pressure);
        if (h.reserve < h.living/4) context.push('Our emergency savings are thin.');
        if (/stock|share|sell/i.test(text)) context.push(h.stocks >= 1 ?
            'Selling shares only pays next month after a penalty.' : 'We have no shares to sell.');
        if (/loan|borrow|emi/i.test(text)) context.push(h.canBorrow ?
            'Borrowing means another monthly payment.' : 'We cannot take a second loan this month.');
        if (event) context.push(event);
        if (/cook|potluck|home.?made|at home/i.test(text)) context.push('You like the idea of cooking together to save money.');
        if (/disappoint|upset|embarrass/i.test(text)) context.push('Reassure him that his effort matters to you.');
        if (/family|parents/i.test(text)) context.push('You want both families to feel welcome.');
        const previous = last.length ? 'Earlier: ' + last.join(' / ') + '\n' : '';
        const prompt = `${context.join(' ')}
${previous}I say: "${text.slice(0,500).replace(/[<>]/g,'')}"`;
        return [{role:'system',content:system},{role:'user',content:prompt}];
    }
    function opening(text, event) {
        if (event.startsWith('The decision')) return "I feel";
        if (/cook|potluck|home.?made|at home/i.test(text)) return "We could make a simple dinner together and";
        if (/disappoint|embarrass/i.test(text)) return "I think our families will enjoy a simple meal together because";
        if (/loan|borrow|emi/i.test(text)) return household.canBorrow ?
            "I worry about adding another payment when" : "We can keep the cost down by";
        if (/stock|share|sell/i.test(text)) return household.stocks >= 1 ?
            "Selling shares won't help us today because" : "We could spend less by";
        return "I";
    }
    function clean(value) {
        if (typeof value !== 'string') return null;
        const line = value.trim().replace(/^(wife|spouse|assistant):\s*/i,'').split('\n')[0].replace(/^["“]|["”]$/g,'');
        if (line.length < 5 || /[\d₹$<>]|https?:|\b(i|we)(?:'ve| have| just)? (?:sold|paid|borrowed|transferred|spent|approved)\b/i.test(line)) return null;
        if (/\b(?:pay|paying|paid) (?:them|him|her|(?:my|our|your) (?:parents|family)) back|\b(?:owe|repay|owed|borrowed from) (?:them|him|her|(?:my|our|your) (?:parents|family))\b/i.test(line)) return null;
        if (/can't assist|your partner|the husband|the wife|as a language model/i.test(line)) return null;
        if (/\b(buy|purchase)\b.{0,24}\b(stocks?|shares?)\b|\bas an ai\b/i.test(line)) return null;
        const sentences = line.match(/[^.!?]+[.!?]+/g);
        return sentences ? sentences[0].trim().slice(0,280) : null;
    }
    async function reply(text, event = '') {
        if (state !== 'ready' || pending) return null;
        const id = epoch;
        const chat = messages(text,event);
        el('spouseThinking').hidden = false;
        return new Promise(resolve => {
            pending = resolve;
            timer = setTimeout(failed, 45000);
            if (worker) {
                worker.postMessage({type:'reply',messages:chat, opening:opening(text,event)});
                return;
            }
            // Use a fresh context for every reply so the previous balance cannot override today's.
            (async () => {
                let session;
                try {
                    session = await model.clone({signal:controller.signal});
                    if (id !== epoch) return;
                    const output = await session.prompt(chat[0].content + '\n' + chat.at(-1).content);
                    if (id === epoch) finish(clean(output));
                } catch { if (id === epoch) failed(); }
                finally { session?.destroy(); }
            })();
        });
    }
    document.addEventListener('DOMContentLoaded', () => {
        el('spouseAiToggle').onclick = () => {
            if (state === 'off') start();
            else { stop(); offer(); }
        };
        el('skipAi').onclick = () => { stop(); offer('AI stopped. '); };
    });
    window.addEventListener('pagehide', () => update(null));
    window.addEventListener('pageshow', e => { if (e.persisted) loadDashboard(); });
    return {update,remember,reply,enabled:()=>state === 'ready'};
})();

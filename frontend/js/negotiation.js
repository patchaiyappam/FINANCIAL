// ============================================================================
// SPOUSE NEGOTIATION UI (ADR-014)
// ============================================================================
// Two-step by design, mirroring the backend: /negotiate INTERPRETS, the player
// CONFIRMS what she understood, then /negotiate/commit lets the rules engine
// decide. Nothing is spent on an interpretation the player has not seen.

let _negoPending = null;
let _negoState = null;

let budgetTarget = null;
const negoEl = id => document.getElementById(id);

function showComposer(open) {
    negoEl('negoInputRow').style.display = open ? 'flex' : 'none';
    negoEl('negoIdeas').style.display = open ? 'flex' : 'none';
    negoEl('negoConfirm').style.display = open ? 'none' : 'block';
}

function returnToBudget() {
    negoEl('negoInput').focus({preventScroll:true});
    negoEl('negoChat').scrollIntoView({block:'center'});
}

function familyLoanTaken(amount, emi) {
    if (!_negoState) return;
    addBubble(`We've borrowed ${formatINR(amount)}. That's another ${formatBalance(emi)} a month. We have ${formatBalance(latestPlayerSnapshot.cash)} now. What budget do you want to go with?`, 'her');
    returnToBudget();
}

function renderNegotiation(n, player, data) {
    window.spouseAI?.update(data);
    const sec = document.getElementById('negotiationSection');
    if (!sec) return;
    negoEl('backToBudget').hidden = !n?.active;
    if (!n?.active) {
        _negoState = _negoPending = budgetTarget = null;
        sec.style.display = 'none';
        return;
    }
    if (!_negoState) {
        negoEl('negoChat').removeAttribute('data-seeded');
        negoEl('negoInput').value = '';
    }
    if (!_negoState || _negoState.round !== n.round) {
        _negoPending = null;
        showComposer(true);
    }
    const gap = n.proposal.ask - player.cash;
    negoEl('negoBalance').textContent = 'Cash ' + formatBalance(player.cash) +
        (gap > 0 ? ' · Short by ' + formatBalance(gap) : ' · Left after full budget ' + formatBalance(-gap));
    document.querySelectorAll('#negoChat button').forEach(b => {
        if (b.dataset.cash !== String(player.cash) || b.dataset.stocks !== String(player.stocks)) b.remove();
    });

    _negoState = n;
    sec.style.display = 'block';

    const p = n.proposal;
    document.getElementById('negoTitle').innerText = p.title;
    document.getElementById('negoDesc').innerText = p.description;
    document.getElementById('negoAsk').innerText = formatINR(p.ask);
    document.getElementById('negoEv').innerText = p.ev_note || '';
    document.getElementById('negoRound').innerText = `${n.round} / ${n.max_rounds}`;

    const sat = Math.round(n.satisfaction);
    document.getElementById('negoSatVal').innerText = sat;
    const bar = document.getElementById('negoSatBar');
    bar.style.width = sat + '%';
    // Colour tracks mood so the player reads the relationship at a glance.
    bar.style.background = sat >= 60 ? 'var(--gradient-success)'
                        : sat >= 35 ? 'var(--gradient-warning)'
                        : 'var(--gradient-danger)';

    negoEl('negoHint').textContent =
        'Only confirmed, affordable offers use a round. Questions are free. Say yes, no or later to settle.';
    const chat = document.getElementById('negoChat');
    if (chat && !chat.dataset.seeded) {
        chat.innerHTML = '';
        (n.history || []).forEach(h => {
            if (h.raw_text) addBubble(h.raw_text, 'you');
        });
        chat.dataset.seeded = '1';
    }
}

function addBubble(text, who) {
    const chat = document.getElementById('negoChat');
    if (!chat) return;
    window.spouseAI?.remember(who, text);
    const mine = who === 'you';
    const el = document.createElement('div');
    el.style.cssText = `display:flex; justify-content:${mine ? 'flex-end' : 'flex-start'}; margin-bottom:0.5rem;`;
    el.innerHTML = `<div style="max-width:78%; padding:0.55rem 0.85rem; border-radius:var(--radius-md);
        ${mine ? 'border-bottom-right-radius:4px; background:var(--gradient-primary); color:#fff;'
               : 'border-bottom-left-radius:4px; background:#e8f4fe; color:var(--text-primary);'}
        overflow-wrap:anywhere; font-size:0.85rem; line-height:1.5;"></div>`;
    el.firstElementChild.textContent = text;
    chat.appendChild(el);
    chat.scrollTop = chat.scrollHeight;
    return el.firstElementChild;
}

function showDiscussion(d, generated) {
    budgetTarget = d.target;
    negoEl('negoChat').querySelectorAll('button').forEach(button => button.remove());
    if (generated) addBubble(generated, 'her').classList.add('ai-voice');
    const bubble = addBubble(d.spouse_line, 'her');
    if (generated) bubble.classList.add('budget-detail');
    const action = (label, review) => {
        const button = document.createElement('button');
        button.className = 'btn-ghost';
        button.style.cssText = 'display:block;white-space:normal;margin-top:.5rem;font-size:.82rem';
        button.textContent = label;
        button.dataset.cash = String(latestPlayerSnapshot.cash);
        button.dataset.stocks = String(latestPlayerSnapshot.stocks);
        button.onclick = async () => {
            button.disabled = true;
            try { await review(); } finally { button.disabled = false; }
        };
        bubble.append(button);
    };
    if (d.loan) action('Review loan · ' + formatINR(d.loan.amount), async () => {
        negoEl('loanAmount').value = d.loan.amount;
        negoEl('loanTerm').value = d.loan.term;
        negoEl('loanSection').scrollIntoView({block:'center'});
        negoEl('loanAmount').focus({preventScroll:true});
        await refreshLoanQuote();
    });
    if (d.sale) action('Review stock sale · ' + formatINR(d.sale), () => sellAsset('stocks', d.sale));
    if (d.cash >= d.target && d.target < _negoState.proposal.ask && !d.loan && !d.sale)
        action('Draft offer · ' + formatINR(d.target), () => {
            negoEl('negoInput').value = 'I can manage ' + d.target;
            negoEl('negoInput').focus();
        });
    negoEl('negoChat').scrollTop = negoEl('negoChat').scrollHeight;
    negoEl('negoHint').textContent = 'No money moved. Still on round ' + _negoState.round +
        '. Suggest a budget or say yes, no or later.';
}

// Only explicit game actions and budget checks need a server request.
function budgetMessage(text) {
    if (/\b(loans?|borrow(?:ing|ed)?|debt|emis?|credit|stocks?|shares?|equity|sell(?:ing)?|liquidate|cash out|shortfall|can we afford|what can we afford|how much cash|how can we pay)\b/i.test(text)) return true;
    if (/^(yes|ok(?:ay)?|sure|deal|go ahead|agree|accept|no|refuse|decline|reject|later|next month|postpone|delay|wait|defer)[.! ]*$/i.test(text)) return true;
    if (/\b(?:i|we) (?:agree|accept|decline|refuse)|\b(?:let.s|please) (?:postpone|delay|wait|defer)\b/i.test(text)) return true;
    return /\d/.test(text) && (/^(?:rs\.?|inr|₹)?\s*\d[\d,]*\s*(k|thousand|lakh|l)?[.! ]*$/i.test(text) ||
        /\b(budget|spend|manage|offer|afford|can do|how about|let.s do|pay|contribute|limit|settle|rupees|inr|rs)\b|₹|\d\s*k\b/i.test(text));
}

async function negotiateSend(question) {
    const input = document.getElementById('negoInput');
    const btn = document.getElementById('negoSend');
    const text = typeof question === 'string' ? question : input.value.trim();
    if (!text || btn.disabled || _negoPending || negoEl('negoConfirmYes').disabled) return;
    if (typeof question !== 'string') input.value = '';

    btn.disabled = true;
    const local = window.spouseAI?.enabled();
    const current = _negoState.proposal.archetype_id;
    const stillHere = () => _negoState?.proposal.archetype_id === current;
    addBubble(text, 'you');
    try {
        if (local && typeof question !== 'string' && !budgetMessage(text)) {
            const line = await spouseAI.reply(text);
            if (!stillHere()) return;
            if (line) addBubble(line, 'her').classList.add('ai-voice');
            else addBubble('Can we talk through what matters most to us before we decide on a budget?', 'her');
            negoEl('negoHint').textContent = 'No decision made. Offer a budget, say yes, no or later, or keep talking.';
            return;
        }
        const res = await gameFetch('negotiate', {
            method: 'POST', headers: await getAuthHeaders(),
            body: JSON.stringify({ message: text, budget: budgetTarget })
        });
        const d = await res.json();

        if (!stillHere()) return;
        if (d.discussion && res.ok) {
            const event = d.discussion.cash < d.discussion.target ?
                'The proposed amount is above our current cash.' : 'We can afford the proposed amount.';
            const line = await window.spouseAI?.reply(text, event);
            if (stillHere()) showDiscussion(d.discussion, line);
            return;
        }
        if (!res.ok) {
            if (d.needs_rephrase && local) {
                const line = await spouseAI.reply(text);
                if (stillHere() && line) {
                    addBubble(line, 'her').classList.add('ai-voice');
                    return;
                }
            }
            // Ambiguous input is rejected, not guessed at — ask for a rewrite.
            addBubble(d.error || 'Could not send that.', 'her');
            if (!d.needs_rephrase) showToast(d.error || 'Failed', 'error');
            if (!d.needs_rephrase && !input.value) input.value = text;
            return;
        }

        negoEl('negoChat').querySelectorAll('button').forEach(button => button.remove());
        _negoPending = { pending_id: d.pending_id, intent: d.intent, params: d.params, message: text };
        document.getElementById('negoConfirmText').innerText = d.confirmation;
        showComposer(false);
        negoEl('negoHint').textContent = 'Review your decision. Rewrite to change it without using a round.';
    } catch (e) {
        if (!input.value) input.value = text;
        showToast('Failed to connect to server', 'error');
    } finally {
        btn.disabled = false;
    }
}

async function negotiateCommit() {
    if (!_negoPending) return;
    const message = _negoPending.message;
    const yes = document.getElementById('negoConfirmYes');
    if (yes.disabled) return;
    yes.disabled = negoEl('negoConfirmNo').disabled = true;
    try {
        const res = await gameFetch('negotiate/commit', {
            method: 'POST', headers: await getAuthHeaders(),
            body: JSON.stringify(_negoPending)
        });
        const d = await res.json();
        if (!res.ok) { showToast(d.error || 'Failed', 'error'); document.getElementById('negoInputRow').style.display = 'flex'; }
        else {
            // Final choices take effect immediately. Never hold a saved turn open for generation.
            const line = d.resolved ? null : await window.spouseAI?.reply(message,
                'The decision is still open. We need to find a compromise.');
            if (d.resolved) showToast(line || d.spouse_line, 'info');
            else {
                const bubble = addBubble(line || d.spouse_line, 'her');
                if (line) bubble.classList.add('ai-voice');
                budgetTarget = _negoPending?.params.amount || null;
            }
            if (d.resolved) {
                const good = ['accepted_full', 'accepted_counter'].includes(d.outcome);
                showToast(d.reason, good ? 'success' : 'info');
                if (window.fx && good && d.agreed_amount > 0) fx.confetti(40);
                if (window.fx && d.outcome === 'refused') fx.shake('negotiationSection');
                document.getElementById('negoInputRow').style.display = 'none';
                document.getElementById('negoHint').innerText = 'This month’s conversation is settled.';
            } else {
                document.getElementById('negoInputRow').style.display = 'flex';
            }
            document.getElementById('negoRound').innerText = `${Math.min(d.round + 1, d.max_rounds)} / ${d.max_rounds}`;
        }
        _negoPending = null;
        if (d.resolved) {
            negoEl('negoConfirm').style.display = 'none';
        } else {
            showComposer(true);
        }
        await loadDashboard();
    } catch (e) {
        showToast('Failed to connect to server', 'error');
    }
    yes.disabled = negoEl('negoConfirmNo').disabled = false;
}

document.addEventListener('DOMContentLoaded', () => {
    const send = document.getElementById('negoSend');
    if (!send) return;
    send.addEventListener('click', () => negotiateSend());
    negoEl('backToBudget').addEventListener('click', returnToBudget);
    document.querySelectorAll('#negoIdeas button').forEach(button => {
        button.addEventListener('click', () => negotiateSend(button.dataset.question));
    });
    document.getElementById('negoInput').addEventListener('keydown', (e) => {
        if (e.key === 'Enter') negotiateSend();
    });
    document.getElementById('negoConfirmYes').addEventListener('click', negotiateCommit);
    document.getElementById('negoConfirmNo').addEventListener('click', () => {
        negoEl('negoInput').value = _negoPending?.message || '';
        _negoPending = null;
        showComposer(true);
        negoEl('negoHint').textContent = 'No decision made. You can edit the message or ask about funding.';
        negoEl('negoInput').focus();
    });
});


window.renderNegotiation = renderNegotiation;

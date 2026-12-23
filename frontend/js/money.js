// Use the same rupee rounding for counters, charts, results and standings.
// Spendable amounts retain paise so the UI never offers more than the balance.
const wholeRupees = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 });
const withPaise = new Intl.NumberFormat('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function formatINR(value) {
    const amount = Number(value ?? 0);
    return '₹' + wholeRupees.format(Math.abs(amount) < 0.5 ? 0 : amount);
}

function formatBalance(value) {
    const amount = Number(value ?? 0);
    return '₹' + (Number.isInteger(amount) ? wholeRupees : withPaise).format(amount);
}

// Test della grafica del pannello senza browser né Frappe (stub minimi): node test_render.js
const fs = require("fs");
global.erpnext = {};
global.frappe = { pages: { "business-answers": {} }, ui: { make_app_page() {} }, breadcrumbs: { add() {} },
  utils: { escape_html: (s) => String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;") } };
global.__ = (s) => s;
global.format_currency = (v, c) => `${Number(v).toFixed(2)} ${c}`;
eval(fs.readFileSync(__dirname + "/business_answers.js", "utf8"));
const proto = erpnext.BusinessAnswers.prototype;
const ctx = Object.create(proto); ctx.currency = "EUR";
const evil = '<img src=x onerror=alert(1)>';
const owe = { id: "owe", title: "Cosa devo pagare", lines: ["Devi pagare 10 a 1 fornitore."], details: { parties: [{ party: evil, total: 10, overdue: 5, docs: 1, max_days_late: 3 }], buckets: [{ from: 1, to: 30, amount: 5, docs: 1 }, { from: 31, to: 60, amount: 0, docs: 0 }, { from: 91, to: null, amount: 2, docs: 1 }] } };
let h = proto.card.call(ctx, owe, true);
const sell = { id: "selling", title: "Cosa si vende", lines: ["x"], details: { items: [{ name: evil, amount: 4, qty: 1, change_pct: null, share_pct: 50 }, { name: "B", amount: 2, qty: 1, change_pct: -20.5, share_pct: 10 }], customers: [] } };
let h2 = proto.card.call(ctx, sell);
const late = { id: "late", title: "t", lines: ["l"], details: { receivable: { parties: [], buckets: [] }, payable: { parties: [{ party: "P", total: 1, overdue: 1, docs: 1, max_days_late: 9 }], buckets: [] } } };
let h3 = proto.card.call(ctx, late);
const all = h + h2 + h3;
if (all.includes("<img")) { console.error("XSS: html non escapato"); process.exit(1); }
for (const need of ["&lt;img", "10.00 EUR", "1-30 days", "> 90 days", "new", "-20.5%", "50%", "Max days late", "Suppliers", "ba-card--answer", "ba-card--wide"]) if (!all.includes(need)) { console.error("manca", need); process.exit(1); }
if (all.includes("31-60")) { console.error("fascia vuota mostrata"); process.exit(1); }
if (proto.card.call(ctx, { id: "upcoming", title: "t", lines: ["a"], details: {} }).includes("<table")) { console.error("tabella inattesa"); process.exit(1); }
if (all.includes("border-left")) { console.error("bordo laterale"); process.exit(1); }
console.log("render ok");

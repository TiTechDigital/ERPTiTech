"""Checks the Semaforo connector end to end, against a running Semaforo service. THROWAWAY SITE ONLY: it creates documents.

cd sites && SITE=test.localhost SEMAFORO_URL=http://127.0.0.1:4310/semaforo SEMAFORO_KEY=... ../env/bin/python ../apps/erpnext/deploy/checks/semaforo_check.py
"""

import os
import sys
from unittest.mock import patch

import frappe
from frappe.utils import add_days, nowdate

frappe.init(site=os.environ["SITE"], sites_path=".")
if not frappe.conf.get("allow_tests"):
	sys.exit("This site does not allow tests (allow_tests in site_config.json).")
frappe.connect()
frappe.conf.allow_insecure_semaforo = True
frappe.flags.mute_emails = True

from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from erpnext.erpnext_integrations import semaforo
from erpnext.selling.doctype.sales_order.mapper import make_delivery_note
from erpnext.stock.doctype.delivery_note.mapper import make_sales_invoice, make_sales_return
from erpnext.stock.doctype.stock_entry.stock_entry_utils import make_stock_entry

results = []


def ok(label, value, expected=True):
	good = value == expected
	results.append(good)
	print(
		("ok    " if good else "FAIL  ") + label + ("" if good else f": got {value!r}, expected {expected!r}")
	)


company = frappe.get_all("Company", pluck="name")[0]
abbr = frappe.db.get_value("Company", company, "abbr")
warehouse, tag = f"Stores - {abbr}", frappe.generate_hash(length=5)
posted = {}
real_post = semaforo._post


def spy(path, body, timeout=8):
	posted.setdefault(path, []).append(body)
	return real_post(path, body, timeout)


def item(code, stock=1, weight=0.5, uom="Kg", rate=0):
	doc = frappe.get_doc(
		{
			"doctype": "Item",
			"item_code": f"{code}-{tag}",
			"item_name": code,
			"item_group": frappe.db.get_value("Item Group", {"is_group": 0}),
			"stock_uom": "Nos",
			"is_stock_item": stock,
			"weight_per_unit": weight,
			"weight_uom": uom if weight else None,
			"last_purchase_rate": rate,
		}
	).insert()
	return doc.name


def customer(name):
	return (
		frappe.get_doc({"doctype": "Customer", "customer_name": f"{name} {tag}", "customer_type": "Company"})
		.insert()
		.name
	)


def account(name, parent_type="Expense"):
	parent = frappe.db.get_value(
		"Account",
		{"company": company, "root_type": parent_type, "is_group": 1, "parent_account": ["is", "set"]},
	)
	return (
		frappe.db.exists("Account", f"{name} - {abbr}")
		or frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": name,
				"company": company,
				"parent_account": parent,
				"account_type": "Chargeable",
			}
		)
		.insert()
		.name
	)


def sales_order(party, lines, days=0, taxes=(), submit=True):
	date = add_days(nowdate(), -days)
	doc = frappe.get_doc(
		{
			"doctype": "Sales Order",
			"company": company,
			"customer": party,
			"transaction_date": date,
			"delivery_date": date,
			"currency": "EUR",
			"items": [
				{"item_code": c, "qty": q, "rate": r, "warehouse": warehouse, "delivery_date": date}
				for c, q, r in lines
			],
			"taxes": [
				{
					"charge_type": "Actual",
					"account_head": a,
					"description": d,
					"tax_amount": v,
					"cost_center": f"Main - {abbr}",
				}
				for a, d, v in taxes
			],
		}
	).insert()
	if submit:
		doc.submit()
	return doc


def ship(order, days=0):
	note = make_delivery_note(order.name)
	note.set_posting_time, note.posting_date, note.posting_time = 1, add_days(nowdate(), -days), "12:00:00"
	note.insert()
	note.submit()
	return note


def bill(note, days=0):
	invoice = make_sales_invoice(note.name)
	invoice.set_posting_time, invoice.posting_date, invoice.due_date = (
		1,
		add_days(nowdate(), -days),
		nowdate(),
	)
	invoice.insert()
	invoice.submit()
	return invoice


def pay(invoice, days=0):
	entry = get_payment_entry("Sales Invoice", invoice.name)
	entry.posting_date, entry.reference_no, entry.reference_date = (
		add_days(nowdate(), -days),
		"test",
		nowdate(),
	)
	entry.insert()
	entry.submit()
	return entry


def sent(name):
	for body in reversed(posted.get("/orders", [])):
		for o in body["orders"]:
			if o["id"] == name:
				return o


def run():
	settings = frappe.get_single("Semaforo Settings")
	settings.update(
		{
			"enabled": 1,
			"company": company,
			"service_url": os.environ["SEMAFORO_URL"],
			"service_key": os.environ["SEMAFORO_KEY"],
			"history_months": 12,
			"monday_message": 1,
			"synced_until": None,
			"last_full_sync": None,
		}
	)
	settings.save()
	frappe.db.commit()

	screw, box, service, unknown = (
		item("VITE"),
		item("KIT", stock=0, weight=0),
		item("MONTAGGIO", stock=0, weight=0),
		item("SENZA-COSTO"),
	)
	grams = item("DADO", weight=250, uom="Gram")
	for code, qty, rate in ((screw, 500, 4), (grams, 500, 2)):
		make_stock_entry(
			item_code=code,
			qty=qty,
			to_warehouse=warehouse,
			company=company,
			rate=rate,
			posting_date=add_days(nowdate(), -80),
			posting_time="08:00:00",
		)
	frappe.get_doc(
		{
			"doctype": "Product Bundle",
			"new_item_code": box,
			"items": [{"item_code": screw, "qty": 2}, {"item_code": grams, "qty": 1}],
		}
	).insert().submit()
	frappe.get_doc(
		{
			"doctype": "Product Bundle",
			"new_item_code": box,
			"is_active": 0,
			"items": [{"item_code": screw, "qty": 50}],
		}
	).insert()  # a draft version changes nothing
	freight, stamp = account("Spese di trasporto"), account("Imposta di bollo")
	rossi, verdi = customer("Rossi"), customer("Verdi")

	paid = ship(
		sales_order(
			rossi,
			[(screw, 10, 6), (grams, 4, 3)],
			60,
			[(freight, "Trasporto", 7), (stamp, "Imposta di bollo", 2)],
		),
		60,
	)
	invoice = bill(paid, 58)
	pay(invoice, 15)
	unpaid = ship(sales_order(rossi, [(screw, 1, 6)], 50), 50)
	open_invoice = bill(unpaid, 50)
	kit = ship(sales_order(verdi, [(box, 3, 20), (service, 1, 30)], 20), 20)
	back = make_sales_return(paid.name)
	back.items = [d for d in back.items if d.item_code == screw]
	back.items[0].qty = back.items[0].stock_qty = -2
	back.taxes = []
	back.insert()
	back.submit()
	doomed = ship(sales_order(verdi, [(screw, 1, 6)], 10), 10)
	frappe.db.commit()

	ok(
		"full copy",
		semaforo.sync(full=True).startswith(("5 ", str(frappe.db.count("Delivery Note", {"docstatus": 1})))),
	)
	o = sent(paid.name)
	ok(
		"cost of the goods from the stock ledger",
		[(x["item"], x["qty"], x["revenueCents"], x["costCents"]) for x in o["lines"]],
		[(screw, 10, 6000, 4000), (grams, 4, 1200, 800)],
	)
	ok("weight in kilograms, also from grams", o["weightKg"], 6.0)
	ok("transport counted, stamp duty not", o["chargedCents"], 700)
	ok("days from delivery to payment", (o["daysToPay"], o["openSince"]), (45, None))
	ok(
		"unpaid delivery is open since it left",
		(sent(unpaid.name)["daysToPay"], sent(unpaid.name)["openSince"]),
		(None, add_days(nowdate(), -50)),
	)
	k = sent(kit.name)
	ok(
		"a kit costs what its parts cost, a service nothing",
		[(x["item"], x["costCents"]) for x in k["lines"]],
		[(box, 3000), (service, 0)],
	)
	ok("a kit with a service has a known cost", k["costMissing"], False)
	r = sent(back.name)
	ok(
		"a return gives the goods back",
		(r["isReturn"], r["lines"][0]["revenueCents"], r["lines"][0]["costCents"], r["lines"][0]["qty"]),
		(True, -1200, -800, 2),
	)
	ok(
		"nothing personal is sent",
		sorted(o),
		sorted(
			[
				"id",
				"customer",
				"date",
				"lines",
				"weightKg",
				"chargedCents",
				"courierCents",
				"pickMinutes",
				"daysToPay",
				"openSince",
				"costMissing",
				"isReturn",
			]
		),
	)

	# --- only what changed
	frappe.db.set_single_value(
		"Semaforo Settings", "synced_until", frappe.utils.add_to_date(frappe.utils.now_datetime(), minutes=5)
	)
	frappe.db.commit()
	ok("nothing changed, nothing sent", semaforo.sync(), semaforo._("{0} deliveries updated.").format(0))
	mark = frappe.utils.add_to_date(frappe.utils.now_datetime(), minutes=2, seconds=1)
	import time

	time.sleep(1.2)
	frappe.db.set_single_value("Semaforo Settings", "synced_until", mark)
	pay(open_invoice, 0)
	doomed.reload()
	doomed.cancel()
	shipment = frappe.get_doc(
		{
			"doctype": "Shipment",
			"pickup_from_type": "Company",
			"pickup_company": company,
			"delivery_to_type": "Customer",
			"delivery_customer": verdi,
			"pickup_date": nowdate(),
			"value_of_goods": 90,
			"shipment_amount": 11.5,
			"description_of_content": "test",
			"shipment_delivery_note": [{"delivery_note": kit.name, "grand_total": 90}],
			"shipment_parcel": [{"length": 1, "width": 1, "height": 1, "weight": 3, "count": 1}],
		}
	)
	shipment.flags.ignore_mandatory = shipment.flags.ignore_validate = True
	shipment.insert(ignore_mandatory=True)
	shipment.db_set({"docstatus": 1, "shipment_amount": 11.5})
	frappe.db.commit()
	posted.clear()
	semaforo.sync()
	body = posted["/orders"][0]
	ok(
		"a payment, a shipment and a cancellation are noticed",
		(sorted(x["id"] for x in body["orders"]), body["removed"]),
		(sorted([unpaid.name, kit.name]), [doomed.name]),
	)
	ok("the payment gives the days", sent(unpaid.name)["daysToPay"], 50)
	ok("the real courier cost is used", sent(kit.name)["courierCents"], 1150)

	# --- the light
	def draft(lines):
		return {
			"doctype": "Sales Order",
			"company": company,
			"customer": rossi,
			"items": [
				{"item_code": c, "qty": q, "warehouse": warehouse, "base_net_amount": a} for c, q, a in lines
			],
			"taxes": [],
		}

	posted.clear()
	a = semaforo.check(draft([(screw, 5, 30)]))
	ok(
		"a small order is red, with advice",
		(a["light"], bool(a["advice"]), a["outcome"]["goods"]),
		("red", True, 1000),
	)
	ok("a big one is green", semaforo.check(draft([(screw, 100, 600)]))["light"], "green")
	ok(
		"the kit's cost is found before it is sold",
		semaforo.check(draft([(box, 1, 100)]))["outcome"]["goods"],
		9000,
	)
	ok(
		"a missing cost is said, not guessed",
		(
			semaforo.check(draft([(unknown, 1, 10)]))["light"],
			unknown in semaforo.check(draft([(unknown, 1, 10)]))["advice"][0],
		),
		("unknown", True),
	)
	ok(
		"a cost sent by the browser is ignored",
		semaforo.check(
			draft([(screw, 5, 30)])
			| {
				"items": [
					{
						"item_code": screw,
						"qty": 5,
						"base_net_amount": 30,
						"valuation_rate": 0.01,
						"incoming_rate": 0.01,
						"warehouse": warehouse,
					}
				]
			}
		)["outcome"]["goods"],
		1000,
	)
	ok(
		"a quotation for a lead has no customer history",
		(
			semaforo.check(
				{**draft([(screw, 5, 30)]), "doctype": "Quotation", "quotation_to": "Lead", "party_name": "x"}
			)["light"],
			posted["/check"][-1]["order"]["customer"],
		),
		("red", semaforo._("New customer")),
	)
	ok("an empty order has no light", semaforo.check(draft([])), None)
	ok("another company has no light", semaforo.check({**draft([(screw, 5, 30)]), "company": "Altra"}), None)

	# --- losses avoided. The jobs run right away here instead of in the background.
	def news():
		frappe.db.commit()
		return [(b["ref"], b["stage"]) for b in posted.get("/decision", [])]

	posted.clear()
	order = sales_order(rossi, [(screw, 5, 6)], submit=False)
	ok("a written order is told", news(), [(order.name, "written")])
	semaforo.refused("Sales Order", order.name)
	order.reload()
	order.items[0].qty = 100
	order.save()
	order.submit()
	ok(
		"then refused, corrected and accepted",
		[s for _r, s in news()],
		["written", "refused", "written", "accepted"],
	)
	ok(
		"the first version was the small one",
		[b["order"]["lines"][0]["qty"] for b in posted["/decision"]],
		[5, 5, 100, 100],
	)
	quotation = frappe.get_doc(
		{
			"doctype": "Quotation",
			"company": company,
			"quotation_to": "Customer",
			"party_name": rossi,
			"currency": "EUR",
			"transaction_date": nowdate(),
			"valid_till": add_days(nowdate(), 9),
			"items": [{"item_code": screw, "qty": 5, "rate": 6, "warehouse": warehouse}],
		}
	).insert()
	quotation.submit()
	from erpnext.selling.doctype.quotation.mapper import make_sales_order

	made = make_sales_order(quotation.name)
	made.delivery_date = nowdate()
	for d in made.items:
		d.delivery_date = nowdate()
	made.insert()
	news()
	ok(
		"a quotation is written, never accepted by itself",
		[b["stage"] for b in posted["/decision"] if b["ref"] == quotation.name],
		["written"],
	)
	ok("the order says which quotation it comes from", posted["/decision"][-1]["from"], [quotation.name])
	name = made.name
	made.delete()
	ok("a deleted order is forgotten", news()[-1], (name, "cancelled"))
	sales_order(rossi, [(unknown, 1, 10)], submit=False)
	news()
	ok(
		"an order without costs is not judged",
		(posted["/decision"][-1]["stage"], posted["/decision"][-1]["order"]),
		("cancelled", None),
	)

	# --- minutes from Stokka
	so = frappe.db.get_value("Delivery Note Item", {"parent": kit.name}, "against_sales_order")
	frappe.db.set_value(
		"Sales Order",
		so,
		{"stokka_delivery_note": kit.name, "stokka_pick_minutes": 6.5},
		update_modified=False,
	)
	posted.clear()
	semaforo.sync(full=True)
	ok(
		"the minutes measured by Stokka are used",
		(sent(kit.name)["pickMinutes"], sent(paid.name)["pickMinutes"]),
		(6.5, None),
	)

	from erpnext.erpnext_integrations import stokka

	picked = sales_order(rossi, [(screw, 1, 6)])
	for said, kept in (
		(7.2, 7.2),
		(None, 7.2),
		("9", 7.2),
		(True, 7.2),
		(900, 7.2),
	):  # only a sensible number is written down
		link = frappe._dict(name="check")
		number = stokka._order_number(link, picked.name)
		picked.db_set({"stokka_order_number": number, "stokka_order_id": "1"})
		with patch.object(
			stokka,
			"_stokka",
			lambda *a, **k: {"number": number, "id": "1", "status": "picked", "pickMinutes": said},
		):
			stokka._check_shipment(picked, link)
		ok(
			f"picking minutes from Stokka: {said!r}",
			frappe.db.get_value("Sales Order", picked.name, "stokka_pick_minutes"),
			kept,
		)

	# --- the Monday message
	mail = []
	with patch.object(frappe, "sendmail", lambda **k: mail.append(k)):
		semaforo.send_week()
	ok(
		"the Monday message goes out, one each",
		(bool(mail), all(len(m["recipients"]) == 1 for m in mail)),
		(True, True),
	)
	ok(
		"with a subject and a way in",
		(mail[0]["subject"].startswith("Semaforo:"), "/app/semaforo" in mail[0]["message"]),
		(True, True),
	)
	frappe.db.set_single_value("Semaforo Settings", "monday_message", 0)
	mail.clear()
	with patch.object(frappe, "sendmail", lambda **k: mail.append(k)):
		semaforo.send_week()
	ok("and can be turned off", mail, [])
	frappe.db.set_single_value("Semaforo Settings", "monday_message", 1)

	# --- who sees what
	for name, roles in (
		("venditore", ["Sales User"]),
		("titolare", ["Sales User", "Semaforo Manager"]),
		("magazzino", ["Stock User"]),
	):
		email = f"{name}-{tag}@example.com"
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": name,
				"send_welcome_email": 0,
				"roles": [{"role": r} for r in roles],
			}
		).insert()
		frappe.set_user(user.name)
		try:
			if name == "magazzino":
				for f in (
					lambda: semaforo.check(draft([(screw, 5, 30)])),
					semaforo.open_page,
					semaforo.sync_now,
					semaforo.test_connection,
				):
					try:
						f()
						ok("the warehouse is kept out", False)
					except frappe.PermissionError:
						ok("the warehouse is kept out", True)
				continue
			seen = semaforo.check(draft([(screw, 5, 30)]))
			ok(f"{name}: sees figures", "outcome" in seen, name == "titolare")
			if name == "venditore":
				ok(
					"the salesperson reads no amount of loss",
					any(ch.isdigit() for ch in seen["title"]),
					False,
				)
				try:
					semaforo.open_page()
					ok("the salesperson cannot open the page", False)
				except frappe.PermissionError:
					ok("the salesperson cannot open the page", True)
			else:
				ok(
					"the owner can open the page",
					semaforo.open_page().startswith(os.environ["SEMAFORO_URL"] + "/enter?t="),
				)
		finally:
			frappe.set_user("Administrator")

	# --- when something is wrong
	frappe.db.set_single_value("Semaforo Settings", "service_url", "http://127.0.0.1:9")
	frappe.clear_cache()
	ok(
		"Semaforo switched off never stops an order",
		semaforo.check(draft([(screw, 5, 30)]))["light"],
		"unknown",
	)
	try:
		semaforo.sync()
		ok("a failed update is reported", False)
	except semaforo.SemaforoUnavailable:
		ok(
			"a failed update is reported",
			bool(frappe.db.get_single_value("Semaforo Settings", "last_result")),
		)
	semaforo.sync_if_enabled()  # the hourly job writes the problem down and does not stop the other jobs
	ok("the hourly job survives it", True)
	frappe.db.set_single_value("Semaforo Settings", "service_url", os.environ["SEMAFORO_URL"])
	frappe.clear_cache()
	settings.reload()
	settings.service_key = "x" * 40
	settings.save()
	try:
		semaforo.test_connection()
		ok("a wrong key is refused", False)
	except semaforo.SemaforoUnavailable:
		ok("a wrong key is refused", True)
	settings.reload()
	settings.service_key = os.environ["SEMAFORO_KEY"]
	settings.save()
	frappe.db.commit()
	ok("and works again with the right one", bool(semaforo.sync(full=True)))


# The Italian e-invoice wants a full address and tax data: it is not what is being checked here.
def quiet(*args, **kwargs):
	pass


real_enqueue = frappe.enqueue


def at_once(method, *args, **kwargs):
	if method is not semaforo.run_decision:
		return real_enqueue(method, *args, **kwargs)
	method(**{k: v for k, v in kwargs.items() if k not in ("queue", "enqueue_after_commit")})


with (
	patch.object(semaforo, "_post", spy),
	patch.object(semaforo.frappe, "enqueue", at_once),
	patch("erpnext.regional.italy.utils.sales_invoice_validate", quiet),
	patch("erpnext.regional.italy.utils.sales_invoice_on_submit", quiet),
):
	run()
print(f"\n{sum(results)}/{len(results)}")
sys.exit(0 if all(results) else 1)

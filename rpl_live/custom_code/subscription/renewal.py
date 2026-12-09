# Copyright (c) 2026, Raindrop and contributors
# For license information, please see license.txt

"""Daily subscription renewal job.

For every Subscription with "Enable Renewal Alerts" ticked:
- Invoice reminders: bell notification to the Accounts User 5 days before and on each billing date.
  Billing dates step from the start date by the plan's Billing Interval x Count.
- Estimate: 1 month before the end date, make ONE Estimate Log from the subscription's
  Estimate template and email its PDF to the Accounts User. Each line is 12 (months) x the plan's Cost.
- Sales Order: on the end date, make ONE draft Sales Order for the next 12 months
  and send a bell notification to the Accounts User.
Only the Estimate is emailed.

If the server misses a day, each step still runs on any of the next CATCH_UP_DAYS days.
Invoice reminders are logged as comments on the Subscription so they are sent only once.
"""

import frappe
from frappe.utils import (
	add_days,
	add_months,
	add_years,
	date_diff,
	flt,
	formatdate,
	get_url_to_form,
	getdate,
	now_datetime,
	nowdate,
)
from frappe.utils.file_manager import save_file

from rpl_live.custom_code.estimate.paper import TEXT_FIELDS, calculate_totals, render_pdf

CATCH_UP_DAYS = 7
REMINDER_DAYS_BEFORE = 5
# Estimate and Sales Order lines are always 12 (months) x the plan's Cost.
RENEWAL_QTY = 12


def run_daily():
	today = getdate(nowdate())
	names = frappe.get_all(
		"Subscription",
		filters={
			"custom_enable_renewal_alerts": 1,
			"party_type": "Customer",
			"status": ["!=", "Cancelled"],
		},
		pluck="name",
	)
	for name in names:
		try:
			process_subscription(frappe.get_doc("Subscription", name), today)
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Subscription renewal failed: {name}", message=frappe.get_traceback())


def process_subscription(sub, today):
	send_invoice_reminders(sub, today)

	estimate_date = add_months(sub.end_date, -1)
	if not sub.custom_estimate and is_due(estimate_date, today):
		create_estimate(sub, today)

	if not sub.custom_sales_order and is_due(sub.end_date, today):
		create_sales_order(sub, today)


def is_due(target_date, today):
	"""True from the target date until CATCH_UP_DAYS after it."""
	days_late = date_diff(today, target_date)
	return 0 <= days_late <= CATCH_UP_DAYS


# ── Invoice reminders ──────────────────────────────────────────────────────────


def get_billing_dates(sub):
	"""Billing dates from the start date up to (not including) the end date,
	stepping by the first plan's Billing Interval x Billing Interval Count."""
	if not sub.plans:
		return []

	interval, count = frappe.db.get_value(
		"Subscription Plan", sub.plans[0].plan, ["billing_interval", "billing_interval_count"]
	)
	count = count or 1
	start, end = getdate(sub.start_date), getdate(sub.end_date)

	dates = []
	step = 0
	while True:
		billing_date = add_interval(start, interval, count * step)
		if billing_date >= end:
			break
		dates.append(billing_date)
		step += 1
	return dates


def add_interval(date, interval, count):
	if interval == "Day":
		return getdate(add_days(date, count))
	if interval == "Week":
		return getdate(add_days(date, 7 * count))
	if interval == "Year":
		return getdate(add_years(date, count))
	return getdate(add_months(date, count))


def send_invoice_reminders(sub, today):
	for billing_date in get_billing_dates(sub):
		reminders = [
			("before", add_days(billing_date, -REMINDER_DAYS_BEFORE)),
			("due", billing_date),
		]
		for kind, send_date in reminders:
			marker = f"[invoice-reminder:{kind}:{billing_date}]"
			if is_due(send_date, today) and not already_logged(sub, marker):
				send_invoice_reminder(sub, kind, billing_date)
				sub.add_comment("Info", f"Invoice reminder sent to {sub.custom_accounts_user}. {marker}")


def send_invoice_reminder(sub, kind, billing_date):
	when = "in 5 days" if kind == "before" else "today"
	subject = f"Create Sales Invoice {when}: {sub.party} ({sub.name}), billing date {formatdate(billing_date)}"
	message = (
		f"<p>A Sales Invoice is due {when} for <b>{sub.party}</b>.</p>"
		f"<p>Billing date: <b>{formatdate(billing_date)}</b></p>"
		f"<p>Please create the Sales Invoice manually.</p>"
	)
	notify_user(sub.custom_accounts_user, subject, message, "Subscription", sub.name)


def already_logged(sub, marker):
	return frappe.db.exists(
		"Comment",
		{
			"reference_doctype": "Subscription",
			"reference_name": sub.name,
			"content": ["like", f"%{marker}%"],
		},
	)


# ── Estimate ────────────────────────────────────────────────────────────────────


def create_estimate(sub, today):
	"""Make one Estimate Log from the Estimate template and the subscription, then email its PDF."""
	next_start, next_end = next_period(sub)
	template = frappe.get_doc("Estimate", sub.custom_estimate_template)

	log = frappe.new_doc("Estimate Log")
	log.estimate_template = template.name
	log.company = sub.company
	log.subscription = sub.name
	log.customer = sub.party
	log.customer_name = frappe.db.get_value("Customer", sub.party, "customer_name")
	log.customer_address = get_customer_address(sub.party)
	log.issue_date = today
	log.start_date = next_start
	log.valid_through = next_end
	for fieldname in TEXT_FIELDS:
		log.set(fieldname, template.get(fieldname))

	for row in sub.plans:
		item_code = frappe.db.get_value("Subscription Plan", row.plan, "item")
		item_name, description = frappe.db.get_value("Item", item_code, ["item_name", "description"])
		log.append(
			"items",
			{
				"item_code": item_code,
				"item_name": item_name,
				"description": description if description != item_name else None,
				"qty": RENEWAL_QTY,
				"unit": template.unit,
				"rate": get_plan_cost(row.plan),
			},
		)
	calculate_totals(log)

	log.recipients = user_email(sub.custom_accounts_user)
	log.subject = f"Estimate: {log.customer_name} ({sub.name})"
	log.sent_on = now_datetime()
	log.sent_by = frappe.session.user
	log.status = "Queued"
	log.insert(ignore_permissions=True)

	pdf = render_pdf(log)
	frappe.sendmail(
		recipients=[log.recipients],
		subject=f"Estimate {log.name}: {log.customer_name} ({sub.name})",
		message=(
			f"<p>Estimate <a href='{get_url_to_form('Estimate Log', log.name)}'>{log.name}</a> "
			f"for <b>{log.customer_name}</b> was created for {formatdate(next_start)} to {formatdate(next_end)}.</p>"
			f"<p>The PDF is attached.</p>"
		),
		attachments=[{"fname": f"{log.name}.pdf", "fcontent": pdf}],
		reference_doctype="Estimate Log",
		reference_name=log.name,
	)
	file = save_file(f"{log.name}.pdf", pdf, "Estimate Log", log.name, is_private=1)
	log.db_set({"subject": f"Estimate {log.name}: {log.customer_name} ({sub.name})", "pdf_file": file.file_url})

	sub.db_set("custom_estimate", log.name)
	sub.add_comment("Info", f"Estimate {log.name} created and emailed to {sub.custom_accounts_user}.")


def get_customer_address(customer):
	"""Address line 1 and city of the customer's primary address."""
	address = frappe.db.get_value("Customer", customer, "customer_primary_address")
	if not address:
		return None
	line1, city = frappe.db.get_value("Address", address, ["address_line1", "city"])
	return ", ".join(x for x in (line1, city) if x)


# ── Sales Order ───────────────────────────────────────────────────────────────


def create_sales_order(sub, today):
	next_start, next_end = next_period(sub)
	period_text = f"Subscription period: {formatdate(next_start)} to {formatdate(next_end)}"

	so = frappe.new_doc("Sales Order")
	so.company = sub.company
	so.customer = sub.party
	# shows this Sales Order in the plan's Connections; a subscription with
	# more than one plan is linked to its first plan
	so.custom_subscription_plan = sub.plans[0].plan if sub.plans else None
	so.transaction_date = today
	so.delivery_date = next_start
	so.selling_price_list = get_selling_price_list(sub.party)
	if sub.cost_center:
		so.cost_center = sub.cost_center
	if sub.sales_tax_template:
		so.taxes_and_charges = sub.sales_tax_template

	for row in sub.plans:
		item_code = frappe.db.get_value("Subscription Plan", row.plan, "item")
		item_name = frappe.db.get_value("Item", item_code, "item_name")
		so.append(
			"items",
			{
				"item_code": item_code,
				"qty": RENEWAL_QTY,
				"rate": get_plan_cost(row.plan),
				"delivery_date": next_start,
				"description": f"{item_name}<br>{period_text}",
			},
		)

	# Fills price list, currency, item details and taxes the same way the form does.
	so.set_missing_values()
	if sub.sales_tax_template:
		so.set_taxes()
	so.insert(ignore_permissions=True)

	sub.db_set("custom_sales_order", so.name)
	subject = f"Draft Sales Order {so.name} created: {sub.party} ({sub.name})"
	message = (
		f"<p>Subscription {sub.name} for <b>{sub.party}</b> has ended.</p>"
		f"<p>Draft Sales Order {so.name} was created for the next 12 months "
		f"({formatdate(next_start)} to {formatdate(next_end)}). Please check and submit it.</p>"
	)
	notify_user(sub.custom_accounts_user, subject, message, "Sales Order", so.name)
	sub.add_comment("Info", f"Draft Sales Order {so.name} created and {sub.custom_accounts_user} notified.")


# ── Helpers ─────────────────────────────────────────────────────────────────────


def get_plan_cost(plan):
	"""The Cost on the Subscription Plan. Used as the rate in the Estimate and Sales Order."""
	return flt(frappe.db.get_value("Subscription Plan", plan, "cost"))


def next_period(sub):
	"""The 12 months after the subscription end date."""
	next_start = getdate(add_days(sub.end_date, 1))
	next_end = getdate(add_years(sub.end_date, 1))
	return next_start, next_end


def get_selling_price_list(customer):
	"""Customer's default price list, else the Selling Settings default, else Standard Selling.
	The Sales Order rate always comes from the plan's Cost, not the price list."""
	return (
		frappe.db.get_value("Customer", customer, "default_price_list")
		or frappe.db.get_single_value("Selling Settings", "selling_price_list")
		or "Standard Selling"
	)


def user_email(user):
	return frappe.db.get_value("User", user, "email") or user


def notify_user(user, subject, message, document_type, document_name):
	"""Bell notification (Notification Log) for the user. Clicking it opens the document."""
	frappe.get_doc(
		{
			"doctype": "Notification Log",
			"for_user": user,
			"type": "Alert",
			"subject": subject,
			"email_content": message,
			"document_type": document_type,
			"document_name": document_name,
			"from_user": "Administrator",
		}
	).insert(ignore_permissions=True)

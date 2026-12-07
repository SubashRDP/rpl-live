# Copyright (c) 2026, Raindrop and contributors
# For license information, please see license.txt

"""Daily subscription renewal job.

For every Subscription with "Enable Renewal Alerts" ticked:
- Invoice reminders: email the Accounts User 5 days before and on each billing date.
  Billing dates step from the start date by the plan's Billing Interval x Count.
- Estimate: 1 month before the end date, make ONE Generated Document from the
  Estimate Template and email it to the Accounts User.
- Sales Order: on the end date, make ONE draft Sales Order for the next 12 months
  and email the Accounts User.

If the server misses a day, each step still runs on any of the next CATCH_UP_DAYS days.
Invoice reminders are logged as comments on the Subscription so they are sent only once.
"""

import frappe
from frappe.utils import add_days, add_months, add_years, date_diff, formatdate, get_url_to_form, getdate, nowdate

from rpl_live.custom_code.document_generator.api import (
	instantiate_document,
	save_generated_document,
	send_document_email,
)

CATCH_UP_DAYS = 7
REMINDER_DAYS_BEFORE = 5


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
				sub.add_comment("Info", f"Invoice reminder emailed to {sub.custom_accounts_user}. {marker}")


def send_invoice_reminder(sub, kind, billing_date):
	when = "in 5 days" if kind == "before" else "today"
	subject = f"Create Sales Invoice {when}: {sub.party} ({sub.name})"
	message = (
		f"<p>A Sales Invoice is due {when} for <b>{sub.party}</b>.</p>"
		f"<p>Billing date: <b>{formatdate(billing_date)}</b><br>"
		f"Subscription: <a href='{get_url_to_form('Subscription', sub.name)}'>{sub.name}</a></p>"
		f"<p>Please create the Sales Invoice manually.</p>"
	)
	send_to_user(sub.custom_accounts_user, subject, message, sub)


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
	data = instantiate_document(sub.custom_estimate_template, build_estimate_payload(sub, today))
	data["title"] = f"Estimate - {sub.party} - {sub.name}"
	data["status"] = "Draft"
	saved = save_generated_document(data)

	sub.db_set("custom_estimate", saved["name"])
	send_document_email(saved["name"], recipients=[user_email(sub.custom_accounts_user)])
	sub.add_comment("Info", f"Estimate {saved['name']} created and emailed to {sub.custom_accounts_user}.")


def build_estimate_payload(sub, today):
	"""Values for the Estimate Template inputs. Each template uses only the keys it needs."""
	next_start, next_end = next_period(sub)
	payload = {
		"company": sub.company,
		"customer": sub.party,
		"estimate_no": sub.name,
		"ref_no": sub.name,
		"issue_date": str(today),
		"letter_date": str(today),
		"start_date": str(next_start),
		"valid_through": str(next_end),
		"fiscal_year": get_fiscal_year_name(today, sub.company),
		"discount": 0,
	}
	for i, row in enumerate(sub.plans, start=1):
		payload[f"item_{i}"] = frappe.db.get_value("Subscription Plan", row.plan, "item")
		payload[f"qty_{i}"] = row.qty
		payload[f"rate_{i}"] = row.custom_annual_rate
	return payload


def get_fiscal_year_name(date, company):
	from erpnext.accounts.utils import get_fiscal_year

	try:
		return get_fiscal_year(date, company=company)[0]
	except Exception:
		return None


# ── Sales Order ───────────────────────────────────────────────────────────────


def create_sales_order(sub, today):
	next_start, next_end = next_period(sub)
	period_text = f"Subscription period: {formatdate(next_start)} to {formatdate(next_end)}"

	so = frappe.new_doc("Sales Order")
	so.company = sub.company
	so.customer = sub.party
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
				"qty": row.qty,
				"rate": row.custom_annual_rate,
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
	subject = f"Sales Order created: {sub.party} ({sub.name})"
	message = (
		f"<p>Subscription <a href='{get_url_to_form('Subscription', sub.name)}'>{sub.name}</a> "
		f"for <b>{sub.party}</b> has ended.</p>"
		f"<p>Draft Sales Order <a href='{get_url_to_form('Sales Order', so.name)}'>{so.name}</a> "
		f"was created for the next 12 months ({formatdate(next_start)} to {formatdate(next_end)}).</p>"
		f"<p>Please check and submit it.</p>"
	)
	send_to_user(sub.custom_accounts_user, subject, message, sub)
	sub.add_comment("Info", f"Draft Sales Order {so.name} created and {sub.custom_accounts_user} notified.")


# ── Helpers ─────────────────────────────────────────────────────────────────────


def next_period(sub):
	"""The 12 months after the subscription end date."""
	next_start = getdate(add_days(sub.end_date, 1))
	next_end = getdate(add_years(sub.end_date, 1))
	return next_start, next_end


def get_selling_price_list(customer):
	"""Customer's default price list, else the Selling Settings default, else Standard Selling.
	The Sales Order rate always comes from the subscription's Annual Rate, not the price list."""
	return (
		frappe.db.get_value("Customer", customer, "default_price_list")
		or frappe.db.get_single_value("Selling Settings", "selling_price_list")
		or "Standard Selling"
	)


def user_email(user):
	return frappe.db.get_value("User", user, "email") or user


def send_to_user(user, subject, message, sub):
	frappe.sendmail(
		recipients=[user_email(user)],
		subject=subject,
		message=message,
		reference_doctype="Subscription",
		reference_name=sub.name,
	)

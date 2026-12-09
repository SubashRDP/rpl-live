# Copyright (c) 2026, Raindrop and contributors
# For license information, please see license.txt

"""Connections on the Subscription Plan form: Payment Request, Subscription and
Sales Order side by side in one row.

Frappe stacks the items of one group in one column, so each doctype gets its
own group (= its own column). ERPNext's References group is replaced by these.

A Sales Order belongs to a plan through its custom_subscription_plan field
(see custom_fields.SALES_ORDER_FIELDS).
"""

from frappe import _


def get_subscription_plan_dashboard(data):
	data.setdefault("non_standard_fieldnames", {})["Sales Order"] = "custom_subscription_plan"
	data["transactions"] = [
		{"label": _("Payment"), "items": ["Payment Request"]},
		{"label": _("Subscription"), "items": ["Subscription"]},
		{"label": _("Sales"), "items": ["Sales Order"]},
	]
	return data

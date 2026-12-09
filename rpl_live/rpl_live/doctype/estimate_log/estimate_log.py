# Copyright (c) 2026, Raindrop and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class EstimateLog(Document):
	"""One Estimate that was emailed: its customer, dates, items, the template text used,
	who it went to, and the exact PDF that was sent. Made by the Subscription renewal job."""

	pass

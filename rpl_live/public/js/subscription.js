// Fill Annual Rate from the plan when a plan is picked in the Plans table.
// Annual Rate = Cost x billing periods in a year (worked out on the server).
frappe.ui.form.on("Subscription Plan Detail", {
	plan(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!row.plan) return;

		frappe.call({
			method: "rpl_live.custom_code.subscription.overrides.get_annual_rate",
			args: { plan: row.plan },
			callback(r) {
				frappe.model.set_value(cdt, cdn, "custom_annual_rate", r.message || 0);
			},
		});
	},
});

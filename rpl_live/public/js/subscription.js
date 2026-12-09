// Accounts User dropdown shows only enabled users who have the Accounts User role.
frappe.ui.form.on("Subscription", {
	setup(frm) {
		frm.set_query("custom_accounts_user", () => ({
			query: "rpl_live.custom_code.subscription.overrides.get_accounts_users",
		}));
		// Only active Estimate templates.
		frm.set_query("custom_estimate_template", () => ({
			filters: { is_active: 1 },
		}));
	},
});

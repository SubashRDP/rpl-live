// Copyright (c) 2026, Raindrop and contributors
// For license information, please see license.txt

// Preview tab: the Estimate paper with sample data. It is drawn again a moment
// after any text field changes, so you can see the paper while you type.
const PREVIEW_DELAY_MS = 600;
const PREVIEW_FIELDS = [
	"company", "heading", "company_address", "unit", "payment_terms", "payment_frequency",
	"currency_text", "agreement", "customer_reference", "closing_note",
];

const estimate_events = {
	refresh(frm) {
		schedule_preview(frm);
	},
};
PREVIEW_FIELDS.forEach((f) => {
	estimate_events[f] = schedule_preview;
});
frappe.ui.form.on("Estimate", estimate_events);

function schedule_preview(frm) {
	clearTimeout(frm._preview_timer);
	frm._preview_timer = setTimeout(() => draw_preview(frm), PREVIEW_DELAY_MS);
}

function draw_preview(frm) {
	frappe.call({
		method: "rpl_live.rpl_live.doctype.estimate.estimate.preview_template",
		args: { doc: frm.doc },
		callback(r) {
			const wrapper = frm.get_field("preview_html").$wrapper;
			let iframe = wrapper.find("iframe")[0];
			if (!iframe) {
				wrapper.html(
					`<iframe style="width:100%;max-width:900px;height:1300px;border:1px solid var(--border-color);background:#fff"></iframe>`
				);
				iframe = wrapper.find("iframe")[0];
			}
			iframe.srcdoc = r.message || "";
		},
	});
}

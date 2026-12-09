// Copyright (c) 2026, Raindrop and contributors
// For license information, please see license.txt

// Preview tab: the saved PDF, exactly as it was emailed.
frappe.ui.form.on("Estimate Log", {
	refresh(frm) {
		const wrapper = frm.get_field("preview_html").$wrapper;
		if (!frm.doc.pdf_file) {
			wrapper.html(`<div class="text-muted">${__("No PDF saved.")}</div>`);
			return;
		}
		wrapper.html(
			`<iframe src="${encodeURI(frm.doc.pdf_file)}" style="width:100%;height:1150px;border:1px solid var(--border-color)"></iframe>`
		);
	},
});

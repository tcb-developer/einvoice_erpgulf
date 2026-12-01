// Sales Invoice: Payment Means Code starts with the Company's Default Payment
// Means Code (E-Invoicing section of the Company) and can be changed for this
// invoice (01 Dec 2026). The server fills it on save too (fetch_if_empty).
function einvoice_fill_payment_means(frm) {
	if (!frm.is_new() || !frm.doc.company || frm.doc.custom_payment_means_code) return;
	if (!frm.fields_dict.custom_payment_means_code) return;
	frappe.db
		.get_value("Company", frm.doc.company, "custom_default_payment_means_code")
		.then((r) => {
			const value = r.message && r.message.custom_default_payment_means_code;
			if (value && !frm.doc.custom_payment_means_code) {
				frm.set_value("custom_payment_means_code", value);
			}
		});
}

frappe.ui.form.on("Sales Invoice", {
	onload: einvoice_fill_payment_means,
	company: einvoice_fill_payment_means,
});

// Sales Invoice: Payment Means Code comes from the Payment Means Code mapped
// on the Payment Collection Term (01 Dec 2026). Choosing another term puts
// its code in; the code can still be changed for this invoice. The server
// fills an empty code on save too (fetch_if_empty).
function einvoice_payment_means_from_term(frm, overwrite) {
	if (!frm.fields_dict.custom_payment_means_code || frm.doc.docstatus !== 0) return;
	const term = frm.doc.custom_payment_collection_terms;
	if (!term || (!overwrite && frm.doc.custom_payment_means_code)) return;
	frappe.db
		.get_value("Payment Collection Term", term, "custom_payment_means_code")
		.then((r) => {
			const value = r.message && r.message.custom_payment_means_code;
			if (value && frm.doc.custom_payment_collection_terms === term && value !== frm.doc.custom_payment_means_code) {
				frm.set_value("custom_payment_means_code", value);
			}
		});
}

frappe.ui.form.on("Sales Invoice", {
	onload(frm) {
		if (frm.is_new()) einvoice_payment_means_from_term(frm, false);
	},
	custom_payment_collection_terms(frm) {
		einvoice_payment_means_from_term(frm, true);
	},
});

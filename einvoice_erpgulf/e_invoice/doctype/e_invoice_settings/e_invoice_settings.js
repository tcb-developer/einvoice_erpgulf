frappe.ui.form.on("E-Invoice Settings", {
	refresh(frm) {
		frm.add_custom_button(__("Send Pending E-Invoices"), () => {
			frappe.call({
				method: "einvoice_erpgulf.core.pending_sender.start_pending_einvoice_sender",
				freeze: true,
				freeze_message: __("Checking..."),
				callback(r) {
					const res = r.message || {};
					frappe.msgprint({
						title: __("Send Pending E-Invoices"),
						message: res.message,
						indicator: res.indicator || "blue",
					});
					frm.reload_doc();
				},
			});
		});
	},
});

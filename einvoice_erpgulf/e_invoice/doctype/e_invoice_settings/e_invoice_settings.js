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

// Send To: picking a User fills the Email from the user (fetch); clearing the
// User clears the Email so a new one can be typed.
frappe.ui.form.on("E-Invoice Notification User", {
	user(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!row.user) {
			frappe.model.set_value(cdt, cdn, "email", "");
			return;
		}
		const user = row.user;
		frappe.db.get_value("User", user, "email").then((r) => {
			const current = locals[cdt] && locals[cdt][cdn];
			if (!current || current.user !== user) return;
			const email = (r.message && r.message.email) || "";
			if (!email) {
				frappe.show_alert({
					message: __("User {0} has no email address. Add it on the user, or remove the user and type the email.", [user]),
					indicator: "orange",
				});
			}
			frappe.model.set_value(cdt, cdn, "email", email);
		});
	},
});

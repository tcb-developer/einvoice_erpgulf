// Force Submit button of the "E-Invoice cannot be created" pop-up
// (core/precheck.py). Loaded on every page so it also works when the
// invoice is submitted from the list.
window.einvoice_force_submit = function (args) {
    if (!args || !args.name) return;
    frappe.hide_msgprint();
    frappe.confirm(
        __(
            "Submit {0} although its e-invoice cannot be created yet? The reasons are saved as a comment on the invoice, and its e-invoice will show as failed until they are fixed and it is sent again.",
            [args.name.bold()]
        ),
        () => {
            frappe
                .call({
                    method: "einvoice_erpgulf.core.precheck.force_submit_sales_invoice",
                    args: { name: args.name },
                    freeze: true,
                    freeze_message: __("Submitting..."),
                })
                .then((r) => {
                    if (!r.exc) {
                        frappe.show_alert({ message: __("{0} submitted", [args.name]), indicator: "green" });
                        if (cur_frm && cur_frm.doctype === args.doctype && cur_frm.docname === args.name) {
                            cur_frm.reload_doc();
                        } else if (cur_list && cur_list.doctype === args.doctype) {
                            cur_list.refresh();
                        }
                    }
                });
        }
    );
};

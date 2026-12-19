// Utility function to extend existing listview events
function extend_listview_event(doctype, event, callback) {

    if (!frappe.listview_settings[doctype]) {
        frappe.listview_settings[doctype] = {};
    }

    const old_event = frappe.listview_settings[doctype][event];

    frappe.listview_settings[doctype][event] = function (listview) {

        if (old_event) {
            old_event(listview);
        }

        callback(listview);
    };
}


// Companies with e-invoicing switched on, loaded once per list load. Until
// it is known (and for every other company) nothing e-invoice shows.
window.einvoice_enabled_company_set = window.einvoice_enabled_company_set || null;

function einvoice_list_row_active(doc) {
    const id = (doc.custom_document_id || "").trim();
    if (id && id.toUpperCase() !== "NOT SUBMITTED") {
        return true; // the invoice already has an e-invoice
    }
    const enabled = window.einvoice_enabled_company_set;
    return Boolean(enabled && enabled.has(doc.company));
}

(function () {
    const settings = (frappe.listview_settings["Sales Invoice"] = frappe.listview_settings["Sales Invoice"] || {});
    settings.add_fields = settings.add_fields || [];
    ["company", "custom_document_id"].forEach((f) => {
        if (!settings.add_fields.includes(f)) settings.add_fields.push(f);
    });
    settings.formatters = settings.formatters || {};
    ["custom_einvoice_status", "custom_reporting_status"].forEach((fieldname) => {
        const own = settings.formatters[fieldname];
        settings.formatters[fieldname] = function (value, df, doc) {
            if (!einvoice_list_row_active(doc)) {
                return "";
            }
            return own ? own(value, df, doc) : frappe.format(value, df, null, doc);
        };
    });
})();

// Extend Sales Invoice ListView
extend_listview_event("Sales Invoice", "onload", function (listview) {
    frappe
        .xcall("einvoice_erpgulf.core.registry.einvoice_enabled_companies")
        .then((companies) => {
            const first = window.einvoice_enabled_company_set === null;
            window.einvoice_enabled_company_set = new Set(companies || []);
            if (first) {
                listview.refresh();
            }
            if (window.einvoice_enabled_company_set.size) {
                add_send_einvoices_action(listview);
            }
        })
        .catch(() => {});
});

function add_send_einvoices_action(listview) {

    listview.page.add_action_item(
        __("Send E-Invoices"),
        function () {

            const selected = listview.get_checked_items();

            if (!selected.length) {
                frappe.msgprint(__('Please select at least one Sales Invoice.'));
                return;
            }

            // Optional: require more than one invoice
            if (selected.length < 2) {
                frappe.msgprint(__('Please select more than one invoice.'));
                return;
            }

            let invoice_names = selected.map(d => d.name);

            frappe.call({
                method: "einvoice_erpgulf.core.submit_sales.bulk_send_invoices",
                args: {
                    invoices: invoice_names
                },
                freeze: true,
                freeze_message: __("Submitting e-invoices..."),

                callback: function (r) {

                    if (!r.message) {
                        frappe.msgprint(__('Server did not return a response.'));
                        return;
                    }

                    let msg = "";

                    if (r.message.success && r.message.success.length) {
                        msg += "<b>Submitted Successfully:</b><br>" +
                            r.message.success.join("<br>") + "<br><br>";
                    }

                    if (r.message.skipped && r.message.skipped.length) {
                        msg += "<b>Skipped (Already Submitted):</b><br>" +
                            r.message.skipped.join("<br>") + "<br><br>";
                    }

                    if (r.message.failed && r.message.failed.length) {
                        msg += "<b>Failed:</b><br>" +
                            r.message.failed.join("<br>");
                    }

                    frappe.msgprint(msg || __("No invoices processed."));

                    // Refresh list
                    listview.refresh();

                    // Uncheck rows
                    listview.check_all(false);
                }
            });

        }
    );
}

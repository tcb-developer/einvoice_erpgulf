// Status corner ribbon on Purchase Invoice (see einvoice_common.js), and the
// Oman-only fields shown only for a company in Oman.
// Purchase Invoice e-invoicing has its own Company switch ("Send Purchase
// Invoices for E-Invoicing", on top of the Company's e-invoicing). While it
// is off, and the invoice has no e-invoice, none of the e-invoice fields,
// sections or tabs show (Bahrain / Oman companies, or UAE with the switch off).
function einvoice_purchase_form_active(frm) {
    if (einvoice_has_document_id(frm.doc)) {
        return Promise.resolve(true);
    }
    if (!frm.doc.company) {
        return Promise.resolve(false);
    }
    return einvoice_ui_labels(frm.doc.company).then((labels) =>
        Boolean(labels.purchase_einvoice_enabled)
    );
}

function einvoice_purchase_invoice_view(frm) {
    return einvoice_purchase_form_active(frm).then((active) => {
        frm.einvoice_active = active;
        einvoice_toggle_fields(frm, active);
        if (active) {
            einvoice_render_status_ribbon(frm);
        }
        return active;
    });
}

frappe.ui.form.on("Purchase Invoice", {
    refresh(frm) {
        einvoice_purchase_invoice_view(frm);
        einvoice_toggle_oman_fields(frm);
    },
    company(frm) {
        einvoice_purchase_invoice_view(frm);
        einvoice_toggle_oman_fields(frm);
    },
    is_return(frm) {
        einvoice_toggle_oman_fields(frm);
    },
});

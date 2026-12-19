// Status corner ribbon and the failed / rejected reason on Sales Invoice
// (see einvoice_common.js), and the
// Oman-only fields shown only for a company in Oman.
// While the invoice's company has e-invoicing switched off (and the invoice
// has no e-invoice), none of the e-invoice fields, sections or tabs show.
function einvoice_sales_invoice_view(frm) {
    return einvoice_form_active(frm).then((active) => {
        frm.einvoice_active = active;
        einvoice_toggle_fields(frm, active);
        if (active) {
            einvoice_render_status_ribbon(frm);
            einvoice_render_failure_reason(frm);
        } else {
            $(frm.layout && frm.layout.wrapper).children(".einvoice-fail-reason").remove();
        }
        return active;
    });
}

frappe.ui.form.on("Sales Invoice", {
    refresh(frm) {
        einvoice_sales_invoice_view(frm);
        einvoice_toggle_oman_fields(frm);
    },
    company(frm) {
        einvoice_sales_invoice_view(frm);
        einvoice_toggle_oman_fields(frm);
    },
    is_return(frm) {
        einvoice_toggle_oman_fields(frm);
    },
});

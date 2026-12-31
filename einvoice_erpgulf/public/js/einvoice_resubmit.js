// Fix and Resubmit (Newcom, 31 Dec 2026): send a rejected e-invoice again
// under the same number from the same submitted document. Shared by Sales
// Invoice and Credit Note Journal Entry. Server: core/resubmit.py.

const EINV_RESUBMIT_METHOD = "einvoice_erpgulf.core.resubmit";

function einvoice_resubmit_allowed(frm) {
    const doc = frm.doc;
    const reporting = (doc.custom_reporting_status || "").toLowerCase();
    return (
        doc.docstatus === 1 &&
        !!frm.get_field("custom_einvoice_resubmit_count") &&
        frappe.user.has_role("Accounts Manager") &&
        einvoice_has_document_id(doc) &&
        (doc.custom_einvoice_status === "Rejected" || ["rejected", "failed"].includes(reporting))
    );
}

function einvoice_add_resubmit_button(frm) {
    const label = __("Fix and Resubmit");
    const group = __("E-Invoice");
    frm.remove_custom_button(label, group);
    if (!einvoice_resubmit_allowed(frm)) {
        return;
    }
    frm.add_custom_button(label, () => einvoice_resubmit_dialog(frm), group);
}

function einvoice_resubmit_html(info) {
    const esc = frappe.utils.escape_html;
    const b = info.buyer || {};
    const row = (name, value) =>
        `<tr><td class="text-muted" style="width:40%">${esc(name)}</td><td>${value ? esc(value) : `<span class="text-danger">${__("Empty")}</span>`}</td></tr>`;
    const links = [];
    if (b.customer) {
        links.push(`<a href="/app/customer/${encodeURIComponent(b.customer)}" target="_blank">${__("Open Customer")}</a>`);
    }
    if (b.address) {
        links.push(`<a href="/app/address/${encodeURIComponent(b.address)}" target="_blank">${__("Open Address")}</a>`);
    }
    const problems = info.problems || [];
    const n = info.network || {};
    const network = n.error
        ? `<span class="text-danger">${esc(n.error)}</span>`
        : `${esc(n.overall || "")} (${__("Buyer")}: ${esc(n.participant || "-")}, ${__("FTA")}: ${esc(n.fta || "-")})`;
    return `
        <p><b>${__("Rejection reason")}</b><br>${esc(info.reason || __("No reason was recorded."))}</p>
        <p><b>${__("E-Invoicing Network Status")}</b><br>${network}</p>
        ${
            n.resubmittable
                ? ""
                : `<div class="alert alert-warning small">${__("This e-invoice cannot be resubmitted while the e-invoicing network status is not Rejected.")}</div>`
        }
        <p class="text-muted small">${__(
            "The same invoice number is sent again. Customer details are read from the Customer and its Address, so correct them there first. If the invoice itself is wrong, cancel it and use Amend instead."
        )}</p>
        <table class="table table-bordered table-sm small">
            ${row(__("Customer"), b.customer_name)}
            ${row(__("Peppol ID"), b.peppol_id)}
            ${row(__("Tax ID"), b.tax_id)}
            ${row(__("TIN"), b.tin)}
            ${row(__("Address"), b.address_text)}
            ${row(__("Current Document ID"), info.document_id)}
        </table>
        <p class="small">${links.join(" &middot; ")}</p>
        ${
            problems.length
                ? `<div class="alert alert-danger small"><b>${__("Fix these first:")}</b><br>${problems.join("<br>")}</div>`
                : `<div class="alert alert-success small">${__("No missing details found.")}</div>`
        }
        ${
            info.resubmit_count
                ? `<p class="text-muted small">${__("Resubmitted before: {0} time(s)", [info.resubmit_count])}</p>`
                : ""
        }`;
}

function einvoice_resubmit_dialog(frm) {
    const dialog = new frappe.ui.Dialog({
        title: __("Fix and Resubmit E-Invoice"),
        fields: [{ fieldname: "info", fieldtype: "HTML" }],
        primary_action_label: __("Resubmit E-Invoice"),
        primary_action() {
            // Ctrl+Enter runs this even when the button is greyed out.
            if (!dialog.__einv_can_resubmit) {
                return;
            }
            dialog.__einv_can_resubmit = false;
            dialog.disable_primary_action();
            frappe.call({
                method: EINV_RESUBMIT_METHOD + ".resubmit_einvoice",
                args: { doctype: frm.doctype, name: frm.doc.name },
                freeze: true,
                freeze_message: __("Resubmitting E-Invoice..."),
                callback(r) {
                    if (!r.exc && r.message) {
                        dialog.hide();
                        frappe.show_alert({ message: __("E-Invoice resubmitted"), indicator: "green" });
                    }
                    frm.reload_doc();
                },
                error() {
                    dialog.hide();
                    frm.reload_doc();
                },
            });
        },
        secondary_action_label: __("Check Again"),
        secondary_action() {
            load();
        },
    });
    // A dialog built per click stays in the DOM after hide: remove it.
    dialog.$wrapper.on("hidden.bs.modal", () => dialog.$wrapper.remove());
    const load = () =>
        frappe
            .call({
                method: EINV_RESUBMIT_METHOD + ".get_resubmit_info",
                args: { doctype: frm.doctype, name: frm.doc.name },
                freeze: true,
            })
            .then((r) => {
                const info = r.message || {};
                dialog.fields_dict.info.$wrapper.html(einvoice_resubmit_html(info));
                dialog.__einv_can_resubmit =
                    !(info.problems || []).length && !!(info.network || {}).resubmittable;
                if (dialog.__einv_can_resubmit) {
                    dialog.enable_primary_action();
                } else {
                    dialog.disable_primary_action();
                }
                dialog.show();
            });
    load();
}

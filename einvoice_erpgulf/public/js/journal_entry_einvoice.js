// E-invoice for a Credit Note Journal Entry (UAE). The section shows only on
// a Credit Note entry (not system generated) of a company with e-invoicing
// switched on. Sending happens on the server after submit; see
// countries/ae/providers/marmin/journal_entry.py.

const EINV_JE_METHOD = "einvoice_erpgulf.countries.ae.providers.marmin.journal_entry";
const EINV_JE_SECTIONS = ["custom_einvoice_section", "custom_einvoice_line_section"];

function einv_je_is_credit_note(frm) {
    return frm.doc.voucher_type === "Credit Note" && !cint(frm.doc.is_system_generated);
}

function einv_je_refresh(frm) {
    if (!frm.get_field("custom_einvoice_item")) {
        return;
    }
    einvoice_render_status_ribbon(frm);
    const apply = (enabled) => {
        const on = Boolean(enabled) && einv_je_is_credit_note(frm);
        frm.toggle_display(EINV_JE_SECTIONS, on);
        frm.toggle_reqd("custom_einvoice_item", on && frm.doc.docstatus === 0);
        // Read-only once submitted (Finance, 27 Nov 2026).
        const locked = frm.doc.docstatus !== 0;
        ["custom_einvoice_item", "custom_vat_category"].forEach((f) =>
            frm.set_df_property(f, "read_only", locked ? 1 : 0)
        );
        einv_je_buttons(frm, on);
        if (on) {
            einv_je_preview(frm);
        }
    };
    if (!frm.doc.company) {
        apply(false);
        return;
    }
    einvoice_ui_labels(frm.doc.company).then((labels) => {
        if (!(labels.country === "AE" && labels.einvoice_enabled)) {
            apply(false);
            return;
        }
        // A B2C customer gets no e-invoice (journal_entry.is_b2c_entry).
        const customer = einv_je_single_customer(frm);
        if (!customer) {
            apply(true);
            return;
        }
        frappe.db
            .get_value("Customer", customer, "custom_is_b2c_customer")
            .then((r) => apply(!cint((r.message || {}).custom_is_b2c_customer)));
    });
}

function einv_je_single_customer(frm) {
    const customers = new Set(
        (frm.doc.accounts || [])
            .filter((row) => row.party_type === "Customer" && row.party)
            .map((row) => row.party)
    );
    return customers.size === 1 ? [...customers][0] : null;
}

function einv_je_buttons(frm, on) {
    const group = __("E-Invoice");
    frm.remove_custom_button(__("Create E-Invoice"), group);
    frm.remove_custom_button(__("Get Status"), group);
    frm.remove_custom_button(__("PDF"), group);
    frm.remove_custom_button(__("Fix and Resubmit"), group);
    if (!on || frm.doc.docstatus !== 1) {
        return;
    }
    if (!einvoice_has_document_id(frm.doc)) {
        // No status = submitted before e-invoicing was switched on: never sent.
        if (frm.doc.custom_einvoice_status && frm.doc.custom_einvoice_status !== "Queued") {
            frm.add_custom_button(
                __("Create E-Invoice"),
                () => {
                    if (!frm.doc.custom_einvoice_item) {
                        frappe.msgprint(__("Select Item and save before creating the e-invoice."));
                        return;
                    }
                    frappe.call({
                        method: EINV_JE_METHOD + ".create_einvoice",
                        args: { name: frm.doc.name },
                        freeze: true,
                        freeze_message: __("Creating E-Invoice..."),
                        callback: () => frm.reload_doc(),
                        error: () => frm.reload_doc(),
                    });
                },
                group
            );
        }
        return;
    }
    einvoice_add_resubmit_button(frm);
    const reporting = (frm.doc.custom_reporting_status || "").toLowerCase();
    if (!["reported", "delivered", "rejected"].includes(reporting)) {
        frm.add_custom_button(
            __("Get Status"),
            () =>
                frappe.call({
                    method: EINV_JE_METHOD + ".refresh_status",
                    args: { name: frm.doc.name },
                    freeze: true,
                    freeze_message: __("Checking E-Invoice Status..."),
                    callback: () => frm.reload_doc(),
                }),
            group
        );
    }
    if (reporting === "reported" && !frm.doc.custom_document_pdf) {
        frm.add_custom_button(
            __("PDF"),
            () =>
                frappe.call({
                    method: "einvoice_erpgulf.core.attach.get_document_pdf",
                    args: { doctype: frm.doctype, invoice_name: frm.doc.name },
                    freeze: true,
                    freeze_message: __("Fetching E-Invoice PDF..."),
                    callback: () => frm.reload_doc(),
                }),
            group
        );
    }
}

function einv_je_preview(frm) {
    const field = frm.get_field("custom_einvoice_line_preview");
    if (!field) {
        return;
    }
    clearTimeout(frm.__einv_je_preview_timer);
    frm.__einv_je_preview_timer = setTimeout(() => {
        frappe
            .call({ method: EINV_JE_METHOD + ".get_preview", args: { doc: frm.doc } })
            .then((r) => field.$wrapper.html(einv_je_preview_html(r.message || {})));
    }, 300);
}

function einv_je_preview_html(p) {
    const esc = frappe.utils.escape_html;
    if (p.error) {
        return `<div class="text-muted small">${esc(p.error)}</div>`;
    }
    const money = (v) => format_currency(v || 0);
    const head = ["Item", "Customer", "Qty", "Rate", "VAT", "Total"]
        .map((h, i) => `<th class="${i > 1 ? "text-right" : ""}">${__(h)}</th>`)
        .join("");
    const item = p.item ? esc(p.item) : `<span class="text-muted">${__("Select Item")}</span>`;
    return (
        `<div class="small text-muted" style="margin-bottom:6px">${__("E-Invoice Line")} · ` +
        `${__("Reason")}: VD (${__("Volume Discount")}) · ${__("VAT Category")}: ${esc(p.vat_category || "")}</div>` +
        `<table class="table table-bordered table-sm" style="margin:0"><thead><tr>${head}</tr></thead><tbody><tr>` +
        `<td>${item}</td><td>${esc(p.customer || "")}${p.customer_name ? " · " + esc(p.customer_name) : ""}</td>` +
        `<td class="text-right">1</td><td class="text-right">${money(p.rate)}</td>` +
        `<td class="text-right">${money(p.vat)}</td><td class="text-right">${money(p.total)}</td>` +
        `</tr></tbody></table>`
    );
}

// Select Item options mapped to a ledger (Item > Credit Note Ledger; Finance
// point 6, 01 Dec 2026): {ledger: item} of the company, loaded once per company.
const einv_je_ledger_items = {};

async function einv_je_load_ledger_items(frm) {
    const company = frm.doc.company;
    if (!company) return {};
    if (!einv_je_ledger_items[company]) {
        einv_je_ledger_items[company] = await frappe.xcall(
            "einvoice_erpgulf.countries.ae.providers.marmin.credit_note_items.get_ledger_items",
            { company }
        );
    }
    return einv_je_ledger_items[company] || {};
}

// A mapped ledger in the Accounting Entries sets Select Item to its item
// (and Select Item sets its ledger, see einv_je_ledger_from_item).
async function einv_je_item_from_ledger(frm) {
    if (!einv_je_is_credit_note(frm) || frm.doc.docstatus !== 0 || !frm.get_field("custom_einvoice_item")) return;
    const mapping = await einv_je_load_ledger_items(frm);
    const items = [...new Set((frm.doc.accounts || []).map((r) => mapping[r.account]).filter(Boolean))];
    if (items.length === 1 && frm.doc.custom_einvoice_item !== items[0]) {
        await frm.set_value("custom_einvoice_item", items[0]);
        frappe.show_alert({ message: __("Select Item set to {0}", [items[0]]), indicator: "blue" });
    }
}

// Select Item sets or changes its ledger (the other direction of
// einv_je_item_from_ledger): the ledger is already there -> nothing; a row on
// another item's mapped ledger -> that row takes this ledger; otherwise the
// first row without an account, or a new row, gets it. Amounts, the customer
// row and VAT rows are never touched.
async function einv_je_ledger_from_item(frm) {
    if (!einv_je_is_credit_note(frm) || frm.doc.docstatus !== 0 || !frm.doc.custom_einvoice_item) return;
    const mapping = await einv_je_load_ledger_items(frm);
    const item = frm.doc.custom_einvoice_item;
    const ledger = Object.keys(mapping).find((l) => mapping[l] === item);
    const rows = frm.doc.accounts || [];
    const mapped_rows = rows.filter((r) => mapping[r.account] && mapping[r.account] !== item);
    if (!ledger) {
        if (mapped_rows.length) {
            frappe.show_alert({
                message: __("Ledger {0} goes with Select Item {1}; change the ledger or the item.", [
                    mapped_rows[0].account,
                    mapping[mapped_rows[0].account],
                ]),
                indicator: "orange",
            });
        }
        return;
    }
    if (rows.some((r) => r.account === ledger)) return;
    let row = mapped_rows[0] || rows.find((r) => !r.account);
    let message;
    if (mapped_rows[0]) {
        message = __("Ledger changed from {0} to {1} for {2}", [row.account, ledger, item]);
    } else {
        row = row || frm.add_child("accounts");
        message = __("Ledger {0} added for {1}", [ledger, item]);
    }
    await frappe.model.set_value(row.doctype, row.name, "account", ledger);
    frm.refresh_field("accounts");
    frappe.show_alert({ message, indicator: "blue" });
}

// Clearing Select Item clears the ledger it had put in (its mapped ledger):
// those rows keep their amounts and party, only the Account is emptied.
async function einv_je_clear_item_ledger(frm, previous_item) {
    if (!einv_je_is_credit_note(frm) || frm.doc.docstatus !== 0 || !previous_item) return;
    const mapping = await einv_je_load_ledger_items(frm);
    const ledger = Object.keys(mapping).find((l) => mapping[l] === previous_item);
    if (!ledger) return;
    const rows = (frm.doc.accounts || []).filter((r) => r.account === ledger);
    for (const row of rows) {
        await frappe.model.set_value(row.doctype, row.name, "account", "");
    }
    if (rows.length) {
        frm.refresh_field("accounts");
        frappe.show_alert({ message: __("Ledger {0} cleared with Select Item", [ledger]), indicator: "blue" });
    }
}

// On save: when the VAT amount (or the VAT Category) does not fit the entry,
// a confirmation pop-up shows the suggested values. Yes applies them before the
// save; Ignore saves the entry as it is (the submit check still applies).
function einv_je_vat_correction(frm) {
    if (!einv_je_is_credit_note(frm) || frm.doc.docstatus !== 0 || !frm.get_field("custom_einvoice_item")) {
        return;
    }
    return frappe
        .xcall(EINV_JE_METHOD + ".get_vat_correction", { doc: frm.doc })
        .then((fix) => {
            if (!fix) return;
            const money = (v) => format_currency(v, fix.currency);
            const esc = frappe.utils.escape_html;
            let rows = "";
            if (fix.category) {
                rows += `<tr><td>${__("VAT Category")}</td><td>${esc(fix.category[0] || __("(empty)"))}</td>` +
                    `<td><b>${esc(fix.category[1])}</b></td></tr>`;
            }
            (fix.rows || []).forEach((r) => {
                rows += `<tr><td>${esc(r.label)}</td><td class="text-right">${money(r.current)}</td>` +
                    `<td class="text-right"><b>${money(r.correct)}</b></td></tr>`;
            });
            const basis = (fix.rows || []).length
                ? `<p>${__("VAT is {0}% of the ledger amount {1}.", [fix.rate, money(fix.net)])}</p>`
                : "";
            const message =
                `<p>${__("The VAT on this credit note does not look right. Apply the suggested values?")}</p>` +
                `<table class="table table-bordered table-sm"><thead><tr><th></th><th>${__("Current")}</th>` +
                `<th>${__("Suggested")}</th></tr></thead><tbody>${rows}</tbody></table>` +
                basis;
            return new Promise((resolve) => {
                let answered = false;
                const dialog = frappe.confirm(
                    message,
                    async () => {
                        answered = true;
                        for (const r of fix.rows || []) {
                            const row = (frm.doc.accounts || []).find((x) => x.name === r.row);
                            if (row) await frappe.model.set_value(row.doctype, row.name, r.field, r.correct);
                        }
                        if (fix.category) await frm.set_value("custom_vat_category", fix.category[1]);
                        frm.refresh_field("accounts");
                        resolve();
                    },
                    () => {
                        if (answered) return;
                        answered = true;
                        // Logged as a comment once the save has gone through.
                        frm.einv_je_vat_ignored = true;
                        resolve();
                    }
                );
                if (dialog) {
                    dialog.set_title(__("Correct the VAT?"));
                    dialog.set_secondary_action_label(__("Ignore"));
                }
            });
        });
}

frappe.ui.form.on("Journal Entry", {
    setup(frm) {
        // Select Item is usually chosen first (the section sits above the
        // Accounting Entries), so every Credit Note Services item is offered.
        // Once the entry has a mapped ledger, only that ledger's item is; the
        // submit check stops any other wrong pair.
        frm.set_query("custom_einvoice_item", () => {
            const filters = { is_stock_item: 0, disabled: 0, item_group: "Credit Note Services" };
            const mapping = einv_je_ledger_items[frm.doc.company];
            if (mapping) {
                const own = [...new Set((frm.doc.accounts || []).map((r) => mapping[r.account]).filter(Boolean))];
                if (own.length) {
                    filters.name = ["in", own];
                }
            }
            return { filters };
        });
        if (!window.einv_je_listener_added) {
            window.einv_je_listener_added = true;
            frappe.realtime.on("einvoice_send_finished", (data) => {
                const f = window.cur_frm;
                if (f && data && data.doctype === "Journal Entry" && f.doctype === "Journal Entry" &&
                    f.doc.name === data.name && !f.is_dirty()) {
                    f.reload_doc();
                }
            });
        }
    },
    refresh: (frm) => {
        einv_je_refresh(frm);
        einv_je_load_ledger_items(frm);
        frm.einv_je_item = frm.doc.custom_einvoice_item || "";
    },
    validate: (frm) => {
        frm.einv_je_vat_ignored = false;
        return einv_je_vat_correction(frm);
    },
    // Ignore in the correction pop-up -> comment "Correction Suggestions ignored".
    after_save: (frm) => {
        if (!frm.einv_je_vat_ignored) return;
        frm.einv_je_vat_ignored = false;
        frappe
            .xcall(EINV_JE_METHOD + ".log_ignored_vat_correction", { name: frm.doc.name })
            .then(() => frm.reload_doc());
    },
    voucher_type: einv_je_refresh,
    company: (frm) => {
        einv_je_refresh(frm);
        einv_je_load_ledger_items(frm);
    },
    custom_einvoice_item: async (frm) => {
        const previous = frm.einv_je_item || "";
        frm.einv_je_item = frm.doc.custom_einvoice_item || "";
        if (frm.doc.custom_einvoice_item) {
            await einv_je_ledger_from_item(frm);
        } else {
            await einv_je_clear_item_ledger(frm, previous);
        }
        einv_je_preview(frm);
    },
    custom_vat_category: einv_je_preview,
});

frappe.ui.form.on("Journal Entry Account", {
    debit_in_account_currency: (frm) => einv_je_is_credit_note(frm) && einv_je_preview(frm),
    credit_in_account_currency: (frm) => einv_je_is_credit_note(frm) && einv_je_preview(frm),
    party: (frm) => {
        if (!einv_je_is_credit_note(frm)) return;
        einv_je_refresh(frm);
    },
    account: async (frm) => {
        if (!einv_je_is_credit_note(frm)) return;
        await einv_je_item_from_ledger(frm);
        einv_je_preview(frm);
    },
    accounts_remove: (frm) => einv_je_is_credit_note(frm) && einv_je_preview(frm),
});

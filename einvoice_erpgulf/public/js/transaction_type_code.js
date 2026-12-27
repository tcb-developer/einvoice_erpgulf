// Sales Invoice: show the Transaction Type Code (Marmin profile_execution_id)
// live while Transaction Types are picked. The server sets the same value on
// save (countries/ae/transaction_types.py), so this is display only. A new
// invoice starts with the customer's Transaction Types. On submit the user
// confirms the code (before_submit pop-up).
(() => {
    const TABLE = "custom_einvoice_transaction_types";
    const CODE = "custom_einvoice_transaction_type_code";
    const OLD = "custom_invoice_transaction_type_code";
    // Set by the server on save (Jebel Ali rule; foreign Billing Address and
    // zero rated), never picked by hand: see set_auto_transaction_types.
    const AUTO = ["Free Trade Zone", "Exports"];
    let positions = null;

    const load_positions = async () => {
        if (positions) return positions;
        const rows = await frappe.db.get_list("E-Invoice Transaction Type", {
            fields: ["name", "position"],
            limit: 20,
        });
        positions = {};
        rows.forEach((r) => (positions[r.name] = r.position));
        return positions;
    };

    const show_code = async (frm) => {
        if (!frm.fields_dict[CODE] || !frm.fields_dict[TABLE]) return;
        const pos = await load_positions();
        const bits = "00000000".split("");
        (frm.doc[OLD] || "").split(":")[0].trim().split("").forEach((c, i) => {
            if (c === "1" && i < 8) bits[i] = "1";
        });
        (frm.doc[TABLE] || []).forEach((row) => {
            const p = pos[row.transaction_type];
            if (p >= 1 && p <= 8) bits[p - 1] = "1";
        });
        const code = bits.join("");
        if (frm.doc[CODE] !== code) {
            // Direct assignment: showing the code must not mark the form unsaved.
            frm.doc[CODE] = code;
            frm.refresh_field(CODE);
        }
    };

    // Finance, 30 Nov 2026: until the system can tell the nature of the
    // transaction, the user confirms the Transaction Type Code on submit.
    // Submit goes ahead only on Yes; No or closing the pop-up stops it.
    // Names of the Transaction Types behind a code, in code order: every "1"
    // at place N is the Transaction Type with position N.
    const type_names = (code) => {
        const by_position = {};
        Object.entries(positions || {}).forEach(([name, p]) => (by_position[p] = name));
        return code
            .split("")
            .map((c, i) => (c === "1" ? by_position[i + 1] : null))
            .filter(Boolean);
    };

    const confirm_code = async (frm) => {
        if (!frm.fields_dict[CODE] || !frm.doc.company) return;
        const r = await frappe.db.get_value("Company", frm.doc.company, "custom_einvoice_enabled");
        if (!cint(r && r.message && r.message.custom_einvoice_enabled)) return;
        await show_code(frm);
        const code = frm.doc[CODE] || "00000000";
        const message =
            __("Please ensure you've selected the correct Transaction Type Code. Current selected value is '{0}'.", [
                frappe.utils.escape_html(code),
            ]) +
            "<br><br>" +
            __("Selected Transaction Types: {0}", [
                `<b>${frappe.utils.escape_html(type_names(code).join(", ") || __("None"))}</b>`,
            ]);
        return new Promise((resolve) => {
            let answered = false;
            frappe.confirm(
                message,
                () => {
                    answered = true;
                    resolve();
                },
                () => {
                    if (answered) return;
                    answered = true;
                    frappe.validated = false;
                    resolve();
                }
            );
        });
    };

    // A new invoice starts with the customer's Transaction Types (Customer >
    // E-Invoice Transaction Types, e.g. Deemed Supply for a Gifts & Promotions
    // customer). The server does the same on save for invoices made from a
    // Delivery Note or Sales Order.
    const customer_types = async (frm, replace) => {
        if (!frm.is_new() || !frm.doc.customer || !frm.fields_dict[TABLE]) return;
        if (!replace && (frm.doc[TABLE] || []).length) return;
        const names = await frappe.xcall(
            "einvoice_erpgulf.countries.ae.transaction_types.get_customer_transaction_types",
            { customer: frm.doc.customer }
        );
        frm.clear_table(TABLE);
        (names || [])
            .filter((name) => !AUTO.includes(name))
            .forEach((name) => frm.add_child(TABLE, { transaction_type: name }));
        frm.refresh_field(TABLE);
        await show_code(frm);
    };

    frappe.ui.form.on("Sales Invoice", {
        setup: (frm) => {
            frm.set_query(TABLE, () => ({ filters: { name: ["not in", AUTO] } }));
        },
        refresh: async (frm) => {
            await customer_types(frm, false);
            await show_code(frm);
        },
        customer: (frm) => customer_types(frm, true),
        [TABLE]: show_code,
        [OLD]: show_code,
        before_submit: confirm_code,
    });
})();

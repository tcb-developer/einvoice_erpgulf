frappe.ui.form.on("Sales Invoice", {
    refresh(frm) {

        frm.clear_custom_buttons();
        if (frm.doc.docstatus !== 1 || !frm.doc.company) {
            return;
        }
        // Sending and the failure email are only for a company with
        // e-invoicing switched on.
        const name = frm.doc.name;
        einvoice_ui_labels(frm.doc.company).then((labels) => {
            if (!labels.einvoice_enabled || frm.doc.name !== name) {
                return;
            }
            add_send_invoice_button(frm);
            einvoice_add_resubmit_button(frm);
            add_send_anyway_button(frm, labels);
            add_failure_email_button(frm);
        });
    }
});

// An invoice submitted before e-invoicing was switched on still has the
// field defaults (Not Submitted, no attempt, no retry time, no answer): it is
// never sent. Same rule as entered_einvoicing() in core/submit_sales.py.
function einvoice_entered(doc) {
    return (
        ["Queued", "Success"].includes(doc.custom_einvoice_status) ||
        cint(doc.custom_einvoice_send_attempts) > 0 ||
        !!doc.custom_einvoice_next_retry ||
        einvoice_has_document_id(doc) ||
        !!(doc.custom_submit_response || "").trim()
    );
}

function add_send_invoice_button(frm) {
    if (!einvoice_entered(frm.doc)) {
        return;
    }
    // Rejected after it was sent: never sent again from here; Fix and
    // Resubmit (einvoice_resubmit.js) or Cancel and Amend.
    if (frm.doc.custom_einvoice_status === "Rejected") {
        return;
    }
    if (
        frm.doc.custom_einvoice_status !== "Not Submitted" &&
        !["failed", "rejected"].includes((frm.doc.custom_reporting_status || "").toLowerCase())
    ) {
        return;
    }
    frm.add_custom_button(
        __("Send Invoice"),
        () => {

            frm.call({
                method: "einvoice_erpgulf.core.submit_sales.generate_and_send_einvoice",
                args: {
                    doc: frm.doc
                },
                freeze: true,
                freeze_message: __("Generating and sending E-Invoice..."),
                callback(r) {
                    if (!r.exc) {
                        const result = (r.message || {}).result;
                        if (result === "sent" || result === "already_at_provider") {
                            frappe.msgprint(__("E-Invoice processed successfully"));
                        }
                        frm.reload_doc();
                    }
                }
            });

        },
        __("E-Invoice")
    );
}

// Send Anyway (System Manager only): an invoice submitted while e-invoicing
// was off is never sent by the normal rules; this sends it once, after a
// confirmation. Only for a Posting Date on or after the E-Invoice Starting
// Date. Server: core/submit_sales.py send_einvoice_anyway.
function add_send_anyway_button(frm, labels) {
    const is_manager = frappe.session.user === "Administrator" || frappe.user.has_role("System Manager");
    if (!is_manager || einvoice_entered(frm.doc)) {
        return;
    }
    const start = (labels || {}).einvoice_start_date;
    if (start && (frm.doc.posting_date || "") < start) {
        return;
    }
    if ((frm.doc.custom_einvoice_status || "Not Submitted") !== "Not Submitted") {
        return;
    }
    frm.add_custom_button(
        __("Send Anyway"),
        () => {
            frappe.warn(
                __("Send this invoice for e-invoicing?"),
                __(
                    "Sales Invoice {0} was submitted while e-invoicing was switched off, so it was never sent. Send Anyway creates its e-invoice now and sends it to the e-invoicing network. Once it is accepted it cannot be withdrawn.",
                    [frappe.utils.escape_html(frm.doc.name)]
                ),
                () => {
                    frappe.call({
                        method: "einvoice_erpgulf.core.submit_sales.send_einvoice_anyway",
                        args: { invoice_name: frm.doc.name },
                        freeze: true,
                        freeze_message: __("Generating and sending E-Invoice..."),
                        callback(r) {
                            if (!r.exc) {
                                const result = (r.message || {}).result;
                                if (result === "sent" || result === "already_at_provider") {
                                    frappe.msgprint(__("E-Invoice processed successfully"));
                                }
                                frm.reload_doc();
                            }
                        },
                    });
                },
                __("Send Anyway")
            );
        },
        __("E-Invoice")
    );
}

// Hourly failed e-invoice email: a System Manager can stop (or restart)
// listing this invoice in it.
function add_failure_email_button(frm) {
    const is_manager = frappe.session.user === "Administrator" || frappe.user.has_role("System Manager");
    if (!is_manager || frm.doc.docstatus !== 1) return;

    const excluded = !!frm.doc.custom_einvoice_exclude_failure_email;
    const failing =
        (["Not Submitted", "Queued"].includes(frm.doc.custom_einvoice_status) && einvoice_entered(frm.doc)) ||
        ["failed", "rejected"].includes((frm.doc.custom_reporting_status || "").toLowerCase());
    if (!excluded && !failing) return;

    const label = excluded ? __("Include in Failure Email") : __("Exclude from Failure Email");
    const question = excluded
        ? __("List this invoice again in the hourly failed e-invoice email?")
        : __("Stop listing this invoice in the hourly failed e-invoice email?");

    frm.add_custom_button(
        label,
        () => {
            frappe.confirm(question, () => {
                frappe.call({
                    method: "einvoice_erpgulf.core.failure_notification.set_failure_email_exclusion",
                    args: { invoice_name: frm.doc.name, exclude: excluded ? 0 : 1 },
                    freeze: true,
                    callback(r) {
                        if (!r.exc) {
                            frappe.show_alert({
                                message: r.message
                                    ? __("Excluded from the failure email")
                                    : __("Included in the failure email"),
                                indicator: "green",
                            });
                            frm.reload_doc();
                        }
                    },
                });
            });
        },
        __("E-Invoice")
    );
}
frappe.ui.form.on("Sales Invoice", {
    refresh: function (frm) {
        // Only an invoice that has a Document ID can be asked for its status
        // (a queued or failed send has none yet).
        if (!frm.doc.__islocal && einvoice_has_document_id(frm.doc)) {

            // Hide Get Document Status once reported
            // const is_reported = (frm.doc.custom_reporting_status || "").toLowerCase() === "reported";
            const is_reported = ["reported", "rejected", "delivered"].includes(
                (frm.doc.custom_reporting_status || "").toLowerCase()
            );
            if (!is_reported) {
                frm.add_custom_button(__('Get Document Status'), function () {
                    frappe.call({
                        method: "einvoice_erpgulf.core.verify_token.get_document_status",
                        args: {
                            invoice_name: frm.doc.name
                        },
                        freeze: true,
                        freeze_message: __("Checking Document Status..."),
                        callback: function (r) {
                            if (r.message) {
                                const envelope = r.message;
                                const httpStatus =
                                    envelope && typeof envelope === "object" && "http_status" in envelope
                                        ? envelope.http_status
                                        : undefined;
                                const res =
                                    envelope && typeof envelope === "object" && "response" in envelope
                                        ? envelope.response
                                        : envelope;
                                const isArray = Array.isArray(res);
                                const isObject = res && typeof res === "object" && !isArray;
                                const primary = isArray ? (res[res.length - 1] || {}) : (isObject ? res : {});
                                const nested = (primary && typeof primary === "object" && primary.data && typeof primary.data === "object")
                                    ? primary.data
                                    : {};

                                const documentId = nested.id ?? primary.id ?? primary.uuid ?? "-";

                                // API call result, shown as before (e.g. "success")
                                const status = primary.status ?? nested.status ?? "-";

                                // Normalised by each ASP's adapter on the server: pending / reported / rejected / failed
                                const STATUS_TEXT = { 1: "pending", 2: "reported", 3: "rejected", 4: "failed" };
                                const reportingStatus =
                                    envelope.reporting_status ?? nested.reporting_status ?? primary.reporting_status ??
                                    STATUS_TEXT[primary.status] ?? frm.doc.custom_reporting_status ?? "-";
                                const reporting = String(reportingStatus).toLowerCase();

                                const rawJson = frappe.utils.escape_html(JSON.stringify(res, null, 2));

                                const isHttpSuccess =
                                    typeof httpStatus === "number" && httpStatus >= 200 && httpStatus < 300;
                                const indicator = !isHttpSuccess || ["rejected", "failed"].includes(reporting)
                                    ? "red"
                                    : (["reported", "delivered"].includes(reporting) ? "green" : "orange");

                                const html = `
                                    <p><b>HTTP Status:</b> ${frappe.utils.escape_html(String(httpStatus ?? "-"))}</p>
                                    <p><b>Document ID:</b> ${frappe.utils.escape_html(String(documentId))}</p>
                                    <p><b>Status:</b> ${frappe.utils.escape_html(String(status))}</p>
                                    <p><b>Reporting Status:</b> ${frappe.utils.escape_html(String(reportingStatus))}</p>
                                    <p style="margin-top:12px;"><b>Response</b></p>
                                    <pre style="white-space:pre-wrap;background:#f6f8fa;padding:12px;border-radius:6px;max-height:400px;overflow:auto;font-size:12px;">${rawJson}</pre>
                                `;

                                frappe.msgprint({
                                    title: __("Document Status"),
                                    message: html,
                                    indicator: indicator,
                                    wide: true
                                });

                                frm.reload_doc();
                            }
                        }
                    });
                });
            }

            // Hide XML / PDF buttons if already attached
            const attachments = (frm.get_docinfo() && frm.get_docinfo().attachments) || [];
            const is_rejected = (frm.doc.custom_reporting_status || "").toLowerCase() === "rejected";
            const has_ext = (ext) => attachments.some(a =>
                ((a.file_name || a.file_url || "").toLowerCase()).endsWith(ext)
            );
            const has_xml = has_ext(".xml");
            const has_pdf = has_ext(".pdf");

            if (!has_xml && !is_rejected) {
                frm.add_custom_button(__('XML'), function () {
                    frappe.call({
                        method: "einvoice_erpgulf.core.attach.get_document_xml",
                        args: {
                            doctype: "Sales Invoice",
                            invoice_name: frm.doc.name
                        },
                        freeze: true,
                        freeze_message: __("Fetching Document XML..."),
                        callback: function (r) {
                            if (r.message && r.message.file_url) {
                                frappe.msgprint({
                                    title: __("Document XML"),
                                    message: `<p>XML fetched and attached to this invoice.</p><p><a href="${r.message.file_url}" target="_blank">${__("Open XML")}</a></p>`,
                                    indicator: "green"
                                });
                                frm.reload_doc();
                            }
                        }
                    });
                }, __('Get Document'));
            }

            if (!has_pdf && !is_rejected) {
                frm.add_custom_button(__('PDF'), function () {
                    frappe.call({
                        method: "einvoice_erpgulf.core.attach.get_document_pdf",
                        args: {
                            doctype: "Sales Invoice",
                            invoice_name: frm.doc.name
                        },
                        freeze: true,
                        freeze_message: __("Fetching Document PDF..."),
                        callback: function (r) {
                            if (r.message && r.message.file_url) {
                                frappe.msgprint({
                                    title: __("Document PDF"),
                                    message: `<p>PDF fetched and attached to this invoice.</p><p><a href="${r.message.file_url}" target="_blank">${__("Open PDF")}</a></p>`,
                                    indicator: "green"
                                });
                                frm.reload_doc();
                            }
                        }
                    });
                }, __('Get Document'));
            }
        }
    }
});

frappe.ui.form.on("Sales Invoice", {
    refresh(frm) {
        toggle_return_against_field(frm);
    },

    company(frm) {
        toggle_return_against_field(frm);
    },

    is_return(frm) {
        toggle_return_against_field(frm);
    }
});

function toggle_return_against_field(frm) {
    if (!frm.doc.company) {
        frm.set_df_property("custom_return_against_for_zatca", "hidden", 1);
        return;
    }

    frappe.db.get_value(
        "Company",
        frm.doc.company,
        "custom_allow_creditnote_without_original_invoice_in_the_system"
    ).then((r) => {
        const show_field =
            frm.doc.is_return == 1 &&
            cint(r.message.custom_allow_creditnote_without_original_invoice_in_the_system) == 1;

        frm.set_df_property(
            "custom_return_against_for_zatca",
            "hidden",
            !show_field
        );
    });
}

// The background send (on submit, or an automatic retry) tells an open form
// when it has finished, so the status and ribbon update without a manual reload.
frappe.ui.form.on("Sales Invoice", {
    setup() {
        if (window.einvoice_send_listener_added) {
            return;
        }
        window.einvoice_send_listener_added = true;
        frappe.realtime.on("einvoice_send_finished", (data) => {
            const frm = window.cur_frm;
            if (
                frm &&
                frm.doctype === "Sales Invoice" &&
                data &&
                frm.doc.name === data.name &&
                !frm.is_dirty()
            ) {
                frm.reload_doc();
            }
        });
    },
});

"""Common e-invoice status sync: every country, every provider."""

import json
import frappe
from einvoice_erpgulf.core.provider_settings import get_active_provider_settings
from einvoice_erpgulf.core.registry import einvoice_enabled_companies, get_adapter

INVOICE_DOCTYPES = ("Sales Invoice", "Purchase Invoice")
DEFAULT_FINAL_STATUSES = ("reported", "delivered", "rejected", "failed")
SYNC_LOOKBACK_DAYS = 7
SYNC_BATCH_SIZE = 50
# Default Document ID of a Sales / Purchase Invoice that was never sent: no
# status to ask for (it filled the Error Log with "Submit response not
# found in Invoice" every 5 minutes, 29 Dec 2026).
NO_DOCUMENT_ID = "Not Submitted"

# E-Invoice Status of a sent invoice the network rejected afterwards (for
# Marmin: delivery to the buyer failed and the FTA tax data was withdrawn).
# Before 22 Dec 2026 such an invoice kept "Success".
EINVOICE_STATUS_SENT = "Success"
EINVOICE_STATUS_REJECTED = "Rejected"


def _flag(adapter, name, default):
    return getattr(adapter, name, default)


def _final_statuses(adapter):
    """Adapter flag first, then the country profile, then the default."""
    profile_default = getattr(getattr(adapter, "profile", None), "final_reporting_statuses", DEFAULT_FINAL_STATUSES)
    return tuple(s.lower() for s in _flag(adapter, "FINAL_REPORTING_STATUSES", profile_default))


def _adapter_for(doc):
    return get_adapter(get_active_provider_settings(doc.company))


def attach_missing_documents(doctype, invoice_name):
    """Fetch only the XML / PDF this invoice doesn't have yet. attach.py
    logs failures to the Error Log; here they are swallowed (and their popup
    messages dropped) so a sync, poll or webhook is never interrupted."""
    from einvoice_erpgulf.core.attach import get_document_pdf, get_document_xml

    current = frappe.db.get_value(
        doctype, invoice_name, ["custom_document_xml", "custom_document_pdf"], as_dict=True
    ) or {}

    for attached_field, fetch_fn in (
        ("custom_document_xml", get_document_xml),
        ("custom_document_pdf", get_document_pdf),
    ):
        if current.get(attached_field):
            continue
        messages_before = len(frappe.local.message_log)
        try:
            fetch_fn(doctype, invoice_name)
        except Exception:
            del frappe.local.message_log[messages_before:]


def set_reporting_status(doctype, name, status, status_response=None):
    """Store a reporting status (lower case) from a status check or webhook,
    with the provider's status response when given. A sent e-invoice that is
    now rejected also gets E-Invoice Status "Rejected", so it no longer reads
    as a success. Sales Invoice and Credit Note Journal Entry. No commit."""
    status = (status or "").strip().lower()
    if not status:
        return
    values = {"custom_reporting_status": status}
    if status_response is not None:
        values["custom_document_status_response"] = json.dumps(status_response, default=str)
    einvoice_status = frappe.db.get_value(doctype, name, "custom_einvoice_status")
    if status == "rejected" and einvoice_status == EINVOICE_STATUS_SENT:
        values["custom_einvoice_status"] = EINVOICE_STATUS_REJECTED
    frappe.db.set_value(doctype, name, values)


def refresh_invoice_status(doctype, invoice_name):
    """Same steps as the Get Status button: ask the adapter, store the
    response, set custom_reporting_status. Once reported, attach any missing
    XML / PDF. Returns the status (lower case) or None."""
    doc = frappe.get_doc(doctype, invoice_name)
    adapter = _adapter_for(doc)

    result = adapter.get_document_status(doctype, doc)
    if isinstance(result, dict) and "http_status" in result:
        body = result.get("response")
    else:
        body = result

    doc.db_set("custom_document_status_response", json.dumps(body, default=str), update_modified=False)

    status = result.get("reporting_status") if isinstance(result, dict) else None
    if not status:
        status = adapter.get_status_from_document_status(body)
    status = (status or "").strip().lower() or None

    if status and status != (doc.get("custom_reporting_status") or "").lower():
        doc.db_set("custom_reporting_status", status)
    if status == "rejected" and doc.get("custom_einvoice_status") == EINVOICE_STATUS_SENT:
        doc.db_set("custom_einvoice_status", EINVOICE_STATUS_REJECTED)

    if status == "reported" and _flag(adapter, "ATTACH_DOCUMENTS_IN_SYNC", True):
        attach_missing_documents(doctype, invoice_name)

    frappe.db.commit()  # nosemgrep: frappe-manual-commit
    return status


def sync_pending_invoices():
    """Scheduled every 5 minutes (hooks.py). For every ASP: submitted
    invoices from the last SYNC_LOOKBACK_DAYS days that have a Document ID
    (not the "Not Submitted" default) and are not final yet, or are still
    missing XML / PDF. Only companies with e-invoicing switched on, and
    Purchase Invoices only where "Send Purchase Invoices for E-Invoicing" is
    ticked: nothing is asked for the others."""
    from einvoice_erpgulf.core.validation import purchase_einvoicing_enabled

    companies = einvoice_enabled_companies()
    if not companies:
        return
    purchase_companies = [company for company in companies if purchase_einvoicing_enabled(company)]
    since = frappe.utils.add_days(frappe.utils.nowdate(), -SYNC_LOOKBACK_DAYS)

    doctypes = INVOICE_DOCTYPES
    if frappe.db.has_column("Journal Entry", "custom_document_id"):
        doctypes = doctypes + ("Journal Entry",)  # Credit Note Journal Entries (UAE)

    for doctype in doctypes:
        doctype_companies = purchase_companies if doctype == "Purchase Invoice" else companies
        if not doctype_companies:
            continue
        rows = frappe.get_all(
            doctype,
            filters=[
                [doctype, "docstatus", "=", 1],
                [doctype, "company", "in", doctype_companies],
                [doctype, "custom_document_id", "is", "set"],
                [doctype, "custom_document_id", "!=", NO_DOCUMENT_ID],
                [doctype, "posting_date", ">=", since],
            ],
            or_filters=[
                [doctype, "custom_reporting_status", "is", "not set"],
                [doctype, "custom_reporting_status", "not in", list(DEFAULT_FINAL_STATUSES)],
                [doctype, "custom_document_xml", "is", "not set"],
                [doctype, "custom_document_pdf", "is", "not set"],
            ],
            fields=["name", "custom_reporting_status", "custom_document_xml", "custom_document_pdf"],
            order_by="modified asc",
            limit=SYNC_BATCH_SIZE,
        )

        for row in rows:
            try:
                doc = frappe.get_doc(doctype, row.name)
                adapter = _adapter_for(doc)
                if not _flag(adapter, "STATUS_SYNC_ENABLED", True):
                    continue

                status = (row.custom_reporting_status or "").lower()
                if status in _final_statuses(adapter):
                    # Final already. Only a reported invoice can still be
                    # waiting for its XML / PDF; rejected / failed never get one.
                    if status != "reported":
                        continue
                    if _flag(adapter, "ATTACH_DOCUMENTS_IN_SYNC", True):
                        attach_missing_documents(doctype, row.name)
                        frappe.db.commit()  # nosemgrep: frappe-manual-commit
                        continue
                    # This adapter attaches files inside get_document_status.

                refresh_invoice_status(doctype, row.name)
            except Exception:
                frappe.db.rollback()
                frappe.log_error(frappe.get_traceback(), f"E-Invoice Status Sync Error - {row.name}")

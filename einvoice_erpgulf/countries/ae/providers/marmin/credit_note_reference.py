"""The original invoice(s) a sales credit note corrects, for its e-invoice.

Marmin wants every credit note to name the invoice(s) it corrects in
``billing_reference`` (invoice number and date). A credit note made from a
Return Delivery Note has no Return Against set (ERPNext does not copy it),
so the invoice is found from the documents the credit note came from:

1. Return Against, when set.
2. The Return Delivery Note: each credit note line points at a return DN
   line, which points at the original DN line; the invoice that billed that
   DN line is the original invoice.
3. The Sales Return Request the credit note was made for: the invoices
   picked on the request.
4. The Sales Order line: the invoice that billed it, only where exactly one
   invoice did.
5. SRR 2023 method (SRR -> Stock Reconciliation -> Delivery Note -> Return
   Delivery Note -> Credit Note): the Delivery Note is a new one that was
   never invoiced, so steps 2-4 find nothing. The original invoice number
   typed on the SRR (Invoice No) is used: carried to the credit note's SRR
   Invoice No, else read from the SRR directly (Finance, 04 Dec 2026).
   An invoice in the system gives number and date; an older invoice that is
   not in the system gives its number only (PINT AE ibr-055-ae needs the
   preceding invoice number; the date is optional; Marmin sandbox accepted
   it, 04 Dec 2026).

Only submitted, non-return invoices of the same company and customer are
kept. Nothing here changes the credit note or the books: the result is used
only in the e-invoice payload.
"""

import re

import frappe
from frappe.utils import cint


def original_invoices(doc):
    """Original invoices of a return Sales Invoice, oldest first, as
    frappe._dict(name, posting_date). Empty list when none is found."""
    if doc.get("return_against"):
        names = [doc.return_against]
    else:
        names = (
            _from_return_delivery_notes(doc)
            or _from_sales_return_request(doc)
            or _from_sales_orders(doc)
        )
    found = _valid_invoices(doc, names)
    if not found and not doc.get("return_against"):
        found = _valid_invoices(doc, srr_invoice_numbers(doc))
    return found


def original_invoice_references(doc):
    """billing_reference entries for the e-invoice: [{"id", "issue_date"}]
    for the original invoices in the system, else [{"id"}] for the SRR
    Invoice No(s) that are not in the system (older invoices). An SRR number
    that is in the system but for another customer or company is not used."""
    found = original_invoices(doc)
    if found:
        return [{"id": inv.name, "issue_date": str(inv.posting_date)} for inv in found]
    if doc.get("return_against"):
        return []
    return [{"id": number} for number in srr_invoice_numbers(doc) if not frappe.db.exists("Sales Invoice", number)]


SRR_FIELD = "custom_srr_invoice_no"
INVOICE_NO_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9/_.-]*[A-Za-z0-9]|[A-Za-z0-9]")


def clean_invoice_numbers(text):
    """'INV-2026-00192- ' -> ['INV-2026-00192']; several numbers may be
    separated by commas, semicolons, slashes with spaces or spaces."""
    return list(dict.fromkeys(INVOICE_NO_RE.findall(text or "")))


def srr_name(doc):
    """The Sales Return Request of a credit note: its own Sales Return Id,
    else the Return Delivery Note's, else that Delivery Note's original's."""
    name = (doc.get("custom_sales_return_id") or "").strip()
    if name:
        return name
    for dn in sorted({row.get("delivery_note") for row in doc.get("items") or [] if row.get("delivery_note")}):
        values = frappe.db.get_value("Delivery Note", dn, ["custom_sales_return_id", "return_against"], as_dict=True) or {}
        name = (values.get("custom_sales_return_id") or "").strip()
        if not name and values.get("return_against"):
            name = (frappe.db.get_value("Delivery Note", values.return_against, "custom_sales_return_id") or "").strip()
        if name:
            return name
    return ""


def srr_invoice_no(doc):
    """The SRR's Invoice No (free text) for this credit note, or ""."""
    name = srr_name(doc)
    if not name or not frappe.db.exists("DocType", "Sales Return Request"):
        return ""
    return (frappe.db.get_value("Sales Return Request", name, "invoice_no") or "").strip()


def srr_invoice_numbers(doc):
    """Invoice numbers from the credit note's SRR Invoice No, else from the
    SRR directly (a credit note made before the field existed)."""
    return clean_invoice_numbers(doc.get(SRR_FIELD) or srr_invoice_no(doc))


def fill_srr_invoice_no(doc, method=None):
    """Sales Invoice before_validate: a credit note made through an SRR
    carries the SRR's Invoice No (Finance, 04 Dec 2026). A value already
    there (e.g. corrected by hand) is kept."""
    if not cint(doc.get("is_return")) or not doc.meta.has_field(SRR_FIELD) or doc.get(SRR_FIELD):
        return
    value = srr_invoice_no(doc)
    if value:
        doc.set(SRR_FIELD, value)


GOODS_RETURNED_REASON = "DL8.61.1.D"


def goods_returned(doc):
    """True when the credit note records goods coming back: made from a
    Return Delivery Note or a Sales Return Request, or updating stock itself."""
    return bool(
        doc.get("update_stock")
        or doc.get("custom_sales_return_id")
        or any(row.get("dn_detail") for row in doc.get("items") or [])
    )


def _row_values(doc, fieldname):
    return sorted({row.get(fieldname) for row in doc.get("items") or [] if row.get(fieldname)})


def _from_return_delivery_notes(doc):
    rows = _row_values(doc, "dn_detail")
    if not rows:
        return []
    return frappe.db.sql_list(
        """
        select distinct oi.parent
        from `tabDelivery Note Item` rdi
        join `tabSales Invoice Item` oi on oi.dn_detail = rdi.dn_detail and oi.docstatus = 1
        where rdi.name in %(rows)s and ifnull(rdi.dn_detail, '') != ''
        """,
        {"rows": rows},
    )


def _from_sales_return_request(doc):
    request = doc.get("custom_sales_return_id")
    if not request or not frappe.db.exists("DocType", "Sales Return Request"):
        return []
    names = frappe.get_all(
        "Sales Return Request Item",
        filters={
            "parent": request,
            "parenttype": "Sales Return Request",
            "reference_voucher_type": "Sales Invoice",
            "reference_voucher": ["is", "set"],
        },
        pluck="reference_voucher",
    )
    header = frappe.db.get_value("Sales Return Request", request, ["voucher_type", "voucher"], as_dict=True)
    if header and header.voucher_type == "Sales Invoice" and header.voucher:
        names.append(header.voucher)
    return sorted(set(names))


def _from_sales_orders(doc):
    rows = _row_values(doc, "so_detail")
    if not rows:
        return []
    billed = frappe.db.sql(
        """
        select oi.so_detail, oi.parent
        from `tabSales Invoice Item` oi
        join `tabSales Invoice` si on si.name = oi.parent
        where oi.so_detail in %(rows)s and oi.docstatus = 1 and si.is_return = 0
        """,
        {"rows": rows},
        as_dict=True,
    )
    by_line = {}
    for row in billed:
        by_line.setdefault(row.so_detail, set()).add(row.parent)
    # A Sales Order line billed by several invoices is ambiguous: skip it.
    return sorted({next(iter(p)) for p in by_line.values() if len(p) == 1})


def _valid_invoices(doc, names):
    names = [n for n in names if n and n != doc.name]
    if not names:
        return []
    return frappe.get_all(
        "Sales Invoice",
        filters={
            "name": ["in", names],
            "docstatus": 1,
            "is_return": 0,
            "company": doc.company,
            "customer": doc.customer,
        },
        fields=["name", "posting_date"],
        order_by="posting_date asc, name asc",
    )

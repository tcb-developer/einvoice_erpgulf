"""Warn when a credit note line has a lower rate than the original invoice.

A sales credit note (Sales Invoice with Is Return) normally credits each item
at the rate it was invoiced at. A lower rate is usually a mistake, so the
user is told on submit (27 Nov 2026 meeting). It is a warning only: the
credit note still submits.

The original line is found the same way the e-invoice finds the original
invoice: the credit note line's own link to the invoice line, else the
Return Delivery Note line, else the Sales Order line, else the original
invoice(s) and the same item. Rates are compared after discount, in the
credit note's currency (company currency when the currencies differ).
"""

import frappe
from frappe import _
from frappe.utils import flt

SI_ITEM = "Sales Invoice Item"


def _original_lines(filters):
    return frappe.get_all(
        SI_ITEM,
        filters={**filters, "docstatus": 1},
        fields=["parent", "rate", "base_rate"],
    )


def _non_return(lines):
    if not lines:
        return []
    returns = set(
        frappe.get_all(
            "Sales Invoice",
            filters={"name": ["in", list({l.parent for l in lines})], "is_return": 1},
            pluck="name",
        )
    )
    return [l for l in lines if l.parent not in returns]


def _original_for_row(doc, row, invoices):
    """Original invoice lines for one credit note line (may be several)."""
    if row.get("sales_invoice_item"):
        lines = _original_lines({"name": row.sales_invoice_item})
        if lines:
            return lines
    if row.get("dn_detail"):
        original_dn_line = frappe.db.get_value("Delivery Note Item", row.dn_detail, "dn_detail")
        if original_dn_line:
            lines = _non_return(_original_lines({"dn_detail": original_dn_line}))
            if lines:
                return lines
    if row.get("so_detail"):
        lines = _non_return(_original_lines({"so_detail": row.so_detail}))
        if len({l.parent for l in lines}) == 1:
            return lines
    if invoices and row.get("item_code"):
        return _original_lines({"parent": ["in", invoices], "item_code": row.item_code})
    return []


def lower_rate_rows(doc):
    """Credit note lines whose rate is below the original invoice rate."""
    from einvoice_erpgulf.countries.ae.providers.marmin.credit_note_reference import original_invoices

    invoices = [inv.name for inv in original_invoices(doc)]
    currencies = {}
    found = []
    for row in doc.get("items") or []:
        lines = _original_for_row(doc, row, invoices)
        if not lines:
            continue
        for parent in {l.parent for l in lines} - set(currencies):
            currencies[parent] = frappe.db.get_value("Sales Invoice", parent, "currency")
        same_currency = all(currencies[l.parent] == doc.currency for l in lines)
        field = "rate" if same_currency else "base_rate"
        precision = row.precision(field) or 2
        # Several candidate lines: compare with the lowest, so only a rate
        # below every original rate is reported.
        original = min(lines, key=lambda l: flt(l.get(field)))
        credit_rate = flt(row.get(field), precision)
        original_rate = flt(original.get(field), precision)
        if credit_rate < original_rate:
            found.append(
                frappe._dict(
                    idx=row.idx,
                    item_code=row.item_code,
                    credit_rate=credit_rate,
                    original_rate=original_rate,
                    invoice=original.parent,
                    currency=doc.currency if same_currency else frappe.get_cached_value(
                        "Company", doc.company, "default_currency"
                    ),
                )
            )
    return found


def warn_lower_credit_note_rates(doc, method=None):
    """before_submit on Sales Invoice: warning pop-up, never blocks."""
    if not doc.get("is_return"):
        return
    if not frappe.db.get_value("Company", doc.company, "custom_einvoice_enabled"):
        return
    rows = lower_rate_rows(doc)
    if not rows:
        return
    fmt = frappe.utils.fmt_money
    body = "".join(
        "<tr><td>{0}</td><td>{1}</td><td class='text-right'>{2}</td>"
        "<td class='text-right'>{3}</td><td>{4}</td></tr>".format(
            r.idx,
            frappe.utils.escape_html(r.item_code or ""),
            fmt(r.credit_rate, currency=r.currency),
            fmt(r.original_rate, currency=r.currency),
            frappe.utils.get_link_to_form("Sales Invoice", r.invoice),
        )
        for r in rows
    )
    frappe.msgprint(
        _(
            "These credit note lines have a lower rate than the original invoice. "
            "The credit note has been submitted; please check that these rates are "
            "intended.<br><br>"
            "<table class='table table-bordered'><tr><th>Row</th><th>Item</th>"
            "<th>Credit note rate</th><th>Original rate</th><th>Original invoice</th></tr>{0}</table>"
        ).format(body),
        title=_("Credit note rate lower than invoice"),
        indicator="orange",
    )

"""E-invoice details for printed Sales Invoices and Credit Note Journal Entries.

Print formats call these through the jinja hook:

    {{ einvoice_details_rows(doc, "left") }}  e-invoice lines added to the format's own
    {{ einvoice_details_rows(doc, "right") }} Invoice No. / Payment Terms tables
    {{ einvoice_details_html(doc) }}         the same lines as a stand-alone block (formats
                                             without those tables), just above BILL FROM
    {{ einvoice_document_title(doc) }}       TAX / COMMERCIAL INVOICE or CREDIT NOTE
    {% set cn = einvoice_credit_note_line(doc) %}   the Journal Entry credit note line

Both return nothing for a company without e-invoicing, so a print format
shared by several companies prints as before for the others. Printing must
never fail, so every lookup here falls back to an empty value instead of
throwing.
"""

import frappe
from frappe.utils import cint, escape_html, flt

from einvoice_erpgulf.countries.ae.profile import (
	DEFAULT_ENDPOINT_SCHEME,
	VAT_CATEGORY_LABELS,
	endpoint,
	tin_from_trn,
	transaction_type_flags,
)

TEMPLATE = "einvoice_erpgulf/templates/print/einvoice_details.html"

INVOICE_TYPE_LABELS = {
	"380": "Tax Invoice",
	"381": "Tax Credit Note",
	"480": "Commercial Invoice",
	"81": "Commercial Credit Note",
}

NOT_REPORTED = "NOT SUBMITTED"

# Jebel Ali invoices (Finance, 30 Nov 2026: "Place of supply or MFC WH").
JEBEL_ALI_PLACES_OF_SUPPLY = {"JABEL ALI", "JAFZA", "JEBEL ALI, UAE"}
JEBEL_ALI_WAREHOUSE_PREFIX = "MFC "

# Supplies that need no Tax Invoice: Exempt and Not subject to VAT.
NO_TAX_INVOICE_CODES = {"E", "O"}


def _enabled(company):
	return bool(company and frappe.get_cached_value("Company", company, "custom_einvoice_enabled"))


def _vat_code(label, default="S"):
	"""'S - Standard rated' -> 'S' without ever throwing."""
	if not label:
		return default
	key = str(label).strip().lower()
	return VAT_CATEGORY_LABELS.get(key) or str(label).split(" - ")[0].strip().upper() or default


def _peppol(value):
	"""'1003334685' or '0235:1003334685' -> '0235:1003334685'."""
	value_id, scheme = endpoint(value)
	return f"{scheme}:{value_id}" if value_id else ""


def _document_id(doc):
	value = (doc.get("custom_document_id") or "").strip()
	return "" if value.upper() == NOT_REPORTED else value


def _status(doc):
	"""Human status of the e-invoice for the printed copy."""
	return (doc.get("custom_reporting_status") or "pending").replace("_", " ").title()


def _invoice_type_code(is_return, commercial):
	if cint(is_return):
		return "81" if commercial else "381"
	return "480" if commercial else "380"


def is_jebel_ali_invoice(doc):
	"""Finance (30 Nov 2026): an invoice issued from Jebel Ali is a Commercial
	Invoice; it is recognised by its Place of Supply or an MFC warehouse."""
	if (doc.get("place_of_supply") or "").strip().upper() in JEBEL_ALI_PLACES_OF_SUPPLY:
		return True
	return any(
		(row.get("warehouse") or "").upper().startswith(JEBEL_ALI_WAREHOUSE_PREFIX)
		for row in doc.get("items") or []
	)


def is_commercial_invoice(doc):
	"""A Sales Invoice that needs no Tax Invoice: issued from Jebel Ali, or
	every line Exempt or Not subject to VAT. A VAT 5% line mixed with exempt
	lines keeps it a Tax Invoice (Finance, 30 Nov 2026)."""
	if doc.get("doctype") != "Sales Invoice":
		return False
	if is_jebel_ali_invoice(doc):
		return True
	codes = {
		_template_category(row.get("item_tax_template"), doc.get("custom_vat_category"))[0]
		for row in doc.get("items") or []
	}
	return bool(codes) and codes <= NO_TAX_INVOICE_CODES


def document_type_code(doc):
	"""380 Tax Invoice, 381 Tax Credit Note, 480 Commercial Invoice, 81
	Commercial Credit Note. A Credit Note Journal Entry is reported as a
	credit note: 81 when its VAT Category is "O - Not subject to VAT" (an
	entry without VAT), else 381, the same code the e-invoice gets."""
	if doc.get("doctype") == "Journal Entry":
		line = einvoice_credit_note_line(doc)
		code = line.vat_code if line else _vat_code(doc.get("custom_vat_category"))
		return "81" if code == "O" else "381"
	return _invoice_type_code(doc.get("is_return"), is_commercial_invoice(doc))


def einvoice_document_title(doc):
	"""Printed title: TAX INVOICE, TAX CREDIT NOTE, COMMERCIAL INVOICE or
	COMMERCIAL CREDIT NOTE. Other companies keep the Tax titles."""
	try:
		if _enabled(doc.get("company")):
			return INVOICE_TYPE_LABELS[document_type_code(doc)].upper()
	except Exception:
		frappe.log_error(title="E-invoice print: document title")
	return "TAX CREDIT NOTE" if cint(doc.get("is_return")) else "TAX INVOICE"


def _customer_ids(customer):
	"""(TIN, Peppol ID) of a customer; TIN only for a UAE TRN."""
	if not customer:
		return "", ""
	tax_id, peppol_id = frappe.db.get_value("Customer", customer, ["tax_id", "custom_peppol_id"]) or ("", "")
	digits = "".join(c for c in (tax_id or "") if c.isdigit())
	tin = tin_from_trn(digits) if len(digits) == 15 else ""
	return tin, _peppol(peppol_id)


def _template_category(template_name, default_label):
	"""(VAT code, rate) of an Item Tax Template, or the invoice's own category."""
	if not template_name:
		return _vat_code(default_label), None
	label = frappe.get_cached_value("Item Tax Template", template_name, "custom_vat_category")
	rate = frappe.db.get_value(
		"Item Tax Template Detail", {"parent": template_name}, "tax_rate", order_by="idx asc"
	)
	return _vat_code(label or default_label), rate


# ------------------------------------------------------ Journal Entry
def _address_display(link_doctype, link_name):
	"""Printable default address of a Customer or Company (the same address
	the e-invoice uses), or ""."""
	from frappe.contacts.doctype.address.address import get_address_display, get_default_address

	name = get_default_address(link_doctype, link_name) if link_name else None
	return get_address_display(name) if name else ""


def _is_credit_note_entry(doc):
	from einvoice_erpgulf.countries.ae.providers.marmin import journal_entry

	return journal_entry._has_fields(doc) and journal_entry.is_credit_note_entry(doc)


def einvoice_credit_note_line(doc):
	"""The one line a Credit Note Journal Entry is reported with: the Select
	Item, quantity 1, the net amount as price, its VAT and the customer total.
	None when the entry has no single customer."""
	from einvoice_erpgulf.countries.ae.providers.marmin import journal_entry

	if doc.get("doctype") != "Journal Entry" or not _is_credit_note_entry(doc):
		return None
	try:
		customer = journal_entry._single_customer(doc)
		if not customer:
			return None
		gross, vat, net = journal_entry.amounts(doc, customer)
		if net <= 0:
			return None
		category = doc.get("custom_vat_category") or journal_entry.default_vat_category(doc)
		code = _vat_code(category)
		if not vat and code == "S":
			vat = flt(net * 0.05, 2)
			gross = flt(net + vat, 2)
		rate = flt(vat / net * 100, 2) if net and vat else 0
		item_code = doc.get("custom_einvoice_item")
		item_name = frappe.get_cached_value("Item", item_code, "item_name") if item_code else ""
		customer_name, customer_trn = frappe.db.get_value("Customer", customer, ["customer_name", "tax_id"])
		return frappe._dict(
			customer=customer,
			customer_name=customer_name,
			customer_trn=customer_trn or "",
			customer_address=_address_display("Customer", customer),
			company_address=_address_display("Company", doc.company),
			uom=frappe.get_cached_value("Item", item_code, "stock_uom") if item_code else "",
			item_code=item_code or "",
			description=item_name or item_code or "",
			qty=1,
			rate=net,
			net=net,
			vat=vat,
			vat_rate=rate,
			vat_code=code,
			total=gross,
		)
	except Exception:
		frappe.log_error(title="E-invoice print: credit note line")
		return None


# ------------------------------------------------------ details block
def einvoice_print_details(doc):
	"""Values for the e-invoice detail lines, or None when not applicable.
	Printed only once the e-invoice exists (it has a Marmin UUID)."""
	doctype = doc.get("doctype")
	if doctype not in ("Sales Invoice", "Journal Entry") or not _enabled(doc.get("company")):
		return None
	if not _document_id(doc):
		return None

	if doctype == "Sales Invoice":
		customer = doc.get("customer")
		transaction_type = doc.get("custom_einvoice_transaction_type_code") or transaction_type_flags(doc)
	else:
		if not _is_credit_note_entry(doc):
			return None
		line = einvoice_credit_note_line(doc)
		customer = line.customer if line else None
		transaction_type = "00000000"

	company_trn = frappe.get_cached_value("Company", doc.company, "tax_id") or ""
	company_tin = tin_from_trn(company_trn)
	buyer_tin, buyer_peppol = _customer_ids(customer)
	type_code = document_type_code(doc)

	return frappe._dict(
		uuid=_document_id(doc),
		status=_status(doc),
		invoice_type_code=type_code,
		invoice_type=INVOICE_TYPE_LABELS.get(type_code, ""),
		transaction_type=transaction_type,
		supplier_tin=company_tin,
		supplier_peppol=f"{DEFAULT_ENDPOINT_SCHEME}:{company_tin}" if company_tin else "",
		buyer_tin=buyer_tin,
		buyer_peppol=buyer_peppol,
	)


DETAIL_ROWS = {
	"left": (
		("E-Invoice UUID", "uuid"),
		("E-Invoice Status", "status"),
		("Invoice Type", "invoice_type_label"),
		("Transaction Type", "transaction_type"),
	),
	"right": (
		("Supplier TIN", "supplier_tin"),
		("Supplier Peppol ID", "supplier_peppol"),
		("Buyer TIN", "buyer_tin"),
		("Buyer Peppol ID", "buyer_peppol"),
	),
}


def einvoice_details_rows(doc, side="left"):
	"""Rows for the print format's own Invoice No. / Payment Terms tables
	(class doc-info), so the e-invoice lines share their label, colon and
	value columns. side = "left" or "right"; empty when not applicable."""
	try:
		details = einvoice_print_details(doc)
	except Exception:
		frappe.log_error(title="E-invoice print: detail rows")
		return ""
	if not details:
		return ""
	details.invoice_type_label = f"{details.invoice_type_code} - {details.invoice_type}"
	return "".join(
		"<tr><td><span>{0}</span></td><td>:</td><td><strong>{1}</strong></td></tr>".format(
			escape_html(label), escape_html(details.get(key) or "")
		)
		for label, key in DETAIL_ROWS.get(side, ())
	)


def einvoice_details_html(doc):
	"""The "E-Invoice Details" block as HTML; empty when not applicable."""
	try:
		details = einvoice_print_details(doc)
	except Exception:
		frappe.log_error(title="E-invoice print: details block")
		return ""
	if not details:
		return ""
	return frappe.render_template(TEMPLATE, {"e": details, "doc": doc})

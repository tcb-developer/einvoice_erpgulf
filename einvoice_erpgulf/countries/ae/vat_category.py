"""VAT Category of the invoice's Tax Category (Finance, 01 Dec 2026).

Tax Category has a VAT Category (custom_vat_category). It is used in a
limited way, so the category always matches the VAT the Item Tax Template
calculates:

- a line whose Item Tax Template is Zero rated (Z) is sent as Not subject to
  VAT (O) when the invoice's Tax Category says O (e.g. "VAT Output Out of
  Scope"); amount and 0% rate are unchanged;
- a line without an Item Tax Template takes the Tax Category's VAT Category
  (a 0% one only when the invoice's VAT rate is 0; else the invoice's own
  VAT Category, as before);
- 5% lines (S, AE) and Exempt lines keep their template's category.

The Jebel Ali / MFC warehouse rule (commercial invoice, Z sent as O) is
separate and unchanged.
"""

import frappe

FIELD = "custom_vat_category"
NOT_SUBJECT = "O"
ZERO_RATED = "Z"


def _code(label):
	return (label or "").split(" - ")[0].strip().upper()


def tax_category_vat_label(doc):
	"""VAT Category label set on the document's Tax Category, or ""."""
	tax_category = doc.get("tax_category")
	if not tax_category or not frappe.get_meta("Tax Category").has_field(FIELD):
		return ""
	return frappe.get_cached_value("Tax Category", tax_category, FIELD) or ""


ZERO_PERCENT_CODES = {"Z", "E", "O"}


def default_vat_label(doc):
	"""VAT Category for lines without an Item Tax Template: the Tax
	Category's, unless it is a 0% category (Z, E, O) while the invoice's own
	VAT rate is above 0 (the category must match the VAT charged); else the
	invoice's own VAT Category."""
	label = tax_category_vat_label(doc)
	if label and _code(label) in ZERO_PERCENT_CODES:
		from einvoice_erpgulf.countries.ae.providers.marmin.document_charges import default_vat_rate

		if float(default_vat_rate(doc) or 0) > 0:
			label = ""
	return label or doc.get("custom_vat_category")


def line_vat_code(doc, template_code):
	"""The e-invoice VAT category code of a line whose template (or default)
	gives template_code."""
	if template_code == ZERO_RATED and _code(tax_category_vat_label(doc)) == NOT_SUBJECT:
		return NOT_SUBJECT
	return template_code


def apply_tax_category(payload, doc):
	"""Zero rated lines and document charges of a built payload become O when
	the Tax Category says O (in place)."""
	if _code(tax_category_vat_label(doc)) != NOT_SUBJECT:
		return
	categories = [line.get("classified_tax_category") for line in payload.get("document_lines") or []]
	categories += [charge.get("tax_category") for charge in payload.get("charges") or []]
	for category in categories:
		if isinstance(category, dict) and category.get("id") == ZERO_RATED:
			category["id"] = NOT_SUBJECT
			category.pop("tax_exemption_reason_code", None)
			category.pop("tax_exemption_reason", None)

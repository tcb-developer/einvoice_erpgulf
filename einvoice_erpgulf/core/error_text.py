"""Provider error responses in plain words for users.

Marmin answers a rejected e-invoice with field paths and technical rules:

    {"errors": {"document_lines[0].classified_tax_category.id":
                "For invoice type code 480, tax category must be one of E or O"}}

humanize_errors() turns that into lines a user can act on:

    Item row 1 (ITEM-001): this is a Commercial Invoice (issued from Jebel Ali,
    or with no VAT on any line), so its VAT Category must be E - Exempt or
    O - Not subject to VAT, with 0% VAT. ...

Unknown fields and messages keep the provider's own text, with a readable
label in front, so nothing is lost. Labels are translated when used, not
when this module is imported.
"""

import re

from frappe import _

# Path parts -> what the user calls them (most specific first).
FIELD_LABELS = (
	("classified_tax_category.id", "VAT Category"),
	("classified_tax_category.percent", "VAT rate"),
	("classified_tax_category.tax_exemption_reason_code", "VAT exemption reason"),
	("classified_tax_category.tax_exemption_reason", "VAT exemption reason"),
	("tax_category.id", "VAT Category"),
	("tax_category.percent", "VAT rate"),
	("tax_category.tax_exemption_reason_code", "VAT exemption reason"),
	("party_tax_scheme.company_id", "TRN"),
	("party_identification_id", "Buyer Identifier"),
	("party_legal_entity.company_id", "Trade licence / legal registration number"),
	("party_legal_entity.registration_name", "Legal name"),
	("postal_address.street_name", "Address Line 1"),
	("postal_address.additional_street_name", "Address Line 2"),
	("postal_address.city_name", "City"),
	("postal_address.postal_zone", "Postal Code"),
	("postal_address.country_subentity", "Emirate"),
	("postal_address.country_code", "Country"),
	("postal_address.country", "Country"),
	("payee_financial_account.id", "IBAN"),
	("payment_means_code", "Payment Means"),
	("endpoint_id", "PEPPOL ID"),
	("endpoint_scheme_id", "PEPPOL ID"),
	("profile_id", "Business Profile ID"),
	("telephone", "Phone"),
	("email", "Email"),
	("party_name", "Name"),
	("price_amount", "Rate"),
	("base_quantity", "Quantity"),
	("quantity", "Quantity"),
	("line_extension_amount", "Amount"),
	("item.name", "Item name"),
	("item.description", "Item description"),
	("unit_code", "UOM"),
	("allowance_charge", "Discount"),
	("amount", "Amount"),
	("document_number", "Invoice number"),
	("issue_date", "Posting Date"),
	("issue_time", "Posting Time"),
	("due_date", "Due Date"),
	("document_currency_code", "Currency"),
	("invoice_type_code", "Invoice type"),
	("credit_note_type_code", "Credit note type"),
	("profile_execution_id", "Transaction Type"),
	("discrepancy_response", "Credit Note Reason"),
	("billing_reference", "Original invoice (Return Against)"),
	("note", "Remarks"),
)

# Top-level blocks of the payload.
BLOCK_LABELS = (
	(re.compile(r"^document_lines\[(\d+)\]"), "row"),
	(re.compile(r"^charges\[(\d+)\]"), "charge"),
	(re.compile(r"^accounting_customer_party\.postal_address"), "Customer address"),
	(re.compile(r"^accounting_customer_party"), "Customer"),
	(re.compile(r"^accounting_supplier_party\.postal_address"), "Company address"),
	(re.compile(r"^accounting_supplier_party"), "Company (seller)"),
	(re.compile(r"^payment_means"), "Payment Means"),
	(re.compile(r"^billing_reference"), "Original invoice"),
)

COMMERCIAL = (
	"this is a Commercial {0} (issued from Jebel Ali, or with no VAT on any line), so its "
	"VAT Category must be E - Exempt or O - Not subject to VAT, with 0% VAT. Change the "
	"row's Item Tax Template, or issue it from outside Jebel Ali if VAT 5% is right"
)

# Kinds of rewrite: WHOLE replaces the field label too (both 480 rules give
# one sentence per row, so it shows once); SHORT reads "<field> is missing";
# FIELD replaces the text for one named field only.
WHOLE, SHORT, FIELD = "whole", "short", "field"

MESSAGE_RULES = (
	(re.compile(r"for (invoice|credit note) type code (480|81), tax (category must be one of e or o|percent must be 0)", re.I),
	 lambda m: _(COMMERCIAL).format(_("Invoice") if m.group(1).lower() == "invoice" else _("Credit Note")),
	 WHOLE, None),
	(re.compile(r"not onboarded with the endpoint id provided:?\s*(\S+)", re.I),
	 lambda m: _("Peppol ID {0} is not registered on the e-invoicing network. Check it on the Customer, "
	             "or use 9900000098 if the customer is not on the network yet").format(m.group(1).rstrip(".")),
	 WHOLE, None),
	(re.compile(r"buyer identifier or vat identifier is mandatory", re.I),
	 lambda m: _("the customer has no UAE TRN and this invoice is not an export, so the e-invoice "
	             "needs a buyer identifier. Fill in Buyer Identifier on the Customer (its commercial "
	             "registration or VAT number), then send again. If the goods left the UAE, amend the "
	             "invoice with UAE VAT Zero so it goes as an export"),
	 WHOLE, None),
	(re.compile(r"unit code must be valid", re.I),
	 lambda m: _("the e-invoice does not accept this UOM's unit code. Open the UOM and set its "
	             "E-Invoice Unit Code (a UN/ECE code, e.g. EA for pieces, XBX for a box), then send again"),
	 FIELD, "unit_code"),
	(re.compile(r"already exists", re.I),
	 lambda m: _("this number already has an e-invoice at the provider"), FIELD, "document_number"),
	(re.compile(r"^(this field is required|this field may not be (blank|null)|this field cannot be (blank|empty|null)|must not be (blank|null|empty)|is required|required|field required)\.?$", re.I),
	 lambda m: _("is missing"), SHORT, None),
	(re.compile(r"^(invalid|invalid value|not a valid value|enter a valid value)\.?$", re.I),
	 lambda m: _("is not valid"), SHORT, None),
)


def _field_label(path):
	for key, label in FIELD_LABELS:
		if path.endswith(key) or f".{key}." in f".{path}.":
			return _(label)
	last = re.sub(r"\[\d+\]", "", path.rsplit(".", 1)[-1])
	return last.replace("_", " ").strip().capitalize()


def _location(path, items=None):
	for pattern, label in BLOCK_LABELS:
		match = pattern.match(path)
		if not match:
			continue
		if label == "row":
			index = int(match.group(1))
			code = items[index] if items and index < len(items) else None
			return _("Item row {0}").format(index + 1) + (f" ({code})" if code else "")
		if label == "charge":
			return _("Taxes and Charges row {0}").format(int(match.group(1)) + 1)
		return _(label)
	return None


def _plain(path, message):
	"""(text, kind): the provider message in plain words, or as it was."""
	text = str(message or "").strip()
	for pattern, replace, kind, only_path in MESSAGE_RULES:
		if kind != WHOLE and not path:
			continue  # without a field the short wording would lose its subject
		if only_path and not (path or "").endswith(only_path):
			continue
		match = pattern.search(text)
		if match:
			return replace(match), kind
	return text, None


def humanize_error(path, message, items=None):
	"""One provider error (field path + message) as a sentence."""
	text, kind = _plain(path, message)
	if not path:
		return text
	location = _location(path, items)
	if kind == WHOLE:
		return f"{location}: {text}" if location else text
	field = _field_label(path)
	if kind == SHORT:
		return f"{location}: {field} {text}" if location and field != location else f"{field} {text}"
	where = f"{location}, {field}" if location and field != location else (location or field)
	return f"{where}: {text}"


def is_field_path(key):
	return bool(key) and bool(re.match(r"^[a-z_]+(\[\d+\])?(\.[a-z_]+(\[\d+\])?)*$", str(key)))


def humanize_errors(errors, items=None):
	"""{path: message or [messages]} -> plain lines, repeats dropped."""
	lines = []
	for path, value in (errors or {}).items():
		for message in value if isinstance(value, list) else [value]:
			if isinstance(message, (dict, list)):
				continue
			lines.append(humanize_error(path, message, items))
	return list(dict.fromkeys(line for line in lines if line))

"""Provider error responses in plain words for users.

Marmin answers a rejected e-invoice with field paths and technical rules:

    {"errors": {"document_lines[0].classified_tax_category.id":
                "For invoice type code 480, tax category must be one of E or O"}}

humanize_errors() turns that into lines a user can act on:

    Item row 1 (ITEM-001): this is a Commercial Invoice (issued from Jebel Ali,
    or with no VAT on any line), so its VAT Category must be E - Exempt or
    O - Not subject to VAT, with 0% VAT. ...

Unknown fields and messages fall back to a readable label plus the
provider's own text, so nothing is ever lost.
"""

import re

from frappe import _

# Path parts -> what the user calls them (most specific first).
FIELD_LABELS = (
	("classified_tax_category.id", _("VAT Category")),
	("classified_tax_category.percent", _("VAT rate")),
	("classified_tax_category.tax_exemption_reason_code", _("VAT exemption reason")),
	("classified_tax_category.tax_exemption_reason", _("VAT exemption reason")),
	("tax_category.id", _("VAT Category")),
	("tax_category.percent", _("VAT rate")),
	("tax_category.tax_exemption_reason_code", _("VAT exemption reason")),
	("party_tax_scheme.company_id", _("TRN")),
	("party_legal_entity.company_id", _("Trade licence / legal registration number")),
	("party_legal_entity.registration_name", _("Legal name")),
	("postal_address.street_name", _("Address Line 1")),
	("postal_address.additional_street_name", _("Address Line 2")),
	("postal_address.city_name", _("City")),
	("postal_address.postal_zone", _("Postal Code")),
	("postal_address.country_subentity", _("Emirate")),
	("postal_address.country_code", _("Country")),
	("postal_address.country", _("Country")),
	("payee_financial_account.id", _("IBAN")),
	("payment_means_code", _("Payment Means")),
	("endpoint_id", _("PEPPOL ID")),
	("endpoint_scheme_id", _("PEPPOL ID")),
	("profile_id", _("Business Profile ID")),
	("telephone", _("Phone")),
	("email", _("Email")),
	("party_name", _("Name")),
	("price_amount", _("Rate")),
	("base_quantity", _("Quantity")),
	("quantity", _("Quantity")),
	("line_extension_amount", _("Amount")),
	("item.name", _("Item name")),
	("item.description", _("Item description")),
	("unit_code", _("UOM")),
	("allowance_charge", _("Discount")),
	("amount", _("Amount")),
	("document_number", _("Invoice number")),
	("issue_date", _("Posting Date")),
	("issue_time", _("Posting Time")),
	("due_date", _("Due Date")),
	("document_currency_code", _("Currency")),
	("invoice_type_code", _("Invoice type")),
	("credit_note_type_code", _("Credit note type")),
	("profile_execution_id", _("Transaction Type")),
	("discrepancy_response", _("Credit Note Reason")),
	("billing_reference", _("Original invoice (Return Against)")),
	("note", _("Remarks")),
)

# Top-level blocks of the payload.
BLOCK_LABELS = (
	(re.compile(r"^document_lines\[(\d+)\]"), "row"),
	(re.compile(r"^charges\[(\d+)\]"), "charge"),
	(re.compile(r"^accounting_customer_party\.postal_address"), _("Customer address")),
	(re.compile(r"^accounting_customer_party"), _("Customer")),
	(re.compile(r"^accounting_supplier_party\.postal_address"), _("Company address")),
	(re.compile(r"^accounting_supplier_party"), _("Company (seller)")),
	(re.compile(r"^payment_means"), _("Payment Means")),
	(re.compile(r"^billing_reference"), _("Original invoice")),
)

COMMERCIAL = _(
	"this is a Commercial {0} (issued from Jebel Ali, or with no VAT on any line), so its "
	"VAT Category must be E - Exempt or O - Not subject to VAT, with 0% VAT. Change the "
	"row's Item Tax Template, or issue it from outside Jebel Ali if VAT 5% is right"
)

# (pattern on the provider message, plain text). A whole=True rule replaces
# the field label: both 480 rules give one sentence per row, so it shows once.
MESSAGE_RULES = (
	(re.compile(r"for (invoice|credit note) type code (480|81), tax (category must be one of e or o|percent must be 0)", re.I),
	 lambda m: COMMERCIAL.format(_("Invoice") if m.group(1).lower() == "invoice" else _("Credit Note")), True),
	(re.compile(r"(already exists|duplicate)", re.I),
	 lambda m: _("this number already has an e-invoice at the provider"), False),
	(re.compile(r"^(this field is required|this field may not be (blank|null)|must not be (blank|null|empty)|is required|required|field required|cannot be (blank|empty|null))\.?$", re.I),
	 lambda m: _("is missing"), False),
	(re.compile(r"^(not a valid|invalid|enter a valid)", re.I),
	 lambda m: _("is not valid"), False),
)


SHORT_TEXTS = (_("is missing"), _("is not valid"))


def _field_label(path):
	for key, label in FIELD_LABELS:
		if path.endswith(key) or f".{key}." in f".{path}.":
			return label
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
		return label
	return None


def _plain(message):
	text = str(message or "").strip()
	for pattern, replace, whole in MESSAGE_RULES:
		match = pattern.search(text)
		if match:
			return replace(match), whole
	return text, False


def humanize_error(path, message, items=None):
	"""One provider error (field path + message) as a sentence."""
	text, whole = _plain(message)
	if not path:
		return text
	location = _location(path, items)
	if whole:
		return f"{location}: {text}" if location else text
	field = _field_label(path)
	if text in SHORT_TEXTS:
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

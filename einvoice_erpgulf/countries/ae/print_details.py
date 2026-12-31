"""E-invoice details for printed Sales Invoices and Credit Note Journal Entries.

Print formats call these through the jinja hook:

    {{ einvoice_details_rows(doc, "left") }}  e-invoice lines added to the format's own
    {{ einvoice_details_rows(doc, "right") }} Invoice No. / Payment Terms tables
    {{ einvoice_details_html(doc) }}         the same lines as a stand-alone block (formats
                                             without those tables), just above BILL FROM
    {{ einvoice_document_title(doc) }}       TAX / COMMERCIAL INVOICE or CREDIT NOTE
    {% set cn = einvoice_credit_note_line(doc) %}   the Journal Entry credit note line
    {{ einvoice_party_lines(doc, "supplier") }}     Email / Registration lines under BILL FROM
    {{ einvoice_party_lines(doc, "buyer") }}        Registration lines under BILL TO
    {{ einvoice_line_vat(doc, row, value) }}        VAT% cell plus the line's e-invoice Tax Category
    {{ einvoice_line_tax_type(doc, row) }}          Tax Type cell (Sales Invoice prints, 30 Dec 2026)
    {{ einvoice_line_tax_rate(doc, row, value) }}   Tax Rate (%) cell, e.g. "5.00"
    {{ einvoice_vat_summary_html(doc) }}            VAT breakdown and e-invoice totals, under the items
    {{ einvoice_vat_summary_rows(doc, 5, 3) }}      the same as the last rows of the items table's tfoot,
                                                     lined up with its columns
    {% set einv_totals = einvoice_totals(doc) %}    e-invoice totals that replace the format's own
                                                     totals rows in the items table (01 Dec 2026)
    {{ einvoice_vat_breakdown_rows(doc, 5, 3) }}    the VAT breakdown alone, under those rows

The e-invoice values come from the JSON sent to Marmin (attached to the
document when it was sent), else from the same payload builder, so the print
shows what the e-invoice carries.

Both return nothing for a company without e-invoicing, so a print format
shared by several companies prints as before for the others. Printing must
never fail, so every lookup here falls back to an empty value instead of
throwing.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, escape_html, flt, fmt_money, formatdate

from einvoice_erpgulf.countries.ae.profile import (
	DEFAULT_ENDPOINT_SCHEME,
	VAT_CATEGORY_LABELS,
	endpoint,
	tin_from_trn,
	transaction_type_flags,
)

TEMPLATE = "einvoice_erpgulf/templates/print/einvoice_details.html"
SUMMARY_TEMPLATE = "einvoice_erpgulf/templates/print/einvoice_vat_summary.html"
SUMMARY_ROWS_TEMPLATE = "einvoice_erpgulf/templates/print/einvoice_vat_summary_rows.html"
BREAKDOWN_ROWS_TEMPLATE = "einvoice_erpgulf/templates/print/einvoice_vat_breakdown_rows.html"
PAYLOAD_FILE = "{0}_marmin_payload.json"

# UNCL 4461 names of the payment means codes Marmin accepts.
PAYMENT_MEANS_NAMES = {
	"1": "Instrument not defined",
	"10": "In cash",
	"20": "Cheque",
	"21": "Banker's draft",
	"30": "Credit transfer",
	"49": "Direct debit",
	"54": "Credit card",
	"55": "Debit card",
	"68": "Online payment service",
}

TAX_CATEGORY_NAMES = {
	"S": "Standard rate",
	"Z": "Zero rated",
	"E": "Exempt",
	"O": "Not subject to VAT",
	"AE": "Reverse charge",
}

# Not taxable supplies (UAE VAT): exempt and out of scope. Zero rated and
# reverse charge supplies are taxable.
NON_TAXABLE_CODES = {"E", "O"}

INVOICE_TYPE_LABELS = {
	"380": "Tax Invoice",
	"381": "Tax Credit Note",
	"480": "Commercial Invoice",
	"81": "Commercial Credit Note",
}

NOT_REPORTED = "NOT SUBMITTED"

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
	Invoice. It is recognised by its Place of Supply or a line's warehouse, as
	listed in E-Invoice Settings > Free Trade Zone and Exports (free_zone)."""
	from einvoice_erpgulf.countries.ae.free_zone import free_zone_places, free_zone_warehouses

	if (doc.get("place_of_supply") or "").strip().upper() in free_zone_places():
		return True
	warehouses = free_zone_warehouses()
	return bool(warehouses) and any(row.get("warehouse") in warehouses for row in doc.get("items") or [])


def is_commercial_invoice(doc):
	"""A Sales Invoice that needs no Tax Invoice: issued from Jebel Ali, or
	every line Exempt or Not subject to VAT. A VAT 5% line mixed with exempt
	lines keeps it a Tax Invoice (Finance, 30 Nov 2026). Line categories
	follow vat_category.line_vat_code (Tax Category turns Z into O). A Sales
	Order or Quotation is judged the same way (customer checks on submit)."""
	if doc.get("doctype") not in ("Sales Invoice", "Sales Order", "Quotation"):
		return False
	if is_jebel_ali_invoice(doc):
		return True
	from einvoice_erpgulf.countries.ae.vat_category import default_vat_label, line_vat_code

	default_label = default_vat_label(doc)
	codes = {
		line_vat_code(doc, _template_category(row.get("item_tax_template"), default_label)[0])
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
	COMMERCIAL CREDIT NOTE. A Credit Note Journal Entry without VAT (81)
	prints CREDIT NOTE, as the Marmin copy does (Finance, 01 Dec 2026).
	Other companies keep the Tax titles."""
	is_journal_entry = doc.get("doctype") == "Journal Entry"
	try:
		if _enabled(doc.get("company")):
			code = document_type_code(doc)
			if is_journal_entry and code == "81":
				return "CREDIT NOTE"
			return INVOICE_TYPE_LABELS[code].upper()
	except Exception:
		frappe.log_error(title="E-invoice print: document title")
	return "TAX CREDIT NOTE" if is_journal_entry or cint(doc.get("is_return")) else "TAX INVOICE"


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
		("Invoice Reference", "invoice_reference"),
		("VAT Point Date", "vat_point_date"),
		("Due Date", "due_date"),
		("Invoice Currency", "currency"),
		("Payment Mode", "payment_mode"),
		("Note", "note"),
	),
	"right": (
		("Supplier TIN", "supplier_tin"),
		("Supplier Peppol ID", "supplier_peppol"),
		("Buyer TIN", "buyer_tin"),
		("Buyer Peppol ID", "buyer_peppol"),
		("Business Process", "business_process"),
		("Specification ID", "specification_id"),
	),
}

# Rows filled from the e-invoice itself; left out when it gives no value.
VIEW_ROWS = {
	"invoice_reference", "vat_point_date", "due_date", "currency", "payment_mode", "note",
	"business_process", "specification_id",
}

# With the e-invoice lines the Invoice No. / Payment Terms tables get long, so
# their rows are set closer together (the formats pad every cell 6px). Sent
# with the left rows, so prints without an e-invoice keep their spacing.
COMPACT_ROWS_STYLE = (
	"<style>.print-format table.doc-info td, table.doc-info td "
	"{ padding-top: 2px !important; padding-bottom: 2px !important; }</style>"
)


def _detail_rows(details, side):
	style = COMPACT_ROWS_STYLE if side == "left" else ""
	return style + "".join(
		"<tr><td><span>{0}</span></td><td>:</td><td><strong>{1}</strong></td></tr>".format(
			escape_html(label), escape_html(details.get(key) or "")
		)
		for label, key in DETAIL_ROWS.get(side, ())
		if key not in VIEW_ROWS or details.get(key)
	)


def _details_with_view(doc):
	details = einvoice_print_details(doc)
	if not details:
		return None
	details.invoice_type_label = f"{details.invoice_type_code} - {details.invoice_type}"
	view = einvoice_document_view(doc)
	if view:
		details.update(view.header)
	return details


def einvoice_details_rows(doc, side="left"):
	"""Rows for the print format's own Invoice No. / Payment Terms tables
	(class doc-info), so the e-invoice lines share their label, colon and
	value columns. side = "left" or "right"; empty when not applicable."""
	try:
		details = _details_with_view(doc)
	except Exception:
		frappe.log_error(title="E-invoice print: detail rows")
		return ""
	return _detail_rows(details, side) if details else ""


def einvoice_details_html(doc):
	"""The e-invoice lines as a stand-alone block (formats without the
	Invoice No. / Payment Terms tables); empty when not applicable."""
	try:
		details = _details_with_view(doc)
	except Exception:
		frappe.log_error(title="E-invoice print: details block")
		return ""
	if not details:
		return ""
	return frappe.render_template(
		TEMPLATE, {"left": _detail_rows(details, "left"), "right": _detail_rows(details, "right")}
	)


# ------------------------------------------------------ e-invoice view
def _saved_payload(doc):
	"""The JSON that was sent to Marmin, attached to the document on sending."""
	file_name = frappe.db.get_value(
		"File",
		{
			"attached_to_doctype": doc.doctype,
			"attached_to_name": doc.name,
			"file_name": PAYLOAD_FILE.format(doc.name),
		},
		"name",
		order_by="creation desc",
	)
	if not file_name:
		return None
	try:
		return json.loads(frappe.get_doc("File", file_name).get_content())
	except (OSError, ValueError):
		# File record without its file on disk (e.g. a site copied without
		# its private files) or unreadable JSON: build the payload again.
		return None


def _built_payload(doc):
	"""The same JSON, built again (documents sent before the JSON was kept)."""
	from einvoice_erpgulf.core.provider_settings import get_active_provider_settings
	from einvoice_erpgulf.core.registry import get_adapter

	adapter = get_adapter(get_active_provider_settings(doc.company))
	if doc.doctype == "Journal Entry":
		from einvoice_erpgulf.countries.ae.providers.marmin.journal_entry import build_credit_note

		return adapter._build_credit_note_payload(build_credit_note(doc))
	if cint(doc.get("is_return")):
		return adapter._build_credit_note_payload(doc)
	return adapter._build_invoice_payload(doc)


def _payment_mode(payload):
	means = (payload.get("payment_means") or [{}])[0] or {}
	code = str(means.get("payment_means_code") or "").strip()
	if not code:
		return ""
	name = PAYMENT_MEANS_NAMES.get(code)
	return f"{code} - {name}" if name else code


def _date(value):
	return formatdate(value) if value else ""


def _invoice_reference(payload):
	"""Original invoice(s) of a credit note, as sent to Marmin in billing_reference."""
	refs = []
	for ref in payload.get("billing_reference") or []:
		if not isinstance(ref, dict) or not ref.get("id"):
			continue
		date = _date(ref.get("issue_date"))
		refs.append(f"{ref['id']} dated {date}" if date else ref["id"])
	return ", ".join(refs)


def _party_registration(doctype, name):
	if not name:
		return frappe._dict()
	values = frappe.db.get_value(
		doctype,
		name,
		[
			"custom_trade_license_number as number",
			"custom_legal_registration_identifier_type as type",
			"custom_legal_registration_authority as authority",
		],
		as_dict=True,
	)
	return frappe._dict({k: (v or "").strip() for k, v in (values or {}).items()})


def _sent_type(payload):
	"""Invoice Type row from the code the e-invoice was sent with (documents
	sent before 01 Dec 2026 may differ from today's rule)."""
	code = str(payload.get("invoice_type_code") or payload.get("credit_note_type_code") or "").strip()
	if code not in INVOICE_TYPE_LABELS:
		return {}
	return {"invoice_type_code": code, "invoice_type": INVOICE_TYPE_LABELS[code],
		"invoice_type_label": f"{code} - {INVOICE_TYPE_LABELS[code]}"}


def _category(tax_category):
	tax_category = tax_category or {}
	return (tax_category.get("id") or "S").upper(), flt(tax_category.get("percent"))


def _view_from_payload(doc, payload):
	lines = []
	for line in payload.get("document_lines") or []:
		price = line.get("price") or {}
		base_quantity = flt(price.get("base_quantity")) or 1
		amount = flt(abs(flt(line.get("quantity"))) * flt(price.get("base_amount")) / base_quantity, 2)
		code, percent = _category(line.get("classified_tax_category"))
		lines.append(frappe._dict(code=code, percent=percent, amount=amount))
	charges = []
	for charge in payload.get("charges") or []:
		code, percent = _category(charge.get("tax_category"))
		charges.append(frappe._dict(code=code, percent=percent, amount=flt(charge.get("amount"), 2)))

	groups = {}
	for entry in lines + charges:
		group = groups.setdefault((entry.code, entry.percent), frappe._dict(code=entry.code, percent=entry.percent, taxable=0.0))
		group.taxable = flt(group.taxable + entry.amount, 2)
	breakdown = []
	for group in groups.values():
		group.vat = flt(group.taxable * group.percent / 100, 2)
		group.name = TAX_CATEGORY_NAMES.get(group.code, group.code)
		breakdown.append(group)

	line_total = flt(sum(e.amount for e in lines), 2)
	charge_total = flt(sum(e.amount for e in charges), 2)
	excluding = flt(line_total + charge_total, 2)
	non_taxable = flt(sum(g.taxable for g in breakdown if g.code in NON_TAXABLE_CODES), 2)
	tax = flt(sum(g.vat for g in breakdown), 2)

	from einvoice_erpgulf.core.registry import get_profile

	process = get_profile(doc.company).process_billing
	supplier = payload.get("accounting_supplier_party") or {}
	buyer = payload.get("accounting_customer_party") or {}
	buyer_endpoint = (buyer.get("endpoint_id") or "").strip()
	if buyer_endpoint and buyer.get("endpoint_scheme_id") and ":" not in buyer_endpoint:
		buyer_endpoint = f"{buyer['endpoint_scheme_id']}:{buyer_endpoint}"
	customer = doc.get("customer") if doc.doctype == "Sales Invoice" else None
	if doc.doctype == "Journal Entry":
		line = einvoice_credit_note_line(doc)
		customer = line.customer if line else None

	return frappe._dict(
		header=frappe._dict(
			vat_point_date=_date(payload.get("issue_date")),
			due_date=_date(payload.get("due_date")),
			currency=payload.get("document_currency_code") or "",
			payment_mode=_payment_mode(payload),
			payment_code=str(((payload.get("payment_means") or [{}])[0] or {}).get("payment_means_code") or "").strip(),
			invoice_reference=_invoice_reference(payload),
			note=(payload.get("note") or "").strip(),
			business_process=process.get("profile_id") or "",
			specification_id=process.get("customization_id") or "",
			**_sent_type(payload),
			**({"buyer_peppol": _peppol(buyer_endpoint)} if buyer_endpoint else {}),
		),
		supplier=frappe._dict(email=supplier.get("email") or "", **_party_registration("Company", doc.company)),
		buyer=_party_registration("Customer", customer),
		lines=lines,
		breakdown=breakdown,
		totals=frappe._dict(
			line_total=line_total,
			charge_total=charge_total,
			non_taxable=non_taxable,
			taxable=flt(excluding - non_taxable, 2),
			excluding=excluding,
			tax=tax,
			including=flt(excluding + tax, 2),
		),
		currency=payload.get("document_currency_code") or doc.get("currency"),
	)


def einvoice_document_view(doc):
	"""What the e-invoice of this document carries, for the print; None for a
	document without an e-invoice. Worked out once per document per print."""
	if not einvoice_print_details(doc):
		return None
	cache = getattr(frappe.local, "einvoice_print_views", None)
	if cache is None:
		cache = frappe.local.einvoice_print_views = {}
	key = (doc.doctype, doc.name, str(doc.get("modified")))
	if key not in cache:
		try:
			payload = _saved_payload(doc) or _built_payload(doc)
			cache[key] = _view_from_payload(doc, payload) if payload else None
		except frappe.ValidationError:
			# e.g. no provider set, or master data the payload needs is missing:
			# the print simply goes without these fields
			cache[key] = None
		except Exception:
			frappe.log_error(title="E-invoice print: e-invoice view")
			cache[key] = None
	return cache[key]


PARTY_LINES = (
	("Registration No.", "number"),
	("Registration Type", "type"),
	("Registration Authority", "authority"),
)


def einvoice_party_lines(doc, party="supplier"):
	"""Extra lines under BILL FROM (party "supplier") or BILL TO ("buyer"):
	the e-invoice email (supplier) and legal registration; empty without an
	e-invoice."""
	try:
		view = einvoice_document_view(doc)
		if not view:
			return ""
		values = view.supplier if party == "supplier" else view.buyer
		rows = []
		if party == "supplier" and values.get("email") and values.email not in (doc.get("company_address_display") or ""):
			rows.append(("Email", values.email))
		rows += [(label, values.get(key)) for label, key in PARTY_LINES if values.get(key)]
		return "".join("<br>{0}: {1}".format(escape_html(label), escape_html(value)) for label, value in rows)
	except Exception:
		frappe.log_error(title="E-invoice print: party lines")
		return ""


def _percent(value):
	return f"{flt(value):g}%"


def einvoice_line_vat(doc, row, value=0):
	"""The VAT% cell: with an e-invoice, only the line's Tax Category on the
	e-invoice (e.g. "S - 5%"; the format's own "5.0" was dropped on Finance's
	request, 01 Dec 2026); without one, the format's own value. row is the
	item row (Sales Invoice) or None (Journal Entry)."""
	try:
		view = einvoice_document_view(doc)
		# A Credit Note Journal Entry is reported as one line.
		position = 0 if doc.doctype == "Journal Entry" else cint((row or {}).get("idx")) - 1
		if view and 0 <= position < len(view.lines):
			line = view.lines[position]
			return '<span style="white-space: nowrap;">{0} - {1}</span>'.format(
				escape_html(line.code), _percent(line.percent)
			)
	except Exception:
		frappe.log_error(title="E-invoice print: line VAT")
	return value


# The Sales Invoice prints show the line's VAT in two columns, Tax Type and
# Tax Rate (%), in place of the one VAT(%) cell (Finance, 30 Dec 2026).


def _view_line(doc, row):
	"""The e-invoice line of this item row, or None (no e-invoice yet)."""
	view = einvoice_document_view(doc)
	position = 0 if doc.doctype == "Journal Entry" else cint((row or {}).get("idx")) - 1
	if view and 0 <= position < len(view.lines):
		return view.lines[position]
	return None


def _fallback_codes(doc):
	"""VAT category code of every item line as the e-invoice would send it,
	for a print made before the e-invoice exists; none for a company without
	e-invoicing. Worked out once per document per print."""
	cache = getattr(frappe.local, "einvoice_print_line_codes", None)
	if cache is None:
		cache = frappe.local.einvoice_print_line_codes = {}
	key = (doc.doctype, doc.name)
	if key not in cache:
		from einvoice_erpgulf.countries.ae.vat_category import line_vat_codes

		applies = doc.doctype == "Sales Invoice" and _enabled(doc.get("company"))
		cache[key] = line_vat_codes(doc) if applies else []
	return cache[key]


def einvoice_line_tax_type(doc, row):
	"""The Tax Type cell: the line's VAT category name (e.g. "Standard rate"),
	as on the e-invoice once it is sent, else as it would be sent; empty when
	it cannot be worked out."""
	try:
		line = _view_line(doc, row)
		if line:
			code = line.code
		else:
			codes = _fallback_codes(doc)
			position = cint((row or {}).get("idx")) - 1
			code = codes[position] if 0 <= position < len(codes) else ""
		return escape_html(TAX_CATEGORY_NAMES.get(code, code or ""))
	except Exception:
		frappe.log_error(title="E-invoice print: line tax type")
		return ""


def _row_tax_rate(doc, row):
	"""VAT rate (%) of one item row from its own Item Tax Template: for each
	"On Net Total" tax of the document, the template's rate for that account,
	else the tax's own rate (as ERPNext charges it). None for a row that is
	not an item row (e.g. a format's grouped line) or for a company outside
	the UAE (its prints keep their own values).

	The row's own tax_rate / tax_amount are not used: ERPNext's UAE regional
	code fills them per item code, so an item on two rows with different
	templates (e.g. VAT 5% and VAT RCM) gets one rate on both (CN-2026-07343,
	31 Dec 2026)."""
	if not row or row.get("net_amount") is None or not hasattr(doc, "get"):
		return None
	if frappe.get_cached_value("Company", doc.get("company"), "country") != "United Arab Emirates":
		return None
	try:
		item_rates = json.loads(row.get("item_tax_rate") or "{}") or {}
	except (TypeError, ValueError):
		item_rates = {}
	rate = 0.0
	for tax in doc.get("taxes") or []:
		if tax.get("charge_type") != "On Net Total":
			continue
		rate += flt(item_rates.get(tax.get("account_head"), tax.get("rate")))
	return rate


def einvoice_line_tax_rate(doc, row, value=0):
	"""The Tax Rate (%) cell, e.g. "5.00": the line's rate on the e-invoice
	once it is sent, else the rate of the row's own Item Tax Template, else
	the format's own value."""
	try:
		line = _view_line(doc, row)
		if line:
			value = line.percent
		else:
			rate = _row_tax_rate(doc, row)
			if rate is not None:
				value = rate
	except Exception:
		frappe.log_error(title="E-invoice print: line tax rate")
	return "{0:.2f}".format(abs(flt(value)))


def einvoice_line_vat_amount(doc, row, value=0):
	"""The VAT Amount of one item row: its net amount at the line's rate (the
	e-invoice line's once it is sent, else the row's own Item Tax Template),
	with the row's sign; the format's own value for a row that is not an
	item row."""
	try:
		if not row or row.get("net_amount") is None:
			return flt(value)
		line = _view_line(doc, row)
		rate = line.percent if line else _row_tax_rate(doc, row)
		if rate is None:
			return flt(value)
		return flt(flt(row.get("net_amount")) * flt(rate) / 100, 2)
	except Exception:
		frappe.log_error(title="E-invoice print: line VAT amount")
		return flt(value)


def einvoice_vat_summary_html(doc):
	"""VAT breakdown by Tax Category and the e-invoice totals, as on the
	e-invoice; empty without an e-invoice."""
	try:
		view = einvoice_document_view(doc)
		if not view or not view.breakdown:
			return ""

		def money(value):
			return fmt_money(value, precision=2, currency=view.currency)

		return frappe.render_template(
			SUMMARY_TEMPLATE, {"v": view, "money": money, "percent": _percent}
		)
	except Exception:
		frappe.log_error(title="E-invoice print: VAT summary")
		return ""


def einvoice_vat_summary_rows(doc, left_cols=5, label_cols=3):
	"""The VAT breakdown and the e-invoice totals as rows for the end of the
	items table's tfoot: the VAT Category table across the first left_cols
	columns, the e-invoice totals from the next column (Gross Amount), their
	labels over label_cols columns and the amounts in the last column (Net
	Amount). Empty without an e-invoice."""
	try:
		view = einvoice_document_view(doc)
		if not view or not view.breakdown:
			return ""
		totals = _total_lines(view)

		def money(value):
			return fmt_money(value, precision=2, currency=view.currency)

		return frappe.render_template(
			SUMMARY_ROWS_TEMPLATE,
			{
				"v": view,
				"totals": totals,
				"money": money,
				"percent": _percent,
				"left_cols": cint(left_cols),
				"label_cols": cint(label_cols),
			},
		)
	except Exception:
		frappe.log_error(title="E-invoice print: VAT summary rows")
		return ""


def _total_lines(view):
	"""(label, amount, bold) of the e-invoice totals, in print order."""
	t = view.totals
	totals = [("Items Net Total", t.line_total, False)]
	if t.charge_total:
		totals.append(("Charges", t.charge_total, False))
	return totals + [
		("Total Non-taxable Amount", t.non_taxable, False),
		("Total Taxable Amount", t.taxable, False),
		("Total Excluding VAT", t.excluding, False),
		("Total VAT Amount", t.tax, False),
		("Total Including VAT", t.including, True),
	]


def einvoice_totals(doc):
	"""The e-invoice totals for the items table, each as {label, amount, strong}
	with the amount formatted in the e-invoice currency. On a print with an
	e-invoice they replace the format's own Total / VAT / Grand Total rows
	(Finance, 01 Dec 2026); empty without an e-invoice, so the format prints
	its own rows."""
	try:
		view = einvoice_document_view(doc)
		if not view or not view.breakdown:
			return []
		return [
			frappe._dict(
				label=label,
				amount=fmt_money(value, precision=2, currency=view.currency),
				strong=strong,
			)
			for label, value, strong in _total_lines(view)
		]
	except Exception:
		frappe.log_error(title="E-invoice print: totals")
		return []


BANK_LINES = (
	("Beneficiary Name", "beneficiary"),
	("Bank Name", "bank"),
	("Account Number", "account"),
	("IBAN", "iban"),
	("SWIFT Code", "swift"),
)


def einvoice_bank_details_html(doc):
	"""The company's bank details (Company > E-Invoicing > Bank Details for
	Credit Transfer) on every Sales Invoice and credit note (return), whatever
	its payment means (Finance, 02 Dec 2026). Other documents only when their
	e-invoice was sent with Payment Means Code 30 - Credit transfer. Empty
	when the Company has no bank details."""
	if doc.get("doctype") != "Sales Invoice":
		view = einvoice_document_view(doc)
		if not view or view.header.get("payment_code") != "30":
			return ""
	values = frappe.db.get_value(
		"Company",
		doc.company,
		[
			"company_name",
			"custom_bank_beneficiary_name as beneficiary",
			"custom_bank_name as bank",
			"custom_bank_account_number as account",
			"custom_payee_iban as iban",
			"custom_bank_swift_code as swift",
		],
		as_dict=True,
	) or {}
	if not any((values.get(key) or "").strip() for key in ("bank", "account", "iban", "swift")):
		return ""  # no bank details on the Company (e.g. Oman / Bahrain companies)
	values["beneficiary"] = values.get("beneficiary") or values.get("company_name")
	lines = [
		f"<strong>{escape_html(label)}:</strong> {escape_html((values.get(key) or '').strip())}"
		for label, key in BANK_LINES
		if (values.get(key) or "").strip()
	]
	if not lines:
		return ""
	return '<div class="einv-bank-details" style="font-weight: normal; line-height: 1.6;">' + "<br>".join(lines) + "</div>"


def einvoice_vat_breakdown_rows(doc, left_cols=5, label_cols=3, bank_details=1):
	"""The VAT breakdown by Tax Category as the last rows of the items table's
	tfoot, across its first left_cols columns (the e-invoice totals are already
	in the rows above), with the bank details beside it when the e-invoice is
	a credit transfer (bank_details=0 for formats that print their own bank
	block). Without an e-invoice only the bank details row (if any) prints."""
	try:
		view = einvoice_document_view(doc)
		bank = einvoice_bank_details_html(doc) if cint(bank_details) else ""
		if not view or not view.breakdown:
			if not bank:
				return ""
			view = None

		def money(value):
			return fmt_money(value, precision=2, currency=view.currency if view else doc.get("currency"))

		return frappe.render_template(
			BREAKDOWN_ROWS_TEMPLATE,
			{
				"v": view,
				"money": money,
				"percent": _percent,
				"left_cols": cint(left_cols),
				"label_cols": cint(label_cols),
				"bank": bank,
			},
		)
	except Exception:
		frappe.log_error(title="E-invoice print: VAT breakdown rows")
		return ""


SUMMARY_BLOCK_TEMPLATE = "einvoice_erpgulf/templates/print/einvoice_summary_block.html"


def _company_bank_lines(doc):
	"""[(label, value)] of the Company's bank details for the print, [] when
	the Company has none (bank, account, IBAN and SWIFT all empty)."""
	values = frappe.db.get_value(
		"Company",
		doc.company,
		[
			"company_name",
			"custom_bank_beneficiary_name as beneficiary",
			"custom_bank_name as bank",
			"custom_bank_account_number as account",
			"custom_payee_iban as iban",
			"custom_bank_swift_code as swift",
		],
		as_dict=True,
	) or {}
	if not any((values.get(key) or "").strip() for key in ("bank", "account", "iban", "swift")):
		return []
	values["beneficiary"] = values.get("beneficiary") or values.get("company_name")
	return [(label, (values.get(key) or "").strip()) for label, key in BANK_LINES if (values.get(key) or "").strip()]


def _print_payment_mode(doc, view):
	"""'30 - Credit transfer': the e-invoice's payment means, else the one the
	invoice would send (its Payment Means Code / Payment Collection Term), else 1."""
	code = (view.header.get("payment_code") if view else "") or ""
	if not code:
		from einvoice_erpgulf.countries.ae.providers.marmin.adapter import document_payment_means_code

		code = document_payment_means_code(doc) or "1"
	name = PAYMENT_MEANS_NAMES.get(code)
	return f"{code} - {name}" if name else code


def einvoice_summary_block(doc, bank_details=1, terms=None):
	"""Below the items table (Finance, 02 Dec 2026): the VAT breakdown by Tax
	Category (with an e-invoice) and a Payment Details box with the Payment
	Mode and the company's bank details (every Sales Invoice, credit note and
	Credit Note Journal Entry).
	bank_details=0 for formats that print their own bank block (then no box).
	terms: the format's Terms and Conditions HTML, printed under the VAT table
	to fill the left column (the format then skips its own copy; patch
	einvoice_print_formats_summary_terms). Empty when there is nothing to show."""
	try:
		view = einvoice_document_view(doc)
		if view and not view.breakdown:
			view = None
		pay = []
		# Bank details are part of the e-invoice print: only for a company
		# with e-invoicing switched on.
		if cint(bank_details) and _enabled(doc.get("company")):
			bank = _company_bank_lines(doc) if doc.get("doctype") in ("Sales Invoice", "Journal Entry") else []
			if bank:
				pay = [(_("Payment Mode"), _print_payment_mode(doc, view))] + [(_(label), value) for label, value in bank]
		if not view and not pay:
			return ""

		def money(value):
			return fmt_money(value, precision=2, currency=view.currency if view else doc.get("currency"))

		return frappe.render_template(
			SUMMARY_BLOCK_TEMPLATE,
			{"v": view, "money": money, "percent": _percent, "pay": pay, "terms": (terms or "").strip()},
		)
	except Exception:
		frappe.log_error(title="E-invoice print: summary block")
		return ""


# ------------------------------------------------------ credit note print
NUMERIC_FIELDTYPES = {"Currency", "Float", "Int", "Percent"}


def _flip_negative_values(row):
	"""Negative numbers of one document or child row become positive (in place)."""
	for df in row.meta.fields:
		if df.fieldtype in NUMERIC_FIELDTYPES:
			value = row.get(df.fieldname)
			if isinstance(value, (int, float)) and value < 0:
				row.set(df.fieldname, -value)


def credit_note_print_without_minus(doc, method=None, print_settings=None):
	"""Sales Invoice before_print: a UAE credit note (return) prints its
	quantities and amounts without minus signs (FTA, Finance 02 Dec 2026).
	Only the copy being printed changes; nothing is saved. The e-invoice view
	is worked out first, from the real values."""
	if not cint(doc.get("is_return")) or doc.get("docstatus") == 2:
		return
	if frappe.get_cached_value("Company", doc.company, "country") != "United Arab Emirates":
		return
	if not _enabled(doc.company):
		# e-invoicing switched off: the credit note prints as it always did
		return
	try:
		einvoice_document_view(doc)
	except Exception:
		frappe.log_error(title="E-invoice print: credit note view")
	_flip_negative_values(doc)
	for table in doc.meta.get_table_fields():
		for row in doc.get(table.fieldname) or []:
			_flip_negative_values(row)

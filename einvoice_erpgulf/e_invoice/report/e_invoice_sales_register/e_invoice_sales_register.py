"""E-Invoice Sales Register (Newcom, 27 Dec 2026).

One row per Sales Invoice with everything needed to follow up its e-invoice:
customer and TRN, Transaction Type Code, amounts, provider status, FTA
reporting status, one combined E-Invoice Stage, send attempts, the provider's
document ID and the reason when it was rejected or failed. The E-Invoice
Dashboard cards open this report with the same Company, dates and status group,
and both use core/sales_status.py, so the card count and the row count agree.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate

from einvoice_erpgulf.core import sales_status as ss

DOC_STATUS = {0: "Draft", 1: "Submitted", 2: "Cancelled"}
BASE_FIELDS = [
	"name",
	"posting_date",
	"company",
	"customer",
	"customer_name",
	"tax_id",
	"is_return",
	"return_against",
	"docstatus",
	"currency",
	"net_total",
	"total_taxes_and_charges",
	"grand_total",
	"base_grand_total",
	"custom_einvoice_status",
	"custom_reporting_status",
	"custom_document_id",
	"custom_einvoice_send_attempts",
	"custom_einvoice_next_retry",
	"owner",
]
OPTIONAL_FIELDS = ("custom_einvoice_transaction_type_code",)


def execute(filters=None):
	filters = frappe._dict(filters or {})
	from_date = getdate(filters.from_date) if filters.from_date else None
	to_date = getdate(filters.to_date) if filters.to_date else None
	if from_date and to_date and from_date > to_date:
		frappe.throw(_("From Date must be on or before To Date."))

	has_code = all(frappe.get_meta("Sales Invoice").has_field(f) for f in OPTIONAL_FIELDS)
	rows = get_rows(filters, from_date, to_date, has_code)
	columns = get_columns(filters, has_code)
	chart, summary = get_chart(rows), get_summary(rows, filters.company)
	if cint(filters.group_by_customer):
		rows = group_by_customer(rows)
	return columns, rows, None, chart, summary


def group_by_customer(rows):
	"""One row per customer (invoice count, totals, how many need attention)
	with that customer's invoices under it, for the report's tree view.
	Customers are in name order; their invoices keep the report order."""
	groups = {}
	for row in rows:
		groups.setdefault(row["customer"], []).append(row)
	out = []
	for customer, children in sorted(
		groups.items(), key=lambda g: ((g[1][0]["customer_name"] or g[0] or "").lower(), g[0] or "")
	):
		first = children[0]
		one = lambda key: first[key] if all(c[key] == first[key] for c in children) else None  # noqa: E731
		currency, company_currency = one("currency"), one("company_currency")
		parent = {
			"is_group": 1,
			"indent": 0,
			"customer_name": first["customer_name"] or customer,
			"customer": customer,
			"tax_id": one("tax_id"),
			"company": one("company"),
			"invoice_count": len(children),
			"attention_count": sum(1 for c in children if c.get("reason")),
			"currency": currency,
			"company_currency": company_currency,
			"base_grand_total": sum(flt(c["base_grand_total"]) for c in children) if company_currency else None,
		}
		if currency:
			for key in ("net_total", "vat_amount", "grand_total"):
				parent[key] = sum(flt(c[key]) for c in children)
		out.append(parent)
		for child in children:
			child["indent"] = 1
			out.append(child)
	return out


def get_columns(filters, has_code):
	columns = [
		{"fieldname": "customer_name", "label": _("Customer Name"), "fieldtype": "Data", "width": 220},
		{"fieldname": "customer", "label": _("Customer"), "fieldtype": "Link", "options": "Customer", "width": 110},
		{"fieldname": "name", "label": _("Invoice"), "fieldtype": "Link", "options": "Sales Invoice", "width": 170},
		{"fieldname": "posting_date", "label": _("Date"), "fieldtype": "Date", "width": 100},
		{"fieldname": "document_type", "label": _("Document Type"), "fieldtype": "Data", "width": 115},
		{"fieldname": "stage", "label": _("E-Invoice Stage"), "fieldtype": "Data", "width": 165},
		{"fieldname": "einvoice_status", "label": _("E-Invoice Status"), "fieldtype": "Data", "width": 125},
		{"fieldname": "reporting_status", "label": _("Reporting Status"), "fieldtype": "Data", "width": 135},
		{"fieldname": "reason_type", "label": _("Reason Type"), "fieldtype": "Data", "width": 200},
		{"fieldname": "reason", "label": _("Reason"), "fieldtype": "Data", "width": 320},
		{"fieldname": "tax_id", "label": _("Customer TRN"), "fieldtype": "Data", "width": 140},
	]
	if has_code:
		columns.append(
			{"fieldname": "transaction_type_code", "label": _("Transaction Type Code"), "fieldtype": "Data", "width": 150}
		)
	columns += [
		{"fieldname": "currency", "label": _("Currency"), "fieldtype": "Link", "options": "Currency", "width": 80},
		{"fieldname": "net_total", "label": _("Net Total"), "fieldtype": "Currency", "options": "currency", "width": 120},
		{"fieldname": "vat_amount", "label": _("VAT"), "fieldtype": "Currency", "options": "currency", "width": 110},
		{"fieldname": "grand_total", "label": _("Grand Total"), "fieldtype": "Currency", "options": "currency", "width": 130},
		{"fieldname": "base_grand_total", "label": _("Grand Total (Company Currency)"), "fieldtype": "Currency", "options": "company_currency", "width": 150},
		{"fieldname": "return_against", "label": _("Return Against"), "fieldtype": "Link", "options": "Sales Invoice", "width": 150},
		{"fieldname": "document_status", "label": _("Document Status"), "fieldtype": "Data", "width": 110},
		{"fieldname": "send_attempts", "label": _("Send Attempts"), "fieldtype": "Int", "width": 110},
		{"fieldname": "next_retry", "label": _("Next Retry"), "fieldtype": "Datetime", "width": 150},
		{"fieldname": "document_id", "label": _("Provider Document ID"), "fieldtype": "Data", "width": 220},
		{"fieldname": "company", "label": _("Company"), "fieldtype": "Link", "options": "Company", "width": 200},
		{"fieldname": "owner", "label": _("Created By"), "fieldtype": "Link", "options": "User", "width": 150},
		{"fieldname": "company_currency", "label": _("Company Currency"), "fieldtype": "Link", "options": "Currency", "hidden": 1},
		# Used by the Top Failure Reasons panel: what to check, and whether the
		# fix is on the customer or the invoice.
		{"fieldname": "reason_hint", "label": _("Reason Hint"), "fieldtype": "Data", "hidden": 1},
		{"fieldname": "reason_for", "label": _("Reason For"), "fieldtype": "Data", "hidden": 1},
	]
	return columns


def get_rows(filters, from_date, to_date, has_code):
	group = filters.status if filters.status in ss.GROUPS else None
	list_filters = []
	if filters.company:
		list_filters.append(["company", "=", filters.company])
	if from_date:
		list_filters.append(["posting_date", ">=", from_date])
	if to_date:
		list_filters.append(["posting_date", "<=", to_date])
	if filters.customer:
		list_filters.append(["customer", "=", filters.customer])
	if filters.document_type == "Invoice":
		list_filters.append(["is_return", "=", 0])
	elif filters.document_type == "Credit Note":
		list_filters.append(["is_return", "=", 1])
	docstatus = ss.docstatus_filter(group)
	if docstatus is not None:
		list_filters.append(["docstatus", "=", docstatus])
	if has_code and filters.transaction_type_code:
		list_filters.append(["custom_einvoice_transaction_type_code", "like", f"%{filters.transaction_type_code.strip()}%"])

	# The status group narrows the query in the database (a superset); stage_of()
	# below makes the exact decision. Without this, a small group such as
	# Success From ASP read every invoice of the period.
	group_filters, or_filters = ss.group_query_filters(group)
	list_filters += group_filters
	if filters.only_attention and not or_filters:
		or_filters = ss.ATTENTION_OR_FILTERS
	# From E-Invoice Starting Date (set by the dashboard links): invoices from
	# that date plus older ones that went to e-invoicing. Groups with their own
	# OR filters hold only e-invoiced invoices, so the rule adds nothing there.
	if cint(filters.from_start_date):
		start_filters, start_or = ss.start_date_filters(group, ss.einvoice_start_date(), filters.only_attention)
		list_filters += start_filters
		if start_or:
			or_filters = start_or

	fields = BASE_FIELDS + (list(OPTIONAL_FIELDS) if has_code else [])
	# get_list applies the user's permissions (for example a Company restriction).
	records = frappe.get_list(
		"Sales Invoice",
		filters=list_filters,
		or_filters=or_filters,
		fields=fields,
		order_by="posting_date desc, name desc",
		limit_page_length=0,
	)

	currencies = {}
	rows = []
	for r in records:
		stage = ss.stage_of(r.docstatus, r.custom_einvoice_status, r.custom_reporting_status)
		if not ss.in_group(group, stage, r.custom_einvoice_status, r.custom_einvoice_send_attempts):
			continue
		if filters.only_attention and not ss.needs_attention(stage, r.custom_einvoice_send_attempts):
			continue
		if r.company not in currencies:
			currencies[r.company] = frappe.get_cached_value("Company", r.company, "default_currency")
		rows.append(
			{
				"name": r.name,
				"posting_date": r.posting_date,
				"document_type": _("Credit Note") if r.is_return else _("Invoice"),
				"stage": stage,
				"einvoice_status": r.custom_einvoice_status or _("Not Submitted"),
				"reporting_status": ss.reporting_label(r.custom_reporting_status),
				"reason": "",
				"reason_type": "",
				"reason_hint": "",
				"reason_for": "",
				"customer": r.customer,
				"customer_name": r.customer_name,
				"tax_id": r.tax_id,
				"transaction_type_code": r.get("custom_einvoice_transaction_type_code"),
				"currency": r.currency,
				"net_total": r.net_total,
				"vat_amount": r.total_taxes_and_charges,
				"grand_total": r.grand_total,
				"base_grand_total": r.base_grand_total,
				"company_currency": currencies[r.company],
				"return_against": r.return_against,
				"document_status": _(DOC_STATUS.get(cint(r.docstatus), "")),
				"send_attempts": cint(r.custom_einvoice_send_attempts),
				"next_retry": r.custom_einvoice_next_retry,
				"document_id": r.custom_document_id,
				"company": r.company,
				"owner": r.owner,
				"_attention": ss.needs_attention(stage, r.custom_einvoice_send_attempts),
			}
		)
	add_reasons(rows)
	for row in rows:
		row.pop("_attention", None)
	return rows


def add_reasons(rows):
	"""Reason for rows that need attention (core/sales_status.attention_reason,
	the same reading as the invoice form). Only these rows' long response
	fields are fetched."""
	wanted = {row["name"]: row for row in rows if row["_attention"]}
	names = list(wanted)
	for start in range(0, len(names), 500):
		for r in frappe.get_all(
			"Sales Invoice",
			filters={"name": ["in", names[start : start + 500]]},
			fields=["name", "custom_submit_response", "custom_document_status_response"],
		):
			row = wanted[r.name]
			row["reason"] = ss.attention_reason(
				row["stage"], row["einvoice_status"], r.custom_submit_response, r.custom_document_status_response
			)
			info = ss.reason_info(row["reason"])
			row["reason_type"] = info["label"]
			row["reason_hint"] = info["hint"]
			row["reason_for"] = info["subject"]


def get_chart(rows):
	if not rows:
		return None
	counts = {stage: 0 for stage in ss.STAGES}
	for row in rows:
		counts[row["stage"]] += 1
	labels = [stage for stage in ss.STAGES if counts[stage]]
	return {
		"data": {
			"labels": [_(label) for label in labels],
			"datasets": [{"name": _("Sales Invoices"), "values": [counts[label] for label in labels]}],
		},
		"type": "bar",
		"height": 220,
		"colors": ["#2490EF"],
		"fieldtype": "Int",
	}


def get_summary(rows, company):
	submitted = [row for row in rows if row["stage"] in ss.SUBMITTED_STAGES]
	reported = sum(1 for row in submitted if row["stage"] == ss.REPORTED)
	waiting = sum(1 for row in submitted if row["stage"] == ss.WAITING)
	attention = sum(1 for row in rows if row["reason"])
	sent = sum(1 for row in submitted if row["stage"] not in (ss.NOT_SUBMITTED, ss.QUEUED))
	summary = [
		{"label": _("Sales Invoices"), "value": len(rows), "datatype": "Int", "indicator": "Blue"},
		{"label": _("Reported to FTA"), "value": reported, "datatype": "Int", "indicator": "Green"},
		{"label": _("Waiting for FTA"), "value": waiting, "datatype": "Int", "indicator": "Blue"},
		{"label": _("Needs Attention"), "value": attention, "datatype": "Int", "indicator": "Red" if attention else "Gray"},
		{
			"label": _("Reported of Sent"),
			"value": f"{flt(reported * 100.0 / sent, 1) if sent else 0}%",
			"datatype": "Data",
			"indicator": "Green",
		},
	]
	if company:
		currency = frappe.get_cached_value("Company", company, "default_currency")
		summary.append(
			{
				"label": _("Submitted Amount"),
				"value": sum(flt(row["base_grand_total"]) for row in submitted),
				"datatype": "Currency",
				"currency": currency,
				"indicator": "Gray",
			}
		)
	return summary

"""E-Invoice Daily Reconciliation (Newcom, 18 Dec 2026).

One row per posting date and document type (Invoice / Credit Note) of the
submitted Sales Invoices of a Company: how many were submitted, sent to the
provider, reported to the FTA, still waiting, not sent, rejected or stuck.
"Sent to Provider" is the number to match against the provider's portal for
the same date and document type; "Not Reported Yet" is what still needs work.
"""

import frappe
from frappe import _
from frappe.utils import add_days, getdate, today

COUNTS = (
	# fieldname, label, SQL condition
	("submitted", "Submitted", "1=1"),
	("sent", "Sent to Provider", "si.custom_einvoice_status in ('Success', 'Rejected')"),
	("reported", "Reported to FTA", "lower(ifnull(si.custom_reporting_status, '')) = 'reported'"),
	(
		"waiting",
		"Waiting for FTA",
		"si.custom_einvoice_status = 'Success' and lower(ifnull(si.custom_reporting_status, '')) "
		"not in ('reported', 'rejected', 'failed')",
	),
	("not_sent", "Not Sent", "si.custom_einvoice_status = 'Not Submitted'"),
	("queued", "Queued", "si.custom_einvoice_status = 'Queued'"),
	("rejected", "Rejected / Failed", "lower(ifnull(si.custom_reporting_status, '')) in ('rejected', 'failed')"),
	("not_tried", "Never Sent", "ifnull(si.custom_einvoice_status, '') = ''"),
)


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.company:
		frappe.throw(_("Please select a Company."))
	from_date = getdate(filters.from_date or add_days(today(), -6))
	to_date = getdate(filters.to_date or today())
	if from_date > to_date:
		frappe.throw(_("From Date must be on or before To Date."))
	return get_columns(), get_data(filters.company, from_date, to_date, filters.get("only_gaps")), _message()


def get_columns():
	columns = [
		{"fieldname": "posting_date", "label": _("Date"), "fieldtype": "Date", "width": 115},
		{"fieldname": "document_type", "label": _("Document Type"), "fieldtype": "Data", "width": 130},
	]
	for fieldname, label, _condition in COUNTS:
		width = 150 if fieldname == "rejected" else 135
		columns.append({"fieldname": fieldname, "label": _(label), "fieldtype": "Int", "width": width})
	columns += [
		{"fieldname": "not_reported", "label": _("Not Reported Yet"), "fieldtype": "Int", "width": 140},
		{"fieldname": "amount", "label": _("Submitted Amount"), "fieldtype": "Currency", "options": "currency", "width": 160},
		{"fieldname": "reported_amount", "label": _("Reported Amount"), "fieldtype": "Currency", "options": "currency", "width": 160},
		{"fieldname": "currency", "label": _("Currency"), "fieldtype": "Link", "options": "Currency", "hidden": 1},
	]
	return columns


def get_data(company, from_date, to_date, only_gaps=False):
	counts = ",\n".join(f"sum(case when {condition} then 1 else 0 end) as {fieldname}" for fieldname, _l, condition in COUNTS)
	rows = frappe.db.sql(
		f"""
		select si.posting_date, si.is_return, {counts},
			sum(si.base_grand_total) as amount,
			sum(case when lower(ifnull(si.custom_reporting_status, '')) = 'reported'
				then si.base_grand_total else 0 end) as reported_amount
		from `tabSales Invoice` si
		where si.docstatus = 1 and si.company = %(company)s
			and si.posting_date between %(from_date)s and %(to_date)s
		group by si.posting_date, si.is_return
		order by si.posting_date desc, si.is_return
		""",
		{"company": company, "from_date": from_date, "to_date": to_date},
		as_dict=True,
	)
	currency = frappe.get_cached_value("Company", company, "default_currency")
	data = []
	for row in rows:
		for fieldname, _label, _condition in COUNTS:
			row[fieldname] = int(row[fieldname] or 0)
		row.document_type = _("Credit Note") if row.is_return else _("Invoice")
		row.not_reported = row.submitted - row.reported
		row.currency = currency
		if only_gaps and not row.not_reported:
			continue
		data.append(row)
	return data


# ---------------------------------------------------------------- drawer
NOT_REPORTED_CONDITION = "lower(ifnull(si.custom_reporting_status, '')) != 'reported'"
DRAWER_LIMIT = 500


def _bucket_condition(bucket):
	if bucket == "not_reported":
		return NOT_REPORTED_CONDITION
	for fieldname, _label, condition in COUNTS:
		if fieldname == bucket:
			return condition
	frappe.throw(_("Unknown column {0}.").format(bucket))


def _bucket_label(bucket):
	if bucket == "not_reported":
		return _("Not Reported Yet")
	return next(_(label) for fieldname, label, _c in COUNTS if fieldname == bucket)


def _note(row):
	"""Short explanation for an invoice that still needs work."""
	from einvoice_erpgulf.core.failure_notification import (
		REJECTED_STATUSES,
		STUCK_REASON,
		invoice_item_codes,
		one_line,
		rejection_reason,
		submit_failure_reason,
	)

	reporting = (row.custom_reporting_status or "").lower()
	if reporting in REJECTED_STATUSES:
		return rejection_reason(row.custom_document_status_response)
	if row.custom_einvoice_status == "Not Submitted":
		return one_line(submit_failure_reason(row.custom_submit_response, invoice_item_codes(row.name)))
	if row.custom_einvoice_status == "Queued":
		return STUCK_REASON if row.modified < frappe.utils.add_to_date(frappe.utils.now_datetime(), hours=-1) else _(
			"Waiting in the send queue."
		)
	if row.custom_einvoice_status == "Success" and reporting != "reported":
		return _("Accepted by the provider, waiting for the FTA to confirm.")
	if not row.custom_einvoice_status:
		return _("Submitted while e-invoicing was off, or before go-live.")
	return ""


@frappe.whitelist()
def get_invoices(company, from_date, to_date, bucket, posting_date=None, is_return=None):
	"""Invoices behind one number of the report (the drawer). posting_date and
	is_return empty = the Total row (whole date range, both document types)."""
	frappe.has_permission("Sales Invoice", "read", throw=True)
	condition = _bucket_condition(bucket)
	values = {"company": company, "from_date": getdate(from_date), "to_date": getdate(to_date)}
	extra = ""
	if posting_date:
		extra += " and si.posting_date = %(posting_date)s"
		values["posting_date"] = getdate(posting_date)
	if is_return not in (None, ""):
		extra += " and si.is_return = %(is_return)s"
		values["is_return"] = 1 if frappe.utils.cint(is_return) else 0

	where = f"""
		si.docstatus = 1 and si.company = %(company)s
		and si.posting_date between %(from_date)s and %(to_date)s
		{extra} and ({condition})"""
	total = frappe.db.sql(f"select count(*) from `tabSales Invoice` si where {where}", values)[0][0]
	rows = frappe.db.sql(
		f"""
		select si.name, si.customer, si.customer_name, si.posting_date, si.grand_total, si.currency,
			si.is_return, si.return_against, si.custom_einvoice_status, si.custom_reporting_status,
			si.custom_document_id, si.custom_einvoice_send_attempts, si.custom_einvoice_next_retry,
			si.custom_submit_response, si.custom_document_status_response, si.modified
		from `tabSales Invoice` si
		where {where}
		order by si.posting_date desc, si.name desc
		limit {DRAWER_LIMIT}
		""",
		values,
		as_dict=True,
	)
	invoices = []
	for row in rows:
		invoices.append(
			{
				"name": row.name,
				"customer": row.customer,
				"customer_name": row.customer_name,
				"posting_date": row.posting_date,
				"grand_total": row.grand_total,
				"currency": row.currency,
				"document_type": _("Credit Note") if row.is_return else _("Invoice"),
				"return_against": row.return_against,
				"einvoice_status": row.custom_einvoice_status or "",
				"reporting_status": (row.custom_reporting_status or "").lower(),
				"document_id": row.custom_document_id if (row.custom_document_id or "").upper() != "NOT SUBMITTED" else "",
				"attempts": frappe.utils.cint(row.custom_einvoice_send_attempts),
				"next_retry": row.custom_einvoice_next_retry,
				"note": _note(row),
			}
		)
	return {"label": _bucket_label(bucket), "total": total, "shown": len(invoices), "invoices": invoices}


def _message():
	return _(
		"Match <b>Sent to Provider</b> with the provider portal count for the same date and document type. "
		"<b>Not Reported Yet</b> = Submitted minus Reported to FTA. Never Sent = submitted while e-invoicing "
		"was off, or before go-live."
	)

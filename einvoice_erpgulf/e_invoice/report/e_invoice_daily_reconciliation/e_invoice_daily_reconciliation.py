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
	("sent", "Sent to Provider", "si.custom_einvoice_status = 'Success'"),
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
		columns.append({"fieldname": fieldname, "label": _(label), "fieldtype": "Int", "width": 135})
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


def _message():
	return _(
		"Match <b>Sent to Provider</b> with the provider portal count for the same date and document type. "
		"<b>Not Reported Yet</b> = Submitted minus Reported to FTA. Never Sent = submitted while e-invoicing "
		"was off, or before go-live."
	)

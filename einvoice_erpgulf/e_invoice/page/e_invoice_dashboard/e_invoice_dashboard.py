import frappe
from frappe import _
from frappe.utils import cint, getdate

# Columns the list can be sorted by (request value -> SQL column).
SORT_FIELDS = {
	"name": "name",
	"customer": "customer_name",
	"posting_date": "posting_date",
	"reporting": "custom_reporting_status",
	"einvoice": "custom_einvoice_status",
	"grand_total": "grand_total",
}
DOCSTATUS = {"draft": 0, "submitted": 1, "cancelled": 2}
PAGE_SIZES = (20, 50, 100)


@frappe.whitelist()
def get_sales_invoices(
	search=None,
	company=None,
	from_date=None,
	to_date=None,
	document_type=None,
	einvoice_status=None,
	reporting_status=None,
	docstatus="submitted",
	sort_by="posting_date",
	sort_order="desc",
	page=1,
	page_size=20,
):
	"""Sales Invoices for the E-Invoice Dashboard list: search, filters, sorting
	and paging done here, so the list works over every invoice, not one page."""
	frappe.has_permission("Sales Invoice", "read", throw=True)

	filters = []
	if docstatus in DOCSTATUS:
		filters.append(["docstatus", "=", DOCSTATUS[docstatus]])
	if company:
		filters.append(["company", "=", company])
	if from_date:
		filters.append(["posting_date", ">=", getdate(from_date)])
	if to_date:
		filters.append(["posting_date", "<=", getdate(to_date)])
	if document_type == "invoice":
		filters.append(["is_return", "=", 0])
	elif document_type == "credit_note":
		filters.append(["is_return", "=", 1])
	if einvoice_status:
		filters.append(["custom_einvoice_status", "=", einvoice_status])
	if reporting_status == "none":
		filters.append(["custom_reporting_status", "is", "not set"])
	elif reporting_status:
		filters.append(["custom_reporting_status", "=", reporting_status])

	or_filters = None
	search = (search or "").strip()
	if search:
		like = f"%{search}%"
		or_filters = [
			["name", "like", like],
			["customer", "like", like],
			["customer_name", "like", like],
			["custom_document_id", "like", like],
		]

	column = SORT_FIELDS.get(sort_by, "posting_date")
	direction = "asc" if sort_order == "asc" else "desc"
	page_size = cint(page_size) if cint(page_size) in PAGE_SIZES else 20
	page = max(cint(page), 1)

	total = frappe.get_list(
		"Sales Invoice",
		filters=filters,
		or_filters=or_filters,
		fields=["count(name) as total"],
	)[0].total

	rows = frappe.get_list(
		"Sales Invoice",
		filters=filters,
		or_filters=or_filters,
		fields=[
			"name",
			"customer",
			"customer_name",
			"company",
			"posting_date",
			"is_return",
			"docstatus",
			"currency",
			"grand_total",
			"custom_einvoice_status",
			"custom_reporting_status",
		],
		order_by=f"{column} {direction}, name desc",
		start=(page - 1) * page_size,
		page_length=page_size,
	)
	return {"total": total, "page": page, "page_size": page_size, "rows": rows}

import frappe
from frappe import _
from frappe.utils import add_days, add_months, cint, flt, formatdate, getdate

from einvoice_erpgulf.core import sales_status as ss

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
	from_start_date=0,
):
	"""Sales Invoices for the E-Invoice Dashboard list: search, filters, sorting
	and paging done here, so the list works over every invoice, not one page.
	from_start_date applies the E-Invoice Starting Date rule (invoices from that
	date plus older ones that went to e-invoicing)."""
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

	fields = [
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
	]
	order_by = f"{column} {direction}, name desc"
	start = einvoice_start_date() if cint(from_start_date) else None
	if not start:
		total = frappe.get_list("Sales Invoice", filters=filters, or_filters=or_filters, fields=["count(name) as total"])[0].total
		rows = frappe.get_list(
			"Sales Invoice",
			filters=filters,
			or_filters=or_filters,
			fields=fields,
			order_by=order_by,
			start=(page - 1) * page_size,
			page_length=page_size,
		)
		return {"total": total, "page": page, "page_size": page_size, "rows": rows}

	# Starting date rule with the search's own OR filters: one query for invoices
	# from the starting date, one for the (few) older ones that went to
	# e-invoicing, merged in sort order for the page.
	older = frappe.get_list(
		"Sales Invoice",
		filters=filters + [["posting_date", "<", start]],
		or_filters=ss.SENT_OR_FILTERS,
		pluck="name",
		limit_page_length=0,
	)
	parts = [filters + [["posting_date", ">=", start]]]
	if older:
		parts.append(filters + [["name", "in", older]])
	total, rows, need = 0, [], page * page_size
	for part in parts:
		total += frappe.get_list("Sales Invoice", filters=part, or_filters=or_filters, fields=["count(name) as total"])[0].total
		rows += frappe.get_list(
			"Sales Invoice", filters=part, or_filters=or_filters, fields=fields, order_by=order_by, page_length=need
		)
	if len(parts) > 1:
		rows.sort(key=lambda r: r.name, reverse=True)  # tie-break: name desc
		# Same order as the database: empty values first when ascending, text
		# without regard to case.
		def key(r):
			value = r[column]
			if value is None:
				return (0, "")
			return (1, value.lower() if isinstance(value, str) else value)

		rows.sort(key=key, reverse=direction == "desc")
	rows = rows[(page - 1) * page_size : need]
	return {"total": total, "page": page, "page_size": page_size, "rows": rows}


# Most invoices the attention popup lists; the report shows them all.
ATTENTION_POPUP_LIMIT = 500


@frappe.whitelist()
def get_attention_invoices(company=None, from_date=None, to_date=None):
	"""Invoices needing attention for the dashboard popup: the same invoices the
	attention button counts and the E-Invoice Sales Register shows for status
	Needs Attention, latest first, each with its stage and short reason. They
	all went to e-invoicing, so the starting date rule keeps every one."""
	frappe.has_permission("Sales Invoice", "read", throw=True)

	filters = [["docstatus", "=", 1]]
	if company:
		filters.append(["company", "=", company])
	if from_date:
		filters.append(["posting_date", ">=", getdate(from_date)])
	if to_date:
		filters.append(["posting_date", "<=", getdate(to_date)])

	# Light pass to pick the invoices, then read the long provider responses
	# for the listed ones only.
	picked = []
	total = 0
	for r in frappe.get_list(
		"Sales Invoice",
		filters=filters,
		or_filters=ss.ATTENTION_OR_FILTERS,
		fields=["name", "custom_einvoice_status", "custom_reporting_status", "custom_einvoice_send_attempts"],
		order_by="posting_date desc, name desc",
		limit_page_length=0,
	):
		stage = ss.stage_of(1, r.custom_einvoice_status, r.custom_reporting_status)
		if not ss.needs_attention(stage, r.custom_einvoice_send_attempts):
			continue
		total += 1
		if len(picked) < ATTENTION_POPUP_LIMIT:
			picked.append(r.name)

	rows = []
	if picked:
		for r in frappe.get_list(
			"Sales Invoice",
			filters=[["name", "in", picked]],
			fields=[
				"name",
				"posting_date",
				"customer",
				"customer_name",
				"company",
				"is_return",
				"currency",
				"grand_total",
				"custom_einvoice_status",
				"custom_reporting_status",
				"custom_submit_response",
				"custom_document_status_response",
			],
			order_by="posting_date desc, name desc",
			limit_page_length=0,
		):
			stage = ss.stage_of(1, r.custom_einvoice_status, r.custom_reporting_status)
			info = ss.reason_info(
				ss.attention_reason(
					stage, r.custom_einvoice_status, r.custom_submit_response, r.custom_document_status_response
				)
			)
			rows.append(
				{
					"name": r.name,
					"posting_date": r.posting_date,
					"customer": r.customer,
					"customer_name": r.customer_name,
					"company": r.company,
					"is_return": cint(r.is_return),
					"currency": r.currency,
					"grand_total": flt(r.grand_total),
					"stage": stage,
					"reason": info["label"],
					"hint": info["hint"],
				}
			)
	return {"total": total, "limit": ATTENTION_POPUP_LIMIT, "rows": rows}


# ---------------------------------------------------------------- cards and charts
# Card keys (core/sales_status.py groups) in the order the dashboard shows them.
CARD_GROUPS = ("submitted", "reported", "success", "waiting", "rejected", "failed", "not_submitted", "cancelled")
TOP_CUSTOMERS = 8
TOP_REASONS = 6
# Reasons are read from the stored provider responses of the latest invoices
# needing attention; this caps the long text read for a bad period.
REASON_SAMPLE = 1000
# Stages of invoices sent to the provider: the trend chart shows these only, so
# the many invoices from before e-invoicing started do not flatten it.
SENT_STAGES = (ss.REPORTED, ss.WAITING, ss.REJECTED, ss.FAILED, ss.QUEUED)


@frappe.whitelist()
def get_filter_defaults():
	"""Company the dashboard opens with: the user's default Company when it
	sends e-invoices, else the only Company that does, else all Companies."""
	frappe.has_permission("Sales Invoice", "read", throw=True)
	enabled = frappe.get_all("Company", filters={"custom_einvoice_enabled": 1}, pluck="name") if frappe.get_meta(
		"Company"
	).has_field("custom_einvoice_enabled") else []
	default = frappe.defaults.get_user_default("Company")
	if default and default in enabled:
		company = default
	elif len(enabled) == 1:
		company = enabled[0]
	else:
		company = ""
	return {"company": company}


def _einvoice_enabled(company):
	if not frappe.get_meta("Company").has_field("custom_einvoice_enabled"):
		return False
	return bool(cint(frappe.get_cached_value("Company", company, "custom_einvoice_enabled")))


def _bucket(posting_date, granularity):
	d = getdate(posting_date)
	if granularity == "day":
		return d
	if granularity == "week":
		return add_days(d, -d.weekday())
	return d.replace(day=1)


def _granularity(from_date, to_date, first, last):
	start = getdate(from_date) if from_date else first
	end = getdate(to_date) if to_date else last
	if not start or not end:
		return "month", start, end
	days = (end - start).days + 1
	if days <= 31:
		return "day", start, end
	if days <= 120:
		return "week", start, end
	return "month", start, end


def _buckets(start, end, granularity):
	"""Every bucket between start and end, so quiet days still show as zero."""
	if not start or not end:
		return []
	out, current, last = [], _bucket(start, granularity), _bucket(end, granularity)
	while current <= last and len(out) < 400:
		out.append(current)
		if granularity == "day":
			current = add_days(current, 1)
		elif granularity == "week":
			current = add_days(current, 7)
		else:
			current = add_months(current, 1)
	return out


def _bucket_label(d, granularity):
	if granularity == "month":
		return d.strftime("%b %Y")
	return formatdate(d, "dd MMM")


def einvoice_start_date():
	"""E-Invoice Starting Date from E-Invoice Settings, or None."""
	return ss.einvoice_start_date()


def not_submitted_window(from_date, to_date, all_dates):
	"""What the Not Submitted card counts: every date when all_dates is set,
	else the chosen range under the E-Invoice Starting Date rule. "from" is the
	first date shown on the card."""
	start = einvoice_start_date()
	if all_dates:
		return {"from": None, "to": None, "start_date": start, "all": True, "empty": False}
	window_from = getdate(from_date) if from_date else None
	window_to = getdate(to_date) if to_date else None
	if start and (not window_from or start > window_from):
		window_from = start
	return {"from": window_from, "to": window_to, "start_date": start, "all": False, "empty": False}


def _all_not_submitted(company):
	"""Count and amount of submitted invoices with no e-invoice, every date
	(the All Not Submitted tick)."""
	result = {"count": 0, "amount": 0.0}
	filters = [["docstatus", "=", 1]]
	if company:
		filters.append(["company", "=", company])
	for r in frappe.get_list(
		"Sales Invoice",
		filters=filters,
		fields=["custom_einvoice_status", "custom_reporting_status", "count(name) as count", "sum(base_grand_total) as amount"],
		group_by="custom_einvoice_status, custom_reporting_status",
		limit_page_length=0,
	):
		if ss.stage_of(1, r.custom_einvoice_status, r.custom_reporting_status) == ss.NOT_SUBMITTED:
			result["count"] += cint(r.count)
			result["amount"] += flt(r.amount)
	return result


@frappe.whitelist()
def get_dashboard_data(company=None, from_date=None, to_date=None, all_not_submitted=0):
	"""Card counts, the stage trend, stage split by document type, reporting
	status and the customers with the most invoices needing attention, for one
	Company (or all) and date range. Stages and groups come from
	core/sales_status.py, the same rules the E-Invoice Sales Register uses."""
	frappe.has_permission("Sales Invoice", "read", throw=True)

	filters = []
	if company:
		filters.append(["company", "=", company])
	if from_date:
		filters.append(["posting_date", ">=", getdate(from_date)])
	if to_date:
		filters.append(["posting_date", "<=", getdate(to_date)])

	# E-Invoice Starting Date rule: invoices from that date, plus older ones
	# that went to e-invoicing (core/sales_status.start_date_filters). The
	# attention panels read invoices that all went to e-invoicing, so they
	# need no extra rule.
	start = einvoice_start_date()
	start_filters, start_or = ss.start_date_filters("submitted", start)
	rows = frappe.get_list(
		"Sales Invoice",
		filters=filters + start_filters,
		or_filters=start_or,
		fields=[
			"posting_date",
			"docstatus",
			"is_return",
			"custom_einvoice_status",
			"custom_reporting_status",
			"custom_einvoice_send_attempts",
			"count(name) as count",
			"sum(base_grand_total) as amount",
		],
		group_by="posting_date, docstatus, is_return, custom_einvoice_status, custom_reporting_status, custom_einvoice_send_attempts",
		order_by="posting_date asc",
		limit_page_length=0,
	)

	cards = {key: {"count": 0, "amount": 0.0} for key in CARD_GROUPS}
	stages = {stage: 0 for stage in ss.STAGES}
	by_type = {"invoice": {s: 0 for s in ss.SUBMITTED_STAGES}, "credit_note": {s: 0 for s in ss.SUBMITTED_STAGES}}
	trend_rows = []
	attention = 0
	first = last = None
	for r in rows:
		count = cint(r.count)
		stage = ss.stage_of(r.docstatus, r.custom_einvoice_status, r.custom_reporting_status)
		stages[stage] += count
		for key in cards:
			if ss.in_group(key, stage, r.custom_einvoice_status, r.custom_einvoice_send_attempts):
				cards[key]["count"] += count
				cards[key]["amount"] += flt(r.amount)
		if ss.needs_attention(stage, r.custom_einvoice_send_attempts):
			attention += count
		if stage in ss.SUBMITTED_STAGES:
			by_type["credit_note" if cint(r.is_return) else "invoice"][stage] += count
		if stage in SENT_STAGES:
			trend_rows.append((r.posting_date, stage, count))
			first = first or getdate(r.posting_date)
			last = getdate(r.posting_date)

	granularity, start, end = _granularity(from_date, to_date, first, last)
	buckets = _buckets(start, end, granularity)
	index = {b: i for i, b in enumerate(buckets)}
	trend = {stage: [0] * len(buckets) for stage in SENT_STAGES}
	for posting_date, stage, count in trend_rows:
		i = index.get(_bucket(posting_date, granularity))
		if i is not None:
			trend[stage][i] += count

	# All Not Submitted ticked: that card (and the stage split) counts every
	# date, without the starting date rule.
	window = not_submitted_window(from_date, to_date, cint(all_not_submitted))
	if window["all"]:
		cards["not_submitted"] = _all_not_submitted(company)
		stages[ss.NOT_SUBMITTED] = cards["not_submitted"]["count"]
	# All Not Submitted ticked: All Submitted also counts every submitted
	# invoice of every date. The other cards' shares use the invoices in scope.
	in_scope = cards["submitted"]["count"]
	if window["all"]:
		every = frappe.get_list(
			"Sales Invoice",
			filters=([["company", "=", company]] if company else []) + [["docstatus", "=", 1]],
			fields=["count(name) as count", "sum(base_grand_total) as amount"],
		)[0]
		cards["submitted"] = {"count": cint(every.count), "amount": flt(every.amount)}
	sent = sum(stages[s] for s in (ss.REPORTED, ss.WAITING, ss.REJECTED, ss.FAILED))
	return {
		"company": company or "",
		"start_date": str(start) if start else "",
		# None for All Companies; else whether the Company sends e-invoices.
		"einvoice_enabled": _einvoice_enabled(company) if company else None,
		"currency": frappe.get_cached_value("Company", company, "default_currency") if company else None,
		"cards": cards,
		"in_scope": in_scope,
		"not_submitted": {
			"from": str(window["from"]) if window["from"] else "",
			"to": str(window["to"]) if window["to"] else "",
			"start_date": str(window["start_date"]) if window["start_date"] else "",
			"all": window["all"],
			"empty": window["empty"],
		},
		"stages": stages,
		"by_type": by_type,
		"attention": attention,
		"sent": sent,
		"reported_rate": flt(stages[ss.REPORTED] * 100.0 / sent, 1) if sent else None,
		"trend": {
			"granularity": granularity,
			"labels": [_bucket_label(b, granularity) for b in buckets],
			"from": [str(b) for b in buckets],
			"series": trend,
		},
		"customers": _attention_customers(filters),
		"reasons": _attention_reasons(filters),
	}


def _attention_customers(filters):
	"""Customers with the most invoices that need attention (rejected, failed,
	queued, or tried and not accepted)."""
	rows = frappe.get_list(
		"Sales Invoice",
		filters=filters + [["docstatus", "=", 1]],
		or_filters=ss.ATTENTION_OR_FILTERS,
		fields=[
			"customer",
			"customer_name",
			"custom_einvoice_status",
			"custom_reporting_status",
			"custom_einvoice_send_attempts",
			"count(name) as count",
		],
		group_by="customer, customer_name, custom_einvoice_status, custom_reporting_status, custom_einvoice_send_attempts",
		limit_page_length=0,
	)
	totals = {}
	for r in rows:
		stage = ss.stage_of(1, r.custom_einvoice_status, r.custom_reporting_status)
		if not ss.needs_attention(stage, r.custom_einvoice_send_attempts):
			continue
		entry = totals.setdefault(r.customer, {"customer": r.customer, "customer_name": r.customer_name, "count": 0})
		entry["count"] += cint(r.count)
	return sorted(totals.values(), key=lambda e: (-e["count"], e["customer"] or ""))[:TOP_CUSTOMERS]


def _attention_reasons(filters):
	"""Most common reasons among the latest invoices needing attention: each
	with a short label, a one-line hint, how many invoices share it, and the
	IDs to fix (customers when the fix is on the customer record, else the
	invoices) for the reason drawer."""
	rows = frappe.get_list(
		"Sales Invoice",
		filters=filters + [["docstatus", "=", 1]],
		or_filters=ss.ATTENTION_OR_FILTERS,
		fields=[
			"name",
			"posting_date",
			"customer",
			"customer_name",
			"custom_einvoice_status",
			"custom_reporting_status",
			"custom_einvoice_send_attempts",
			"custom_submit_response",
			"custom_document_status_response",
		],
		order_by="posting_date desc, name desc",
		limit_page_length=REASON_SAMPLE,
	)
	totals, read = {}, 0
	for r in rows:
		stage = ss.stage_of(1, r.custom_einvoice_status, r.custom_reporting_status)
		if not ss.needs_attention(stage, r.custom_einvoice_send_attempts):
			continue
		read += 1
		reason = ss.attention_reason(
			stage, r.custom_einvoice_status, r.custom_submit_response, r.custom_document_status_response
		)
		info = ss.reason_info(reason)
		entry = totals.setdefault(
			info["label"],
			{
				"reason": info["label"],
				"hint": info["hint"],
				"subject": info["subject"],
				"detail": reason,
				"count": 0,
				"invoices": [],
				"customers": {},
			},
		)
		entry["count"] += 1
		entry["invoices"].append(
			{"id": r.name, "customer": r.customer, "customer_name": r.customer_name, "posting_date": r.posting_date}
		)
		cust = entry["customers"].setdefault(
			r.customer, {"id": r.customer, "name": r.customer_name, "count": 0}
		)
		cust["count"] += 1
	top = sorted(totals.values(), key=lambda e: (-e["count"], e["reason"]))[:TOP_REASONS]
	for entry in top:
		customers = sorted(entry.pop("customers").values(), key=lambda c: (-c["count"], c["name"] or ""))
		invoices = entry.pop("invoices")
		entry["items"] = customers if entry["subject"] == ss.CUSTOMER else invoices
	return {"rows": top, "sampled": len(rows) >= REASON_SAMPLE, "invoices": read}

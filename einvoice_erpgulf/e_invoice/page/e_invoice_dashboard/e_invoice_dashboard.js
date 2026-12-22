// E-Invoice Dashboard (Sales Invoices only): duration filter, status groups,
// reporting chart, and a searchable, filterable, sortable Sales Invoice list.

const EINV_DASH_METHOD = "einvoice_erpgulf.e_invoice.page.e_invoice_dashboard.e_invoice_dashboard";

// Each group: one status and its Sales Invoice count (same filters as before).
// report_status is the matching option of the report's Status filter.
const EINV_DASH_GROUPS = [
	{ title: "Reported", report_status: "reported", note: "Accepted by the FTA", field: "custom_reporting_status", value: "reported", color: "--green-600" },
	{ title: "Success From ASP", report_status: "Success", note: "Accepted by the provider", field: "custom_einvoice_status", value: "Success", color: "--blue-600" },
	{ title: "Failed", report_status: "failed", note: "Failed on the network", field: "custom_reporting_status", value: "failed", color: "--red-600" },
	{ title: "Not Submitted", report_status: "Not Submitted", note: "No e-invoice yet", field: "custom_einvoice_status", value: "Not Submitted", color: "--orange-600" },
	{ title: "Cancelled", report_status: "Cancelled", note: "Cancelled documents", field: "docstatus", value: 2, color: "--gray-600" },
];

const EINV_DASH_REPORT = "E-Invoice Sales Status Report";

const EINV_EINVOICE_PILL = { Success: "green", Rejected: "red", "Not Submitted": "orange", Queued: "purple" };
const EINV_REPORTING_PILL = { reported: ["green", "Reported"], pending: ["yellow", "Waiting for FTA"], rejected: ["red", "Rejected"], failed: ["red", "Failed"] };

// Duration presets. Each returns [from, to] as system dates; "all" has no dates.
const EINV_DASH_DURATIONS = [
	["all", "All Time"],
	["today", "Today"],
	["yesterday", "Yesterday"],
	["this_week", "This Week"],
	["last_7", "Last 7 Days"],
	["this_month", "This Month"],
	["last_month", "Last Month"],
	["last_30", "Last 30 Days"],
	["this_quarter", "This Quarter"],
	["this_year", "This Year"],
	["custom", "Custom Range"],
];

function einv_dash_duration_range(key) {
	const dt = frappe.datetime;
	const today = dt.get_today();
	switch (key) {
		case "today": return [today, today];
		case "yesterday": { const d = dt.add_days(today, -1); return [d, d]; }
		case "this_week": return [dt.week_start(), dt.week_end()];
		case "last_7": return [dt.add_days(today, -6), today];
		case "this_month": return [dt.month_start(), dt.month_end()];
		case "last_month": {
			const start = dt.add_months(dt.month_start(), -1);
			return [start, dt.add_days(dt.month_start(), -1)];
		}
		case "last_30": return [dt.add_days(today, -29), today];
		case "this_quarter": return [dt.quarter_start(), dt.quarter_end()];
		case "this_year": return [dt.year_start(), dt.year_end()];
		default: return ["", ""];
	}
}

frappe.pages["e-invoice-dashboard"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("E-Invoice Dashboard"),
		single_column: true,
	});
	einv_dash_add_styles();

	const $body = $(`
		<div class="einv-dash">
			<section class="einv-dash__groups" aria-label="${__("E-invoice status counts")}"></section>
			<section class="einv-panel einv-dash__chart-panel">
				<div class="einv-panel__head">
					<div>
						<div class="einv-panel__title">${__("Reporting Status")}</div>
						<div class="einv-panel__sub einv-dash__period"></div>
					</div>
				</div>
				<div class="einv-dash__chart"></div>
			</section>
			<section class="einv-panel einv-dash__list"></section>
		</div>`).appendTo(page.body);

	const dash = { range: { from: "", to: "" } };
	const refresh = () => {
		$body.find(".einv-dash__period").text(einv_dash_period_label(dash.range));
		einv_dash_render_groups($body, dash.range);
		einv_dash_render_chart($body, dash.range);
		if (dash.list) {
			dash.list.state.page = 1;
			dash.list.load();
		}
	};

	// Duration filter in the page's filter bar: drives the cards, chart and list,
	// and is passed on to the status reports opened from the cards.
	const fields = {};
	// From / To Date are hidden for "All Time"; any other choice shows the dates in use.
	const toggle_dates = (key) => {
		fields.from_date.$wrapper.toggle(key !== "all");
		fields.to_date.$wrapper.toggle(key !== "all");
	};
	const apply_preset = (key) => {
		toggle_dates(key);
		if (key === "custom") return;
		const [from, to] = einv_dash_duration_range(key);
		// Set the range first: the date fields' own change events then match it and are ignored.
		dash.range = { from, to };
		fields.from_date.set_value(from);
		fields.to_date.set_value(to);
		refresh();
	};
	const on_date_change = () => {
		const range = { from: fields.from_date.get_value() || "", to: fields.to_date.get_value() || "" };
		if (range.from === dash.range.from && range.to === dash.range.to) return;
		dash.range = range;
		if (fields.duration.get_value() !== "custom") fields.duration.set_value("custom");
		refresh();
	};
	fields.duration = page.add_field({
		fieldtype: "Select",
		fieldname: "einv_duration",
		label: __("Duration"),
		options: EINV_DASH_DURATIONS.map(([value, label]) => ({ value, label: __(label) })),
		default: "all",
		change: () => apply_preset(fields.duration.get_value()),
	});
	fields.from_date = page.add_field({ fieldtype: "Date", fieldname: "einv_from_date", label: __("From Date"), change: on_date_change });
	fields.to_date = page.add_field({ fieldtype: "Date", fieldname: "einv_to_date", label: __("To Date"), change: on_date_change });

	toggle_dates("all");
	page.set_secondary_action(__("Refresh"), refresh, "refresh");

	dash.list = new EInvoiceSalesList($body.find(".einv-dash__list"), () => dash.range);
	$body.find(".einv-dash__period").text(einv_dash_period_label(dash.range));
	einv_dash_render_groups($body, dash.range);
	einv_dash_render_chart($body, dash.range);
};

function einv_dash_period_label(range) {
	const fmt = (d) => frappe.datetime.str_to_user(d);
	if (range.from && range.to) return __("Reported and failed Sales Invoices, {0} to {1}", [fmt(range.from), fmt(range.to)]);
	if (range.from) return __("Reported and failed Sales Invoices, from {0}", [fmt(range.from)]);
	if (range.to) return __("Reported and failed Sales Invoices, up to {0}", [fmt(range.to)]);
	return __("Reported and failed Sales Invoices, all time");
}

function einv_dash_date_filters(range) {
	if (range.from && range.to) return [["posting_date", "between", [range.from, range.to]]];
	if (range.from) return [["posting_date", ">=", range.from]];
	if (range.to) return [["posting_date", "<=", range.to]];
	return [];
}

function einv_dash_count(doctype, filters) {
	return frappe.xcall("frappe.client.get_count", { doctype, filters }).then((count) => count || 0);
}

// ---------------------------------------------------------------- status groups
function einv_dash_render_groups($body, range) {
	const $groups = $body.find(".einv-dash__groups").empty();
	const dates = einv_dash_date_filters(range);
	EINV_DASH_GROUPS.forEach((group) => {
		const params = new URLSearchParams({ status: group.report_status, dt_from: range.from || "", dt_to: range.to || "" });
		const url = `/app/query-report/${encodeURIComponent(EINV_DASH_REPORT)}?${params.toString()}`;
		const $group = $(`
			<a class="einv-group" href="${url}" style="--einv-accent: var(${group.color});"
				title="${__("Open {0}", [__(EINV_DASH_REPORT)])}">
				<div class="einv-group__head">
					<span class="einv-group__dot"></span>
					<span class="einv-group__title">${__(group.title)}</span>
				</div>
				<div class="einv-group__value is-loading">&nbsp;</div>
				<div class="einv-group__foot">
					<span class="einv-group__note">${__(group.note)}</span>
					<span class="einv-group__link">${__("View")} &rarr;</span>
				</div>
			</a>`).appendTo($groups);
		einv_dash_count("Sales Invoice", [[group.field, "=", group.value], ...dates]).then((count) => {
			$group.find(".einv-group__value")
				.removeClass("is-loading")
				.toggleClass("is-zero", !count)
				.text(format_number(count, null, 0));
		});
	});
}

// ---------------------------------------------------------------- chart
function einv_dash_render_chart($body, range) {
	const $chart = $body.find(".einv-dash__chart");
	const dates = einv_dash_date_filters(range);
	const count = (status) => einv_dash_count("Sales Invoice", [["custom_reporting_status", "=", status], ...dates]);
	Promise.all([count("reported"), count("failed")]).then(([reported, failed]) => {
		$chart.empty();
		new frappe.Chart($chart[0], {
			data: {
				labels: [__("Reported"), __("Failed")],
				datasets: [{ name: __("Sales Invoice"), values: [reported, failed] }],
			},
			type: "bar",
			height: 240,
			colors: ["#2490EF"],
			barOptions: { spaceRatio: 0.6 },
			axisOptions: { xAxisMode: "tick", yAxisMode: "span" },
		});
	});
}

// ---------------------------------------------------------------- sales invoice list
class EInvoiceSalesList {
	constructor($panel, get_range) {
		this.$panel = $panel;
		this.get_range = get_range;
		this.state = { sort_by: "posting_date", sort_order: "desc", page: 1, page_size: 20 };
		this.request_no = 0;
		this.silent = false;
		this.make();
		this.load();
	}

	make() {
		this.$panel.html(`
			<div class="einv-panel__head">
				<div>
					<div class="einv-panel__title">${__("Sales Invoices")}
						<span class="einv-count-badge"></span>
					</div>
					<div class="einv-panel__sub">${__("Search by invoice, customer or e-invoice document ID. Dates follow the Duration filter above.")}</div>
				</div>
			</div>
			<div class="einv-filters"></div>
			<div class="einv-table-wrap">
				<table class="einv-table">
					<thead><tr>
						${this.th("name", __("Invoice"))}
						${this.th("customer", __("Customer"))}
						${this.th("posting_date", __("Date"))}
						${this.th("einvoice", __("E-Invoice Status"))}
						${this.th("reporting", __("Reporting"))}
						${this.th("grand_total", __("Total"), "is-num")}
					</tr></thead>
					<tbody></tbody>
				</table>
			</div>
			<div class="einv-pager">
				<span class="einv-pager__info"></span>
				<div class="einv-pager__controls">
					<select class="form-control input-xs einv-pager__size" aria-label="${__("Rows per page")}">
						<option value="20">20 ${__("rows")}</option>
						<option value="50">50 ${__("rows")}</option>
						<option value="100">100 ${__("rows")}</option>
					</select>
					<button class="btn btn-default btn-xs einv-pager__prev">${__("Previous")}</button>
					<button class="btn btn-default btn-xs einv-pager__next">${__("Next")}</button>
				</div>
			</div>`);
		this.make_filters();
		this.bind();
	}

	th(key, label, cls = "") {
		return `<th class="${cls}"><button class="einv-sort" data-sort="${key}">${label}<span class="einv-sort__icon"></span></button></th>`;
	}

	make_filters() {
		const $filters = this.$panel.find(".einv-filters");
		const reload = () => {
			if (this.silent) return;
			this.state.page = 1;
			this.load();
		};
		const add = (df, cls = "") => {
			const $wrap = $(`<div class="einv-filter ${cls}"></div>`).appendTo($filters);
			return frappe.ui.form.make_control({
				parent: $wrap,
				df: Object.assign({ change: reload }, df),
				render_input: true,
				only_input: true,
			});
		};
		this.controls = {
			search: add({ fieldtype: "Data", fieldname: "search", placeholder: __("Search invoice, customer, document ID"), change: null }, "einv-filter--search"),
			company: add({ fieldtype: "Link", fieldname: "company", options: "Company", placeholder: __("Company") }),
			document_type: add({ fieldtype: "Select", fieldname: "document_type", options: [
				{ value: "", label: __("All Document Types") },
				{ value: "invoice", label: __("Invoice") },
				{ value: "credit_note", label: __("Credit Note") },
			] }),
			einvoice_status: add({ fieldtype: "Select", fieldname: "einvoice_status", options: [
				{ value: "", label: __("All E-Invoice Statuses") },
				{ value: "Success", label: __("Success") },
				{ value: "Rejected", label: __("Rejected") },
				{ value: "Not Submitted", label: __("Not Submitted") },
				{ value: "Queued", label: __("Queued") },
			] }),
			reporting_status: add({ fieldtype: "Select", fieldname: "reporting_status", options: [
				{ value: "", label: __("All Reporting Statuses") },
				{ value: "reported", label: __("Reported") },
				{ value: "pending", label: __("Waiting for FTA") },
				{ value: "rejected", label: __("Rejected") },
				{ value: "failed", label: __("Failed") },
				{ value: "none", label: __("Not Reported") },
			] }),
			docstatus: add({ fieldtype: "Select", fieldname: "docstatus", default: "submitted", options: [
				{ value: "submitted", label: __("Submitted") },
				{ value: "draft", label: __("Draft") },
				{ value: "cancelled", label: __("Cancelled") },
				{ value: "all", label: __("All Document Statuses") },
			] }),
		};
		this.controls.docstatus.set_value("submitted");
		$(`<div class="einv-filter einv-filter--actions">
			<button class="btn btn-default btn-sm einv-reset">${__("Clear Filters")}</button>
		</div>`).appendTo($filters);
		this.controls.search.$input.attr("type", "search").on(
			"input",
			frappe.utils.debounce(() => reload(), 350)
		);
	}

	bind() {
		this.$panel.on("click", ".einv-sort", (e) => {
			const key = $(e.currentTarget).data("sort");
			if (this.state.sort_by === key) {
				this.state.sort_order = this.state.sort_order === "asc" ? "desc" : "asc";
			} else {
				this.state.sort_by = key;
				this.state.sort_order = key === "posting_date" || key === "grand_total" ? "desc" : "asc";
			}
			this.state.page = 1;
			this.load();
		});
		this.$panel.on("click", ".einv-pager__prev", () => {
			if (this.state.page > 1) {
				this.state.page -= 1;
				this.load();
			}
		});
		this.$panel.on("click", ".einv-pager__next", () => {
			this.state.page += 1;
			this.load();
		});
		this.$panel.on("change", ".einv-pager__size", (e) => {
			this.state.page_size = cint(e.target.value);
			this.state.page = 1;
			this.load();
		});
		this.$panel.on("click", ".einv-reset", () => this.clear_filters());
		this.$panel.on("click", "tbody tr[data-name]", (e) => {
			if ($(e.target).closest("a").length) return;
			frappe.set_route("Form", "Sales Invoice", $(e.currentTarget).attr("data-name"));
		});
	}

	async clear_filters() {
		this.silent = true;
		for (const [key, control] of Object.entries(this.controls)) {
			await control.set_value(key === "docstatus" ? "submitted" : "");
		}
		this.silent = false;
		this.state.page = 1;
		this.load();
	}

	args() {
		const values = {};
		Object.entries(this.controls).forEach(([key, control]) => {
			values[key] = key === "search" ? control.$input.val() : control.get_value();
		});
		const range = this.get_range();
		return Object.assign(values, this.state, { from_date: range.from, to_date: range.to });
	}

	load() {
		const request_no = ++this.request_no;
		this.$panel.addClass("is-loading");
		if (!this.$panel.find("tbody tr").length) {
			this.$panel.find("tbody").html(`<tr class="einv-state"><td colspan="6">${__("Loading invoices...")}</td></tr>`);
		}
		frappe
			.xcall(`${EINV_DASH_METHOD}.get_sales_invoices`, this.args())
			.then((message) => {
				if (request_no !== this.request_no) return; // an older request finished late
				this.render(message || { rows: [], total: 0, page: 1, page_size: this.state.page_size });
			})
			.catch(() => {
				if (request_no !== this.request_no) return;
				this.$panel.find("tbody").html(
					`<tr class="einv-state"><td colspan="6">${__("Could not load the invoices. Refresh the page and try again.")}</td></tr>`
				);
			})
			.finally(() => {
				if (request_no === this.request_no) this.$panel.removeClass("is-loading");
			});
	}

	render(data) {
		const { rows, total, page, page_size } = data;
		this.state.page = page;
		this.$panel.find(".einv-count-badge").text(format_number(total, null, 0));

		this.$panel.find(".einv-sort").each((_, el) => {
			const active = $(el).data("sort") === this.state.sort_by;
			$(el).toggleClass("is-active", active);
			$(el).closest("th").attr("aria-sort", active ? (this.state.sort_order === "asc" ? "ascending" : "descending") : "none");
			$(el).find(".einv-sort__icon").text(active ? (this.state.sort_order === "asc" ? "↑" : "↓") : "");
		});

		const $tbody = this.$panel.find("tbody");
		if (!rows.length) {
			$tbody.html(`<tr class="einv-state"><td colspan="6">${__("No Sales Invoices match these filters.")}</td></tr>`);
		} else {
			$tbody.html(rows.map((row) => this.row_html(row)).join(""));
		}

		const first = total ? (page - 1) * page_size + 1 : 0;
		const last = Math.min(page * page_size, total);
		this.$panel.find(".einv-pager__info").text(
			__("Showing {0} to {1} of {2}", [format_number(first, null, 0), format_number(last, null, 0), format_number(total, null, 0)])
		);
		this.$panel.find(".einv-pager__prev").prop("disabled", page <= 1);
		this.$panel.find(".einv-pager__next").prop("disabled", last >= total);
		this.$panel.find(".einv-pager__size").val(String(page_size));
	}

	row_html(row) {
		const esc = frappe.utils.escape_html;
		const href = `/app/sales-invoice/${encodeURIComponent(row.name)}`;
		const doc_pill = row.is_return
			? `<span class="einv-tag">${__("Credit Note")}</span>`
			: "";
		const state_pill =
			row.docstatus === 2
				? `<span class="einv-tag einv-tag--muted">${__("Cancelled")}</span>`
				: row.docstatus === 0
				? `<span class="einv-tag einv-tag--muted">${__("Draft")}</span>`
				: "";
		const einvoice = row.custom_einvoice_status
			? `<span class="indicator-pill ${EINV_EINVOICE_PILL[row.custom_einvoice_status] || "gray"}">${esc(__(row.custom_einvoice_status))}</span>`
			: `<span class="text-muted">-</span>`;
		const rep = EINV_REPORTING_PILL[row.custom_reporting_status];
		const reporting = rep
			? `<span class="indicator-pill ${rep[0]}">${__(rep[1])}</span>`
			: `<span class="text-muted">${__("Not reported")}</span>`;
		return `
			<tr data-name="${esc(row.name)}">
				<td><a class="einv-inv" href="${href}">${esc(row.name)}</a>${doc_pill}${state_pill}</td>
				<td><div class="einv-cust">${esc(row.customer_name || row.customer)}</div>
					<div class="einv-cust__code">${esc(row.customer)}</div></td>
				<td class="einv-nowrap">${frappe.datetime.str_to_user(row.posting_date)}</td>
				<td>${einvoice}</td>
				<td>${reporting}</td>
				<td class="is-num einv-nowrap">${format_currency(row.grand_total, row.currency)}</td>
			</tr>`;
	}
}

// ---------------------------------------------------------------- styles
function einv_dash_add_styles() {
	if (document.getElementById("einv-dash-styles")) return;
	$(`<style id="einv-dash-styles">
		.einv-dash { display: grid; grid-template-columns: minmax(0, 1fr); gap: 20px; padding-block: 4px 40px; }
		.einv-dash > * { min-width: 0; }
		.einv-panel, .einv-group {
			background: var(--card-bg, #fff); border: 1px solid var(--border-color);
			border-radius: 12px; box-shadow: 0 1px 2px rgba(17, 24, 39, 0.04);
		}

		/* status groups */
		.einv-dash__groups { display: grid; gap: 12px; grid-template-columns: repeat(5, minmax(0, 1fr)); }
		.einv-group {
			min-width: 0; padding: 14px 16px; display: flex; flex-direction: column; gap: 6px;
			border-top: 3px solid var(--einv-accent); color: inherit; text-decoration: none;
			transition: border-color .15s, box-shadow .15s;
		}
		.einv-group:hover, .einv-group:focus-visible {
			text-decoration: none; color: inherit; border-color: var(--einv-accent);
			box-shadow: 0 4px 14px rgba(17, 24, 39, 0.08);
		}
		.einv-group__head { display: flex; gap: 8px; align-items: center; min-width: 0; }
		.einv-group__dot { width: 8px; height: 8px; border-radius: 50%; flex: none; background: var(--einv-accent); }
		.einv-group__title { font-weight: 600; color: var(--heading-color, var(--text-color)); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
		.einv-group__value {
			font-size: 28px; font-weight: 700; line-height: 1.15; color: var(--einv-accent);
			font-variant-numeric: tabular-nums; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
		}
		.einv-group__value.is-zero { color: var(--text-light, var(--text-muted)); }
		.einv-group__value.is-loading { width: 64px; height: 32px; border-radius: 6px; background: var(--subtle-fg, #f3f3f3); }
		.einv-group__foot { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; min-width: 0; }
		.einv-group__note { font-size: var(--text-xs); color: var(--text-muted); min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
		.einv-group__link { flex: none; font-size: var(--text-xs); font-weight: 600; color: var(--text-muted); }
		.einv-group:hover .einv-group__link, .einv-group:focus-visible .einv-group__link { color: var(--einv-accent); }

		/* panels */
		.einv-panel { padding: 16px 18px; }
		.einv-panel__head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; margin-bottom: 12px; }
		.einv-panel__title { font-size: var(--text-lg); font-weight: 600; color: var(--heading-color, var(--text-color)); display: flex; align-items: center; gap: 8px; }
		.einv-panel__sub { font-size: var(--text-sm); color: var(--text-muted); margin-top: 2px; }
		.einv-count-badge {
			font-size: var(--text-xs); font-weight: 600; padding: 2px 8px; border-radius: 999px;
			background: var(--subtle-fg, #f3f3f3); color: var(--text-muted); font-variant-numeric: tabular-nums;
		}
		.einv-count-badge:empty { display: none; }

		/* filters */
		.einv-filters { display: grid; gap: 8px; grid-template-columns: repeat(4, minmax(0, 1fr)); margin-bottom: 14px; }
		.einv-filter--search { grid-column: span 2; }
		.einv-filter--actions { display: flex; justify-content: flex-end; align-items: center; }
		.einv-filter .frappe-control, .einv-filter .form-group { margin-bottom: 0; }
		.einv-filter--search input { padding-left: 30px; background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='14' height='14' fill='none' stroke='%238D99A6' stroke-width='2' viewBox='0 0 24 24'%3E%3Ccircle cx='11' cy='11' r='7'/%3E%3Cpath d='m20 20-3.5-3.5'/%3E%3C/svg%3E"); background-repeat: no-repeat; background-position: 10px center; }

		/* table */
		.einv-table-wrap { overflow-x: auto; border: 1px solid var(--border-color); border-radius: 10px; }
		.einv-dash__list.is-loading .einv-table { opacity: .55; transition: opacity .15s; }
		.einv-table { width: 100%; border-collapse: collapse; font-size: var(--text-md); }
		.einv-table th {
			position: sticky; top: 0; z-index: 1; background: var(--subtle-accent, #f8f8f8);
			border-bottom: 1px solid var(--border-color); padding: 0; text-align: left; white-space: nowrap;
		}
		.einv-sort {
			all: unset; box-sizing: border-box; width: 100%; cursor: pointer; padding: 9px 12px;
			font-size: var(--text-sm); font-weight: 600; color: var(--text-muted); display: inline-flex; gap: 6px; align-items: center;
		}
		.einv-sort:hover, .einv-sort.is-active { color: var(--text-color); }
		.einv-sort:focus-visible { outline: 2px solid var(--primary, #2490EF); outline-offset: -2px; }
		.einv-sort__icon { font-size: 11px; color: var(--primary, #2490EF); }
		th.is-num .einv-sort { justify-content: flex-end; }
		.einv-table td { padding: 9px 12px; border-bottom: 1px solid var(--border-color); vertical-align: middle; }
		.einv-table tbody tr:last-child td { border-bottom: 0; }
		.einv-table tbody tr[data-name] { cursor: pointer; }
		.einv-table tbody tr[data-name]:hover td { background: var(--subtle-fg, #f7f7f7); }
		.einv-table .is-num { text-align: right; font-variant-numeric: tabular-nums; }
		.einv-nowrap { white-space: nowrap; }
		.einv-inv { font-weight: 600; color: var(--text-color); }
		.einv-cust { max-width: 320px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
		.einv-cust__code { font-size: var(--text-xs); color: var(--text-muted); }
		.einv-tag {
			margin-left: 6px; font-size: 11px; padding: 1px 6px; border-radius: 4px; white-space: nowrap;
			background: var(--bg-blue, #eef6ff); color: var(--text-on-blue, #1b6cc1);
		}
		.einv-tag--muted { background: var(--subtle-fg, #f3f3f3); color: var(--text-muted); }
		.einv-state td { text-align: center; color: var(--text-muted); padding: 32px 12px; cursor: default; }

		/* pager */
		.einv-pager { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin-top: 12px; }
		.einv-pager__info { font-size: var(--text-sm); color: var(--text-muted); font-variant-numeric: tabular-nums; }
		.einv-pager__controls { display: flex; gap: 6px; align-items: center; }
		.einv-pager__size { width: auto; height: 26px; padding-block: 0; }

		@media (max-width: 1199px) {
			.einv-dash__groups { grid-template-columns: repeat(3, minmax(0, 1fr)); }
			.einv-filter--actions { justify-content: flex-start; }
		}
		@media (max-width: 991px) {
			.einv-filters { grid-template-columns: repeat(2, minmax(0, 1fr)); }
		}
		@media (max-width: 767px) {
			.einv-dash__groups { grid-template-columns: repeat(2, minmax(0, 1fr)); }
		}
		@media (max-width: 480px) {
			.einv-dash__groups, .einv-filters { grid-template-columns: 1fr; }
			.einv-filter--search { grid-column: auto; }
		}
		@media (prefers-reduced-motion: reduce) {
			.einv-group, .einv-dash__list.is-loading .einv-table { transition: none; }
		}
	</style>`).appendTo(document.head);
}

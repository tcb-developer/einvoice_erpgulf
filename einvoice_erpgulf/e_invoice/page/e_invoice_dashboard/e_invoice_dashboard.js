// E-Invoice Dashboard (Sales Invoices only): Company and duration filters, status
// cards that open the E-Invoice Sales Register, charts, and a searchable,
// filterable, sortable Sales Invoice list.

const EINV_DASH_METHOD = "einvoice_erpgulf.e_invoice.page.e_invoice_dashboard.e_invoice_dashboard";
const EINV_DASH_REPORT = "E-Invoice Sales Register";

// Card key (a status group of core/sales_status.py, also the report's Status
// filter value), title, note and accent colour. Counts come from the server.
const EINV_DASH_GROUPS = [
	{ key: "submitted", section: "pipeline", title: "All Submitted", note: "Submitted Sales Invoices", color: "#5B6B7F" },
	{ key: "success", section: "pipeline", title: "Success From ASP", note: "Accepted by the provider", color: "#2F7BEA" },
	{ key: "reported", section: "pipeline", title: "Reported", note: "Accepted by the FTA", color: "#30A66D" },
	{ key: "waiting", section: "pipeline", title: "Waiting for FTA", note: "Accepted, FTA not reported yet", color: "#D6A21E" },
	{ key: "rejected", section: "exceptions", title: "Rejected", note: "Rejected by the provider or FTA", color: "#E24C4C" },
	{ key: "failed", section: "exceptions", title: "Failed", note: "Failed on the network", color: "#E35F99" },
	{ key: "not_submitted", section: "exceptions", title: "Not Submitted", note: "No e-invoice yet", color: "#F0883E" },
	{ key: "cancelled", section: "exceptions", title: "Cancelled", note: "Cancelled documents", color: "#8D99A6" },
];
const EINV_DASH_SECTIONS = [
	["pipeline", "E-invoice pipeline"],
	["exceptions", "Exceptions and other documents"],
];

// Stage colours shared by every chart (hex, as the chart library needs).
const EINV_STAGE_COLORS = {
	Reported: "#30A66D",
	"Waiting for FTA": "#E2B93B",
	Rejected: "#E24C4C",
	Failed: "#E35F99",
	Queued: "#7C6FE0",
	"Not Submitted": "#F0883E",
	Cancelled: "#8D99A6",
	Draft: "#C0C6CC",
};
const EINV_SENT_STAGES = ["Reported", "Waiting for FTA", "Rejected", "Failed", "Queued"];
const EINV_SUBMITTED_STAGES = [...EINV_SENT_STAGES, "Not Submitted"];
const EINV_STAGE_GROUP = {
	Reported: "reported", "Waiting for FTA": "waiting", Rejected: "rejected", Failed: "failed",
	Queued: "queued", "Not Submitted": "not_submitted", Cancelled: "cancelled", Draft: "draft",
};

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

// Saved filters: kept per user in this browser, so a page refresh opens the
// dashboard with the same Company, Duration, dates, tick box and list filters.
function einv_dash_store_key() {
	return `einv-dash-filters:${frappe.session.user}`;
}

function einv_dash_store_read() {
	try {
		return JSON.parse(localStorage.getItem(einv_dash_store_key()) || "{}") || {};
	} catch (e) {
		return {};
	}
}

function einv_dash_store_write(patch) {
	try {
		localStorage.setItem(einv_dash_store_key(), JSON.stringify(Object.assign(einv_dash_store_read(), patch)));
	} catch (e) {
		// Storage blocked or full: the filters simply are not remembered.
	}
}

// Link to the E-Invoice Sales Register with the dashboard's filters; blank
// values are passed on purpose so the report does not fall back to its defaults.
function einv_dash_report_url(dash, extra = {}) {
	const params = new URLSearchParams(Object.assign({
		company: dash.company || "",
		from_date: dash.range.from || "",
		to_date: dash.range.to || "",
		status: "submitted",
		// Same E-Invoice Starting Date rule as the dashboard.
		from_start_date: 1,
	}, extra));
	return `/app/query-report/${encodeURIComponent(EINV_DASH_REPORT)}?${params.toString()}`;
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
			<div class="einv-dash__top">
				<div class="einv-dash__scope"></div>
				<a class="einv-alert" hidden></a>
			</div>
			<section class="einv-dash__groups" aria-label="${__("E-invoice status counts")}"></section>
			<div class="einv-dash__charts">
				<section class="einv-panel einv-chart einv-chart--trend" data-chart="trend">
					<div class="einv-panel__head">
						<div>
							<div class="einv-panel__title">${__("E-Invoices Sent Over Time")}</div>
							<div class="einv-panel__sub einv-chart__sub"></div>
						</div>
					</div>
					<div class="einv-chart__body"></div>
				</section>
				<section class="einv-panel einv-chart" data-chart="reporting">
					<div class="einv-panel__head">
						<div>
							<div class="einv-panel__title">${__("Reporting Status")}</div>
							<div class="einv-panel__sub">${__("E-invoices sent to the provider, by FTA result")}</div>
						</div>
					</div>
					<div class="einv-rate"></div>
					<div class="einv-chart__body"></div>
				</section>
				<section class="einv-panel einv-chart einv-chart--half" data-chart="stages">
					<div class="einv-panel__head">
						<div>
							<div class="einv-panel__title">${__("Submitted Invoices by Stage")}</div>
							<div class="einv-panel__sub">${__("Every submitted Sales Invoice in the period")}</div>
						</div>
					</div>
					<div class="einv-chart__body"></div>
				</section>
				<section class="einv-panel einv-chart einv-chart--half" data-chart="by_type">
					<div class="einv-panel__head">
						<div>
							<div class="einv-panel__title">${__("Invoices and Credit Notes Sent")}</div>
							<div class="einv-panel__sub">${__("Sent e-invoices split by document type")}</div>
						</div>
					</div>
					<div class="einv-chart__body"></div>
				</section>
				<section class="einv-panel einv-chart einv-chart--half" data-chart="customers">
					<div class="einv-panel__head">
						<div>
							<div class="einv-panel__title">${__("Top Failing Customers")}</div>
							<div class="einv-panel__sub">${__("Most invoices rejected, failed or not accepted")}</div>
						</div>
					</div>
					<div class="einv-chart__body"></div>
				</section>
				<section class="einv-panel einv-chart einv-chart--half" data-chart="reasons">
					<div class="einv-panel__head">
						<div>
							<div class="einv-panel__title">${__("Top Failure Reasons")}</div>
							<div class="einv-panel__sub einv-reasons__sub">${__("Why invoices were rejected, failed or not accepted")}</div>
						</div>
					</div>
					<div class="einv-chart__body"></div>
				</section>
			</div>
			<section class="einv-panel einv-dash__list"></section>
		</div>`).appendTo(page.body);

	const dash = { page, company: "", range: { from: "", to: "" }, all_not_submitted: 0, request_no: 0, charts: {} };
	const refresh = () => {
		einv_dash_render_scope($body, dash);
		einv_dash_load($body, dash);
		if (dash.list) {
			dash.list.state.page = 1;
			dash.list.load();
		}
	};

	// Filter bar: Company and Duration drive the cards, charts and list, and are
	// passed on to the report opened from a card.
	const fields = {};
	// From / To Date are hidden for "All Time"; any other choice shows the dates in use.
	const toggle_dates = (key) => {
		fields.from_date.$wrapper.toggle(key !== "all");
		fields.to_date.$wrapper.toggle(key !== "all");
	};
	const apply_preset = (key) => {
		if (dash.restoring) return;
		toggle_dates(key);
		einv_dash_store_write({ duration: key, range: key === "custom" ? dash.range : null });
		if (key === "custom") return;
		const [from, to] = einv_dash_duration_range(key);
		// Set the range first: the date fields' own change events then match it and are ignored.
		dash.range = { from, to };
		fields.from_date.set_value(from);
		fields.to_date.set_value(to);
		refresh();
	};
	const on_date_change = () => {
		if (dash.restoring) return;
		const range = { from: fields.from_date.get_value() || "", to: fields.to_date.get_value() || "" };
		if (range.from === dash.range.from && range.to === dash.range.to) return;
		dash.range = range;
		einv_dash_store_write({ duration: "custom", range });
		if (fields.duration.get_value() !== "custom") fields.duration.set_value("custom");
		refresh();
	};
	fields.company = page.add_field({
		fieldtype: "Link",
		fieldname: "einv_company",
		label: __("Company"),
		options: "Company",
		placeholder: __("All Companies"),
		change: () => {
			if (dash.restoring) return;
			const company = fields.company.get_value() || "";
			if (company === dash.company) return;
			dash.company = company;
			einv_dash_store_write({ company });
			refresh();
		},
	});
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
	// Not Submitted counts from the E-Invoice Starting Date (E-Invoice Settings);
	// ticked, it counts every date, whatever the Duration.
	fields.all_not_submitted = page.add_field({
		fieldtype: "Check",
		fieldname: "einv_all_not_submitted",
		label: __("All Not Submitted"),
		description: __("Show Not Submitted invoices of every date"),
		change: () => {
			if (dash.restoring) return;
			const value = cint(fields.all_not_submitted.get_value());
			if (value === dash.all_not_submitted) return;
			dash.all_not_submitted = value;
			einv_dash_store_write({ all_not_submitted: value });
			einv_dash_load($body, dash);
			// The Sales Invoices list follows the All Submitted card.
			if (dash.list) {
				dash.list.state.page = 1;
				dash.list.load();
			}
		},
	});
	fields.all_not_submitted.$wrapper.attr("title", __("Ticked: the Not Submitted and All Submitted cards and the Sales Invoices list show invoices of every date. Not ticked: they start from the E-Invoice Starting Date in E-Invoice Settings."));

	toggle_dates("all");
	page.set_secondary_action(__("Refresh"), refresh, "refresh");
	page.add_action_icon("solid-info", () => einv_dash_show_help(), "einv-dash__help", __("What this dashboard shows"));

	// The attention button lists its invoices in a popup. Ctrl or Cmd click
	// still opens the report in a new tab.
	$body.on("click", ".einv-alert", (e) => {
		if (e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
		e.preventDefault();
		e.stopPropagation();
		einv_dash_show_attention(dash);
	});

	// Customer rows open the report for that customer's invoices needing attention.
	$body.on("click", ".einv-cust-bar", (e) => {
		const customer = $(e.currentTarget).attr("data-customer");
		window.location.href = einv_dash_report_url(dash, { status: "needs_attention", customer });
	});

	// Company: from the route (?company=...), else the saved choice (empty means
	// All Companies), else the server's default. Duration, dates, tick box and
	// list filters come back from the saved choice too; a preset such as This
	// Month is worked out again for today.
	const route_company = frappe.route_options && frappe.route_options.company;
	if (frappe.route_options) frappe.route_options = null;
	const saved = einv_dash_store_read();
	const start = async (company) => {
		dash.restoring = true;
		dash.company = company || "";
		const duration = EINV_DASH_DURATIONS.some(([key]) => key === saved.duration) ? saved.duration : "all";
		if (duration === "custom") {
			dash.range = { from: (saved.range || {}).from || "", to: (saved.range || {}).to || "" };
		} else {
			const [from, to] = einv_dash_duration_range(duration);
			dash.range = { from, to };
		}
		dash.all_not_submitted = cint(saved.all_not_submitted) ? 1 : 0;
		try {
			await fields.company.set_value(dash.company);
			await fields.duration.set_value(duration);
			await fields.from_date.set_value(dash.range.from);
			await fields.to_date.set_value(dash.range.to);
			await fields.all_not_submitted.set_value(dash.all_not_submitted);
		} finally {
			dash.restoring = false;
		}
		toggle_dates(duration);
		dash.list = new EInvoiceSalesList(
			$body.find(".einv-dash__list"),
			() => ({ company: dash.company, ...dash.range, all: dash.all_not_submitted }),
			saved.list || {},
			(list) => einv_dash_store_write({ list })
		);
		einv_dash_render_scope($body, dash);
		einv_dash_load($body, dash);
	};
	if (route_company !== undefined && route_company !== null) {
		start(route_company);
	} else if (Object.prototype.hasOwnProperty.call(saved, "company")) {
		start(saved.company);
	} else {
		frappe.xcall(`${EINV_DASH_METHOD}.get_filter_defaults`)
			.then((defaults) => start((defaults || {}).company))
			.catch(() => start(""));
	}
};

function einv_dash_period_text(range) {
	const fmt = (d) => frappe.datetime.str_to_user(d);
	if (range.from && range.to) return __("{0} to {1}", [fmt(range.from), fmt(range.to)]);
	if (range.from) return __("from {0}", [fmt(range.from)]);
	if (range.to) return __("up to {0}", [fmt(range.to)]);
	return __("all time");
}

function einv_dash_render_scope($body, dash) {
	// The E-Invoice Starting Date is the earliest date shown; older invoices
	// count only when they were sent for e-invoicing.
	const start = dash.start_date;
	const floored = start && (!dash.range.from || start > dash.range.from);
	const range = floored ? { from: start, to: dash.range.to } : dash.range;
	const title = floored ? __("From the E-Invoice Starting Date. Older invoices sent for e-invoicing are included.") : "";
	$body.find(".einv-dash__scope").html(
		`<span class="einv-scope__period" title="${frappe.utils.escape_html(title)}">${__("Sales Invoices")}, ${einv_dash_period_text(range)}</span>`
	);
}

// ---------------------------------------------------------------- data
function einv_dash_load($body, dash) {
	const request_no = ++dash.request_no;
	// Stop the old charts' resize listeners before their containers are replaced.
	einv_dash_destroy_charts(dash);
	$body.find(".einv-dash__groups").html(einv_dash_sections_html(() => `<div class="einv-group is-placeholder"><div class="einv-skel einv-skel--sm"></div><div class="einv-skel einv-skel--lg"></div><div class="einv-skel einv-skel--bar"></div></div>`));
	$body.find(".einv-alert").prop("hidden", true);
	$body.find(".einv-chart__body").html(`<div class="einv-empty">${__("Loading...")}</div>`);
	$body.find(".einv-rate").empty();
	frappe
		.xcall(`${EINV_DASH_METHOD}.get_dashboard_data`, {
			company: dash.company || null,
			from_date: dash.range.from || null,
			to_date: dash.range.to || null,
			all_not_submitted: dash.all_not_submitted,
		})
		.then((data) => {
			if (request_no !== dash.request_no) return; // an older request finished late
			dash.start_date = data.start_date || "";
			einv_dash_render_scope($body, dash);
			einv_dash_set_indicator(dash, data);
			einv_dash_render_groups($body, dash, data);
			einv_dash_render_charts($body, dash, data);
		})
		.catch(() => {
			if (request_no !== dash.request_no) return;
			$body.find(".einv-dash__groups").html(
				`<div class="einv-empty einv-empty--wide">${__("Could not load the dashboard. Refresh the page and try again.")}</div>`
			);
			$body.find(".einv-chart__body").html(`<div class="einv-empty">${__("Not available")}</div>`);
		});
}

// Page indicator: green when the selected Company sends e-invoices, red when
// it does not, none for All Companies.
function einv_dash_set_indicator(dash, data) {
	const page = dash.page;
	if (!page) return;
	if (data.einvoice_enabled === null || data.einvoice_enabled === undefined) {
		page.clear_indicator();
	} else if (data.einvoice_enabled) {
		page.set_indicator(__("E-Invoicing Enabled"), "green");
	} else {
		page.set_indicator(__("E-Invoicing Not Enabled"), "red");
	}
}

// ---------------------------------------------------------------- status cards
function einv_dash_sections_html(card_html) {
	return EINV_DASH_SECTIONS.map(([key, label]) => `
		<div class="einv-section">
			<div class="einv-section__label">${__(label)}</div>
			<div class="einv-section__grid">${EINV_DASH_GROUPS.filter((g) => g.section === key).map(card_html).join("")}</div>
		</div>`).join("");
}

function einv_dash_render_groups($body, dash, data) {
	const cards = data.cards || {};
	// All Submitted can count every date (All Not Submitted ticked); the other
	// cards' shares use the submitted invoices in scope (E-Invoice Starting Date rule).
	const all_submitted = (cards.submitted || {}).count || 0;
	const submitted = data.in_scope === undefined ? all_submitted : data.in_scope;
	const all_docs = submitted + ((cards.cancelled || {}).count || 0);
	const pct = (part, whole) => (whole ? (part * 100) / whole : 0);
	const pct_text = (value) => (value > 0 && value < 0.1 ? "<0.1" : format_number(value, null, 1));

	$body.find(".einv-dash__groups").html(einv_dash_sections_html((group) => {
		const card = cards[group.key] || { count: 0, amount: 0 };
		// Share bar: for All Submitted, the share sent to the provider; for
		// Cancelled, its share of all documents; otherwise its share of submitted.
		let share, share_text;
		if (group.key === "submitted") {
			share = pct(data.sent || 0, all_submitted);
			share_text = __("{0}% sent to the provider", [pct_text(share)]);
		} else if (group.key === "not_submitted") {
			const ns = data.not_submitted || {};
			share = pct(card.count, submitted);
			share_text = ns.all
				? __("All dates")
				: ns.from
				? __("From {0}", [frappe.datetime.str_to_user(ns.from)])
				: __("{0}% of submitted", [pct_text(share)]);
		} else if (group.key === "cancelled") {
			share = pct(card.count, all_docs);
			share_text = __("{0}% of all documents", [pct_text(share)]);
		} else {
			share = pct(card.count, submitted);
			share_text = __("{0}% of submitted", [pct_text(share)]);
		}
		const amount = data.currency
			? `<div class="einv-group__amount">${format_currency(card.amount, data.currency, 0)}</div>`
			: "";
		let href = einv_dash_report_url(dash, { status: group.key });
		if ((data.not_submitted || {}).all && (group.key === "not_submitted" || group.key === "submitted")) {
			// All Not Submitted ticked: these two cards count every date, without the starting date rule.
			href = einv_dash_report_url(dash, { status: group.key, from_date: "", to_date: "", from_start_date: 0 });
		}
		return `
			<a class="einv-group" href="${href}"
				style="--einv-accent: ${group.color};" data-group="${group.key}"
				title="${__("Open {0}", [__(EINV_DASH_REPORT)])}">
				<div class="einv-group__head">
					<span class="einv-group__chip" aria-hidden="true"></span>
					<span class="einv-group__title">${__(group.title)}</span>
					<span class="einv-group__arrow" aria-hidden="true">&#8599;</span>
				</div>
				<div class="einv-group__value ${card.count ? "" : "is-zero"}">${format_number(card.count, null, 0)}</div>
				${amount}
				<div class="einv-group__share">
					<span class="einv-group__track"><span class="einv-group__fill" style="width: ${Math.min(100, share)}%"></span></span>
					<span class="einv-group__share-text">${share_text}</span>
				</div>
				<div class="einv-group__note">${__(group.note)}</div>
			</a>`;
	}));

	const attention = data.attention || 0;
	const $alert = $body.find(".einv-alert");
	if (attention) {
		$alert
			.attr("href", einv_dash_report_url(dash, { status: "needs_attention" }))
			.attr("aria-label", attention === 1 ? __("1 invoice needs attention. Review it.") : __("{0} invoices need attention. Review them.", [attention]))
			.html(`<span class="einv-alert__dot" aria-hidden="true"></span>
				<span class="einv-alert__text"><strong class="einv-alert__count">${format_number(attention, null, 0)}</strong> ${attention === 1 ? __("invoice needs attention") : __("invoices need attention")}</span>
				<span class="einv-alert__cta">${__("Review")}<span class="einv-alert__arrow" aria-hidden="true">&rarr;</span></span>`)
			.prop("hidden", false);
		// Replay the entrance each time the numbers load.
		$alert.removeClass("is-in");
		$alert[0].offsetWidth;
		$alert.addClass("is-in");
	} else {
		$alert.prop("hidden", true);
	}
}

// ---------------------------------------------------------------- charts
function einv_dash_destroy_charts(dash) {
	Object.keys(dash.charts).forEach((key) => {
		const chart = dash.charts[key];
		if (chart && chart.destroy) chart.destroy();
		delete dash.charts[key];
	});
}

function einv_dash_chart(dash, key, $el, options) {
	if (dash.charts[key] && dash.charts[key].destroy) dash.charts[key].destroy();
	$el.empty();
	dash.charts[key] = new frappe.Chart($el[0], options);
}

function einv_dash_empty($el, text) {
	$el.html(`<div class="einv-empty">${text}</div>`);
}

function einv_dash_render_charts($body, dash, data) {
	const $chart = (key) => $body.find(`[data-chart="${key}"] .einv-chart__body`);
	const stages = data.stages || {};
	const sum = (list) => list.reduce((a, b) => a + (b || 0), 0);
	const no_sent = __("No e-invoices were sent to the provider in this period.");

	// 1. Sent over time: stacked bars per day, week or month.
	const trend = data.trend || { labels: [], series: {} };
	const unit = { day: __("per day"), week: __("per week (weeks start Monday)"), month: __("per month") }[trend.granularity] || "";
	$body.find('[data-chart="trend"] .einv-chart__sub').text(__("Sent e-invoices by stage, {0}", [unit]));
	const trend_stages = EINV_SENT_STAGES.filter((s) => sum((trend.series || {})[s] || []));
	if (!trend.labels.length || !trend_stages.length) {
		einv_dash_empty($chart("trend"), no_sent);
	} else {
		einv_dash_chart(dash, "trend", $chart("trend"), {
			data: {
				labels: trend.labels,
				datasets: trend_stages.map((s) => ({ name: __(s), values: trend.series[s] })),
			},
			type: "bar",
			height: 260,
			colors: trend_stages.map((s) => EINV_STAGE_COLORS[s]),
			barOptions: { stacked: 1, spaceRatio: 0.4 },
			axisOptions: { xAxisMode: "tick", yAxisMode: "span", xIsSeries: 1 },
			tooltipOptions: { formatTooltipY: (v) => format_number(v, null, 0) },
		});
	}

	// 2. Reporting status of sent e-invoices: reported rate, segmented bar, legend.
	if (data.reported_rate === null || data.reported_rate === undefined) {
		$body.find(".einv-rate").empty();
		einv_dash_empty($chart("reporting"), no_sent);
	} else {
		$body.find(".einv-rate").html(
			`<span class="einv-rate__value">${format_number(data.reported_rate, null, 1)}%</span>
			<span class="einv-rate__label">${__("reported to the FTA, of {0} sent", [format_number(data.sent, null, 0)])}</span>`
		);
		$chart("reporting").html(einv_dash_split_html(["Reported", "Waiting for FTA", "Rejected", "Failed"], stages, __("Reporting status split")));
	}

	// 3. Every submitted invoice by stage: segmented bar and legend.
	if (!EINV_SUBMITTED_STAGES.some((s) => stages[s])) {
		einv_dash_empty($chart("stages"), __("No submitted Sales Invoices in this period."));
	} else {
		$chart("stages").html(einv_dash_split_html(EINV_SUBMITTED_STAGES, stages, __("Submitted invoices by stage")));
	}

	// 4. Invoices and credit notes sent, by stage.
	const by_type = data.by_type || { invoice: {}, credit_note: {} };
	const type_stages = EINV_SENT_STAGES.filter((s) => (by_type.invoice[s] || 0) + (by_type.credit_note[s] || 0));
	if (!type_stages.length) {
		einv_dash_empty($chart("by_type"), no_sent);
	} else {
		einv_dash_chart(dash, "by_type", $chart("by_type"), {
			data: {
				labels: type_stages.map((s) => __(s)),
				datasets: [
					{ name: __("Invoice"), values: type_stages.map((s) => by_type.invoice[s] || 0) },
					{ name: __("Credit Note"), values: type_stages.map((s) => by_type.credit_note[s] || 0) },
				],
			},
			type: "bar",
			height: 260,
			colors: ["#2490EF", "#9C6ADE"],
			barOptions: { spaceRatio: 0.5 },
			axisOptions: { xAxisMode: "tick", yAxisMode: "span" },
		});
	}

	// 6. Most common reasons among invoices needing attention.
	const reasons = (data.reasons || {}).rows || [];
	$body.find(".einv-reasons__sub").text(
		(data.reasons || {}).sampled
			? __("Why invoices were rejected, failed or not accepted (latest 1,000)")
			: __("Why invoices were rejected, failed or not accepted")
	);
	if (!reasons.length) {
		einv_dash_empty($chart("reasons"), __("Nothing needs attention in this period."));
	} else {
		const esc = frappe.utils.escape_html;
		$chart("reasons").html(
			`<ul class="einv-reason-list">${reasons
				.map(
					(r, i) => `<li class="einv-reason">
						<span class="einv-reason__count">${format_number(r.count, null, 0)}</span>
						<span class="einv-reason__body">
							<span class="einv-reason__text">${esc(r.reason)}</span>
							${r.hint ? `<span class="einv-reason__hint">${esc(r.hint)}</span>` : ""}
						</span>
						<button type="button" class="btn btn-default btn-xs einv-ids-btn einv-reason__ids" data-idx="${i}" aria-haspopup="dialog">${esc(einv_dash_ids_label(r))}${frappe.utils.icon("right", "xs")}</button>
					</li>`
				)
				.join("")}</ul>
			<a class="einv-reason__all" href="${einv_dash_report_url(dash, { status: "needs_attention" })}">${__("See all in the report")} &rarr;</a>`
		);
		$chart("reasons").off("click.ids").on("click.ids", ".einv-reason__ids", function () {
			const r = reasons[+this.dataset.idx];
			einv_open_reason_drawer({
				title: r.reason,
				hint: r.hint,
				detail: r.detail,
				subject: r.subject,
				items: r.items || [],
				customer_action: (customer) => ({ href: einv_dash_report_url(dash, { status: "needs_attention", customer }) }),
				footer: { label: __("See these in the report"), href: einv_dash_report_url(dash, { status: "needs_attention" }) },
			});
		});
	}

	// 5. Customers with the most invoices needing attention (bar list).
	const customers = data.customers || [];
	if (!customers.length) {
		einv_dash_empty($chart("customers"), __("Nothing needs attention in this period."));
	} else {
		const max = Math.max(...customers.map((c) => c.count));
		const esc = frappe.utils.escape_html;
		$chart("customers").html(
			`<ul class="einv-cust-list">${customers
				.map(
					(c) => `<li>
						<button type="button" class="einv-cust-bar" data-customer="${esc(c.customer || "")}"
							title="${__("Open the invoices of {0} that need attention", [esc(c.customer_name || c.customer)])}">
							<span class="einv-cust-bar__name">${esc(c.customer_name || c.customer)}</span>
							<span class="einv-cust-bar__count">${format_number(c.count, null, 0)}</span>
							<span class="einv-cust-bar__track"><span class="einv-cust-bar__fill" style="width: ${Math.max(4, (c.count * 100) / max)}%"></span></span>
						</button>
					</li>`
				)
				.join("")}</ul>`
		);
	}
}

// Segmented bar plus a legend with count and share, for a set of stages.
function einv_dash_split_html(stage_list, stages, label) {
	const parts = stage_list.map((s) => ({ stage: s, count: stages[s] || 0 }));
	const total = parts.reduce((a, p) => a + p.count, 0) || 1;
	const share = (count) => (count * 100) / total;
	const pct = (count) => {
		const value = share(count);
		return value > 0 && value < 0.1 ? "<0.1%" : `${format_number(value, null, 1)}%`;
	};
	return `
		<div class="einv-seg" role="img" aria-label="${label}">
			${parts.filter((p) => p.count).map((p) => `<span class="einv-seg__part" style="width: ${share(p.count)}%; background: ${EINV_STAGE_COLORS[p.stage]};" title="${__(p.stage)}: ${format_number(p.count, null, 0)}"></span>`).join("")}
		</div>
		<ul class="einv-legend">
			${parts.map((p) => `
				<li class="${p.count ? "" : "is-zero"}">
					<span class="einv-legend__dot" style="background: ${EINV_STAGE_COLORS[p.stage]};"></span>
					<span class="einv-legend__label">${__(p.stage)}</span>
					<span class="einv-legend__count">${format_number(p.count, null, 0)}</span>
					<span class="einv-legend__pct">${pct(p.count)}</span>
				</li>`).join("")}
		</ul>`;
}

// ---------------------------------------------------------------- help ("i" button)
// Short, plain help for Finance users: one line per card, chart and the list.
const EINV_HELP_CARDS = {
	submitted: "Submitted invoices and credit notes. Tick All Not Submitted to count every date.",
	success: "Accepted by the provider.",
	reported: "Accepted by the FTA. Nothing to do.",
	waiting: "Accepted by the provider. FTA reply pending.",
	rejected: "Refused by the provider or the FTA. Check the reason and send again.",
	failed: "Delivery failed. Check the reason and send again.",
	not_submitted: "No e-invoice yet. Tick All Not Submitted to see every date.",
	cancelled: "Cancelled invoices. These are not sent.",
};

// ---------------------------------------------------------------- attention popup
// Stage text in the popup; a Not Submitted invoice here was tried and not accepted.
const EINV_ATTENTION_STAGE = { "Not Submitted": "Not accepted" };

// Invoices needing attention, grouped by what has to be fixed: each reason
// shows its fix once, then its invoices. The button opens the same invoices
// in the E-Invoice Sales Register.
function einv_dash_show_attention(dash) {
	const esc = frappe.utils.escape_html;
	const n = (v) => format_number(v, null, 0);
	const stage_text = (stage) => __(EINV_ATTENTION_STAGE[stage] || stage);
	const report_url = einv_dash_report_url(dash, { status: "needs_attention" });
	const dialog = new frappe.ui.Dialog({
		title: __("Invoices needing attention"),
		size: "large",
		fields: [{ fieldtype: "HTML", fieldname: "list" }],
		primary_action_label: __("Open in Report"),
		primary_action: () => {
			dialog.hide();
			// Same as clicking a link: the report reads its filters from the route.
			const url = new URL(report_url, window.location.origin);
			frappe.route_options = Object.fromEntries(url.searchParams.entries());
			frappe.set_route(url.pathname);
		},
		secondary_action_label: __("Close"),
		secondary_action: () => dialog.hide(),
	});
	dialog.$wrapper.addClass("einv-att-dialog");
	// A new popup is built each time; drop this one once it is closed.
	dialog.$wrapper.on("hidden.bs.modal", () => dialog.$wrapper.remove());
	dialog.$wrapper.find(".modal-title").after(
		`<div class="einv-att__sub">${esc(dash.company || __("All Companies"))} &middot; ${einv_dash_period_text(dash.range)}</div>`
	);
	const $primary = dialog.get_primary_btn().addClass("einv-att__report").prop("disabled", true);
	$primary.html(`${__("Open in Report")}<span class="einv-att__report-arrow" aria-hidden="true">&rarr;</span>`);
	dialog.custom_actions.html(`<p class="einv-att__foot"></p>`);
	const $box = dialog.fields_dict.list.$wrapper;
	$box.html(`
		<div class="einv-att">
			<div class="einv-att__summary">
				<dl class="einv-att__stats">
					<div><dt>${__("Invoices")}</dt><dd class="einv-att__count-text">&hellip;</dd></div>
					<div><dt>${__("Customers")}</dt><dd class="einv-att__customers">&hellip;</dd></div>
					<div><dt>${__("Amount")}</dt><dd class="einv-att__total">&hellip;</dd></div>
				</dl>
				<div class="einv-att__split">
					<div class="einv-att__bar" aria-hidden="true"></div>
					<div class="einv-att__stages"></div>
				</div>
			</div>
			<div class="einv-att__tools">
				<label class="einv-att__search-wrap" for="einv-att-search">
					<svg class="einv-att__search-icon" viewBox="0 0 16 16" aria-hidden="true"><circle cx="7" cy="7" r="4.5" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M10.5 10.5 14 14" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>
					<input type="search" class="einv-att__search" id="einv-att-search" placeholder="${__("Search invoice, customer or reason")}" aria-label="${__("Search invoice, customer or reason")}">
				</label>
				<span class="einv-att__groups-count"></span>
			</div>
			<div class="einv-att__scroll" tabindex="0" aria-label="${__("Invoices needing attention")}">
				<div class="einv-att__list">${Array.from({ length: 4 }, () => `<div class="einv-att__row is-placeholder"><div class="einv-skel einv-skel--sm"></div></div>`).join("")}</div>
				<div class="einv-att__none" hidden>${__("No invoices match the search.")}</div>
			</div>
		</div>`);
	dialog.show();

	frappe
		.xcall(`${EINV_DASH_METHOD}.get_attention_invoices`, {
			company: dash.company || "",
			from_date: dash.range.from || "",
			to_date: dash.range.to || "",
		})
		.then((data) => {
			const rows = data.rows || [];
			const total = data.total || 0;
			$box.find(".einv-att__count-text").text(n(total));
			if (!rows.length) {
				$box.find(".einv-att__customers").text("0");
				$box.find(".einv-att__total").text("-");
				$box.find(".einv-att__list").html(`<div class="einv-att__empty">${__("No invoices need attention for these filters.")}</div>`);
				$box.find(".einv-att__search").prop("disabled", true);
				return;
			}

			// Summary: customers, amount (one currency only) and the stage split.
			const customers = new Set(rows.map((r) => r.customer));
			const currencies = new Set(rows.map((r) => r.currency));
			const amount = rows.reduce((sum, r) => sum + flt(r.grand_total), 0);
			$box.find(".einv-att__customers").text(n(customers.size));
			$box.find(".einv-att__total").text(currencies.size === 1 ? format_currency(amount, rows[0].currency) : __("Mixed currencies"));
			const stages = {};
			rows.forEach((r) => (stages[r.stage] = (stages[r.stage] || 0) + 1));
			const order = Object.keys(stages).sort((x, y) => stages[y] - stages[x]);
			$box.find(".einv-att__bar").html(order.map((st) => `<span style="flex: ${stages[st]}; background: ${EINV_STAGE_COLORS[st] || "#8D99A6"}"></span>`).join(""));
			$box.find(".einv-att__stages").html(order.map((st) => `<span class="einv-att__chip"><i style="background: ${EINV_STAGE_COLORS[st] || "#8D99A6"}"></i>${esc(stage_text(st))} <b>${n(stages[st])}</b></span>`).join(""));

			// Groups by reason, biggest first; invoices keep the latest-first order.
			const groups = [];
			const by_reason = {};
			rows.forEach((r) => {
				const key = r.reason || __("Unknown reason");
				if (!by_reason[key]) groups.push((by_reason[key] = { reason: key, hint: r.hint, rows: [] }));
				by_reason[key].rows.push(r);
			});
			groups.sort((x, y) => y.rows.length - x.rows.length);
			$box.find(".einv-att__groups-count").text(groups.length === 1 ? __("1 reason") : __("{0} reasons", [n(groups.length)]));
			$box.find(".einv-att__list").html(groups.map((g, gi) => `
				<section class="einv-att__group" aria-labelledby="einv-att-g${gi}">
					<header class="einv-att__group-head">
						<div class="einv-att__group-title">
							<h4 class="einv-att__reason-label" id="einv-att-g${gi}">${esc(g.reason)}</h4>
							<span class="einv-att__group-count">${n(g.rows.length)}</span>
						</div>
						${g.hint ? `<p class="einv-att__hint"><span class="einv-att__fix">${__("Fix")}</span>${esc(g.hint)}</p>` : ""}
					</header>
					${g.rows.map((r) => {
						const date = r.posting_date ? frappe.datetime.str_to_user(r.posting_date) : "";
						const search = `${r.name} ${r.customer || ""} ${r.customer_name || ""} ${g.reason}`.toLowerCase();
						return `<div class="einv-att__row" data-search="${esc(search)}">
							<div class="einv-att__inv">
								<a class="einv-att__id" href="/app/sales-invoice/${encodeURIComponent(r.name)}">${esc(r.name)}</a>
								${r.is_return ? `<span class="einv-att__tag">${__("Credit Note")}</span>` : ""}
							</div>
							<div class="einv-att__customer" title="${esc(r.customer || "")}">${esc(r.customer_name || r.customer || "")}${r.customer && r.customer !== r.customer_name ? `<span class="einv-att__cust-id">${esc(r.customer)}</span>` : ""}</div>
							<div class="einv-att__date">${esc(date)}</div>
							<div class="einv-att__stage" style="--einv-stage: ${EINV_STAGE_COLORS[r.stage] || "#8D99A6"}">${esc(stage_text(r.stage))}</div>
							<div class="einv-att__amount">${format_currency(r.grand_total, r.currency)}</div>
						</div>`;
					}).join("")}
				</section>`).join(""));
			dialog.custom_actions.find(".einv-att__foot").text(
				total > rows.length
					? __("Showing the latest {0} of {1}. The report shows them all.", [n(rows.length), n(total)])
					: total === 1
					? __("The report opens with this invoice.")
					: __("The report opens with these {0} invoices.", [n(total)])
			);
			$primary.prop("disabled", false);
		})
		.catch(() => {
			$box.find(".einv-att__count-text, .einv-att__customers, .einv-att__total").text("-");
			$box.find(".einv-att__list").html(`<div class="einv-att__empty is-error"><b>${__("Could not load the invoices")}</b><span>${__("Refresh the dashboard and try again, or open the report.")}</span></div>`);
			$primary.prop("disabled", false);
		});

	$box.on("input", ".einv-att__search", (e) => {
		const term = (e.currentTarget.value || "").trim().toLowerCase();
		let shown = 0;
		$box.find(".einv-att__group").each((_, group) => {
			let in_group = 0;
			$(group).find(".einv-att__row").each((__, row) => {
				const match = !term || row.getAttribute("data-search").includes(term);
				row.hidden = !match;
				if (match) in_group++;
			});
			group.hidden = !in_group;
			shown += in_group;
		});
		$box.find(".einv-att__none").prop("hidden", shown > 0);
	});
	// Opening an invoice closes the popup.
	$box.on("click", ".einv-att__id", () => dialog.hide());
}

function einv_dash_show_help() {
	const row = (term, text) => `<div class="einv-help__item"><div class="einv-help__term">${term}</div><div class="einv-help__text">${text}</div></div>`;
	const dialog = new frappe.ui.Dialog({
		title: __("About this dashboard"),
		fields: [{ fieldtype: "HTML", fieldname: "help" }],
	});
	dialog.fields_dict.help.$wrapper.html(`
		<div class="einv-help">
			<p class="einv-help__intro">${__("Everything follows the Company and Duration filters and starts from the E-Invoice Starting Date, plus older invoices sent for e-invoicing. Amounts show for one Company only. The green or red label shows whether that Company sends e-invoices.")}</p>
			<h5>${__("Cards")}</h5>
			${EINV_DASH_GROUPS.map((g) => row(__(g.title), __(EINV_HELP_CARDS[g.key]))).join("")}
			<p class="einv-help__tip">${__("Click a card to see those invoices in the E-Invoice Sales Register.")}</p>
			<h5>${__("Charts")}</h5>
			${row(__("E-Invoices Sent Over Time"), __("Invoices sent each day, week or month, by status."))}
			${row(__("Reporting Status"), __("How many sent invoices the FTA accepted."))}
			${row(__("Submitted Invoices by Stage"), __("Where all submitted invoices stand."))}
			${row(__("Invoices and Credit Notes Sent"), __("Sent invoices split by document type."))}
			${row(__("Top Failing Customers"), __("Customers with the most problem invoices. Click a name to see them."))}
			${row(__("Top Failure Reasons"), __("The most common reasons, what to check, and how many invoices have each. The button lists the customers or invoices to fix."))}
			<h5>${__("Sales Invoices")}</h5>
			<p class="einv-help__intro">${__("Search, filter and sort invoices. Click a row to open it.")}</p>
		</div>`);
	dialog.show();
}

// ---------------------------------------------------------------- sales invoice list
class EInvoiceSalesList {
	constructor($panel, get_range, saved = {}, on_save = null) {
		this.$panel = $panel;
		this.get_range = get_range;
		this.on_save = on_save;
		this.state = { sort_by: "posting_date", sort_order: "desc", page: 1, page_size: 20 };
		this.request_no = 0;
		this.silent = false;
		this.make();
		this.restore(saved).then(() => this.load());
	}

	// Put back the saved search, filters, sort and rows per page.
	async restore(saved) {
		const values = saved.values || {};
		if (EInvoiceSalesList.SORTS.includes(saved.sort_by)) this.state.sort_by = saved.sort_by;
		if (["asc", "desc"].includes(saved.sort_order)) this.state.sort_order = saved.sort_order;
		if ([20, 50, 100].includes(cint(saved.page_size))) this.state.page_size = cint(saved.page_size);
		this.silent = true;
		try {
			for (const [key, control] of Object.entries(this.controls)) {
				if (values[key] === undefined || values[key] === null) continue;
				if (key === "search") control.$input.val(values[key]);
				else await control.set_value(values[key]);
			}
		} finally {
			this.silent = false;
		}
	}

	save() {
		if (!this.on_save) return;
		const values = {};
		Object.entries(this.controls).forEach(([key, control]) => {
			values[key] = key === "search" ? control.$input.val() : control.get_value() || "";
		});
		this.on_save({ values, sort_by: this.state.sort_by, sort_order: this.state.sort_order, page_size: this.state.page_size });
	}

	make() {
		this.$panel.html(`
			<div class="einv-panel__head">
				<div>
					<div class="einv-panel__title">${__("Sales Invoices")}
						<span class="einv-count-badge"></span>
					</div>
					<div class="einv-panel__sub">${__("Search by invoice, customer or e-invoice document ID. Company and dates follow the filters at the top.")}</div>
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
		// All Not Submitted ticked: every submitted invoice of every date, the
		// same as the All Submitted card. Else the Duration and the E-Invoice
		// Starting Date rule.
		const scope = range.all
			? { from_date: "", to_date: "", from_start_date: 0 }
			: { from_date: range.from, to_date: range.to, from_start_date: 1 };
		return Object.assign(values, this.state, { company: range.company || "" }, scope);
	}

	load() {
		this.save();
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

EInvoiceSalesList.SORTS = ["name", "customer", "posting_date", "einvoice", "reporting", "grand_total"];

// ---------------------------------------------------------------- styles
// Uses the desk's own colour variables so the page follows the light and dark
// themes; status accents are fixed hex values shared with the charts.
function einv_dash_add_styles() {
	$("#einv-dash-styles").remove(); // replace a copy left by an earlier version
	$(`<style id="einv-dash-styles">
		.einv-dash {
			--einv-radius: 14px;
			--einv-surface: var(--card-bg, #fff);
			--einv-line: var(--border-color, #e7e9ec);
			--einv-soft: var(--subtle-fg, #f4f5f7);
			--einv-ink: var(--heading-color, var(--text-color));
			--einv-shadow: 0 1px 2px rgba(16, 24, 40, 0.04), 0 1px 3px rgba(16, 24, 40, 0.03);
			--einv-shadow-hover: 0 8px 24px -6px rgba(16, 24, 40, 0.12), 0 2px 6px rgba(16, 24, 40, 0.05);
			display: grid; grid-template-columns: minmax(0, 1fr); gap: 24px; padding-block: 4px 48px;
		}
		.einv-dash > * { min-width: 0; }
		#page-e-invoice-dashboard .page-form .frappe-control[data-fieldname="einv_company"] { flex: 0 0 280px; max-width: 100%; }

		/* top: scope + attention */
		.einv-dash__top { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }
		.einv-dash__scope { display: flex; flex-wrap: wrap; gap: 8px; align-items: baseline; color: var(--text-muted); font-size: var(--text-md); }
		.einv-alert {
			--einv-alert: #D92D20;
			position: relative; display: inline-flex; align-items: center; gap: 12px; padding: 5px 5px 5px 14px; border-radius: 999px;
			font-size: var(--text-sm); font-weight: 500; text-decoration: none; color: #B42318;
			background: linear-gradient(180deg, rgba(254, 243, 242, 0.95), rgba(254, 228, 226, 0.85));
			border: 1px solid rgba(217, 45, 32, 0.25);
			box-shadow: 0 1px 2px rgba(180, 35, 24, 0.06);
			transition: transform .18s ease, box-shadow .18s ease, border-color .18s ease, background .18s ease;
		}
		.einv-alert.is-in { animation: einv-alert-in .35s ease-out backwards; }
		.einv-alert:hover, .einv-alert:focus-visible {
			text-decoration: none; color: #B42318; transform: translateY(-1px);
			border-color: rgba(217, 45, 32, 0.45); box-shadow: 0 6px 16px rgba(180, 35, 24, 0.16);
		}
		.einv-alert:focus-visible { outline: 2px solid var(--einv-alert); outline-offset: 2px; }
		.einv-alert:active { transform: translateY(0); box-shadow: 0 1px 2px rgba(180, 35, 24, 0.1); }
		.einv-alert__dot { position: relative; flex: none; width: 8px; height: 8px; border-radius: 50%; background: var(--einv-alert); }
		.einv-alert__dot::after {
			content: ""; position: absolute; inset: 0; border-radius: 50%; background: var(--einv-alert);
			animation: einv-alert-ping 1.8s cubic-bezier(0, 0, .2, 1) infinite;
		}
		.einv-alert__count { font-weight: 700; font-variant-numeric: tabular-nums; }
		.einv-alert__cta {
			display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px 4px 12px; border-radius: 999px;
			font-weight: 600; color: #fff; background: var(--einv-alert);
			transition: background .18s ease;
		}
		.einv-alert:hover .einv-alert__cta, .einv-alert:focus-visible .einv-alert__cta { background: #B42318; }
		.einv-alert__arrow { display: inline-block; transition: transform .18s ease; }
		.einv-alert:hover .einv-alert__arrow, .einv-alert:focus-visible .einv-alert__arrow { transform: translateX(3px); }
		@keyframes einv-alert-ping { 0% { transform: scale(1); opacity: .55; } 80%, 100% { transform: scale(2.6); opacity: 0; } }
		@keyframes einv-alert-in { from { opacity: 0; transform: translateY(-4px); } to { opacity: 1; transform: none; } }
		[data-theme="dark"] .einv-alert { background: rgba(217, 45, 32, 0.14); border-color: rgba(253, 162, 155, 0.3); box-shadow: none; }
		[data-theme="dark"] .einv-alert:hover, [data-theme="dark"] .einv-alert:focus-visible { box-shadow: 0 6px 16px rgba(0, 0, 0, 0.35); }
		[data-theme="dark"] .einv-alert, [data-theme="dark"] .einv-alert:hover, [data-theme="dark"] .einv-alert:focus-visible { color: #FDA29B; }

		/* status cards */
		.einv-dash__groups { display: grid; gap: 20px; }
		.einv-section { display: grid; gap: 10px; }
		.einv-section__label {
			font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.08em; color: var(--text-muted);
		}
		.einv-section__grid { display: grid; gap: 14px; grid-template-columns: repeat(4, minmax(0, 1fr)); }
		.einv-group {
			position: relative; min-width: 0; padding: 16px 18px 14px; display: flex; flex-direction: column; gap: 4px;
			background: var(--einv-surface); border: 1px solid var(--einv-line); border-radius: var(--einv-radius);
			box-shadow: var(--einv-shadow); color: inherit; text-decoration: none;
			transition: box-shadow .18s ease, transform .18s ease, border-color .18s ease;
		}
		a.einv-group:hover, a.einv-group:focus-visible {
			text-decoration: none; color: inherit; transform: translateY(-1px);
			box-shadow: var(--einv-shadow-hover); border-color: color-mix(in srgb, var(--einv-accent) 35%, var(--einv-line));
		}
		a.einv-group:focus-visible { outline: 2px solid var(--einv-accent); outline-offset: 2px; }
		.einv-group__head { display: flex; gap: 10px; align-items: center; min-width: 0; margin-bottom: 6px; }
		.einv-group__chip {
			flex: none; width: 10px; height: 10px; border-radius: 3px; background: var(--einv-accent);
			box-shadow: 0 0 0 4px color-mix(in srgb, var(--einv-accent) 16%, transparent);
		}
		.einv-group__title { font-size: var(--text-sm); font-weight: 600; color: var(--text-muted); min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
		.einv-group__arrow { margin-left: auto; font-size: 14px; color: var(--text-light, var(--text-muted)); opacity: 0; transition: opacity .15s, color .15s; }
		a.einv-group:hover .einv-group__arrow, a.einv-group:focus-visible .einv-group__arrow { opacity: 1; color: var(--einv-accent); }
		.einv-group__value {
			font-size: 30px; font-weight: 650; line-height: 1.1; letter-spacing: -0.02em; color: var(--einv-ink);
			font-variant-numeric: tabular-nums; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
		}
		.einv-group__value.is-zero { color: var(--text-light, var(--text-muted)); }
		.einv-group__amount { font-size: var(--text-sm); color: var(--text-muted); font-variant-numeric: tabular-nums; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
		.einv-group__share { display: grid; gap: 5px; margin-top: 10px; }
		.einv-group__track { height: 4px; border-radius: 2px; background: var(--einv-soft); overflow: hidden; }
		.einv-group__fill { display: block; height: 100%; min-width: 0; border-radius: 2px; background: var(--einv-accent); }
		.einv-group__share-text { font-size: 11px; color: var(--text-muted); font-variant-numeric: tabular-nums; }
		.einv-group__note {
			margin-top: 8px; padding-top: 9px; border-top: 1px dashed var(--einv-line);
			font-size: var(--text-xs); color: var(--text-muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
		}
		.einv-group.is-placeholder { min-height: 150px; gap: 10px; }
		.einv-skel { border-radius: 6px; background: var(--einv-soft); animation: einv-pulse 1.2s ease-in-out infinite; }
		.einv-skel--sm { width: 45%; height: 12px; }
		.einv-skel--lg { width: 35%; height: 30px; }
		.einv-skel--bar { width: 100%; height: 4px; margin-top: auto; }
		@keyframes einv-pulse { 50% { opacity: .5; } }

		/* panels */
		.einv-panel {
			background: var(--einv-surface); border: 1px solid var(--einv-line); border-radius: var(--einv-radius);
			box-shadow: var(--einv-shadow); padding: 18px 20px;
		}
		.einv-panel__head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; margin-bottom: 14px; }
		.einv-panel__title { font-size: var(--text-base, 14px); font-weight: 600; color: var(--einv-ink); display: flex; align-items: center; gap: 8px; letter-spacing: -0.005em; }
		.einv-panel__sub { font-size: var(--text-xs); color: var(--text-muted); margin-top: 3px; }
		.einv-count-badge {
			font-size: 11px; font-weight: 600; padding: 2px 8px; border-radius: 999px;
			background: var(--einv-soft); color: var(--text-muted); font-variant-numeric: tabular-nums;
		}
		.einv-count-badge:empty { display: none; }

		/* charts */
		.einv-dash__charts { display: grid; gap: 20px; grid-template-columns: repeat(6, minmax(0, 1fr)); }
		.einv-dash__charts > .einv-chart { grid-column: span 2; min-width: 0; display: flex; flex-direction: column; }
		.einv-dash__charts > .einv-chart--trend { grid-column: span 4; }
		.einv-dash__charts > .einv-chart--half { grid-column: span 3; }
		.einv-chart__body { min-height: 180px; flex: 1; }
		.einv-chart__body .chart-container { margin: 0 -10px; }
		.einv-chart__body .chart-legend text, .einv-chart__body .x.axis text, .einv-chart__body .y.axis text { fill: var(--text-muted); }
		.einv-empty {
			display: flex; align-items: center; justify-content: center; min-height: 180px; height: 100%; padding: 16px;
			text-align: center; color: var(--text-muted); font-size: var(--text-sm);
			border: 1px dashed var(--einv-line); border-radius: 10px; background: color-mix(in srgb, var(--einv-soft) 50%, transparent);
		}
		.einv-rate { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; margin-bottom: 16px; }
		.einv-rate:empty { display: none; }
		.einv-rate__value { font-size: 34px; font-weight: 650; line-height: 1; letter-spacing: -0.02em; color: #30A66D; font-variant-numeric: tabular-nums; }
		.einv-rate__label { font-size: var(--text-sm); color: var(--text-muted); }
		.einv-seg { display: flex; gap: 3px; height: 10px; border-radius: 5px; overflow: hidden; background: var(--einv-soft); margin-bottom: 16px; }
		.einv-seg__part { display: block; height: 100%; min-width: 4px; }
		.einv-legend { list-style: none; margin: 0; padding: 0; display: grid; gap: 2px; }
		.einv-legend li {
			display: grid; grid-template-columns: auto minmax(0, 1fr) auto 56px; gap: 10px; align-items: center;
			padding: 8px 2px; border-top: 1px solid var(--einv-line); font-size: var(--text-sm);
		}
		.einv-legend li:first-child { border-top: 0; }
		.einv-legend li.is-zero { color: var(--text-muted); }
		.einv-legend__dot { width: 8px; height: 8px; border-radius: 2px; }
		.einv-legend__count { font-weight: 600; font-variant-numeric: tabular-nums; }
		.einv-legend__pct { text-align: right; color: var(--text-muted); font-variant-numeric: tabular-nums; }
		.einv-reason-list { list-style: none; margin: 0; padding: 0; display: grid; }
		.einv-reason { display: grid; grid-template-columns: 40px minmax(0, 1fr) auto; gap: 12px; align-items: center; padding: 9px 2px; border-top: 1px solid var(--einv-line); }
		.einv-reason:first-child { border-top: 0; padding-top: 2px; }
		.einv-reason__count {
			display: inline-flex; justify-content: center; min-width: 32px; padding: 3px 6px; border-radius: 8px;
			font-size: var(--text-sm); font-weight: 600; font-variant-numeric: tabular-nums;
			color: #B42318; background: rgba(226, 76, 76, 0.1);
		}
		.einv-reason__body { display: grid; gap: 2px; min-width: 0; }
		.einv-reason__text { font-size: var(--text-sm); font-weight: 500; line-height: 1.35; color: var(--text-color); }
		.einv-reason__hint { font-size: var(--text-xs); line-height: 1.4; color: var(--text-muted); }
		.einv-ids-btn { display: inline-flex; align-items: center; gap: 4px; padding-inline: 10px 6px; font-weight: 500; white-space: nowrap; }
		.einv-ids-btn .icon { margin: 0; stroke: currentColor; }
		.einv-reason__all { display: inline-block; margin-top: 10px; font-size: var(--text-sm); font-weight: 600; color: var(--text-muted); }
		.einv-reason__all:hover { color: var(--text-color); text-decoration: none; }
		[data-theme="dark"] .einv-reason__count { color: #FDA29B; }
		.einv-cust-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 2px; }
		.einv-cust-bar {
			all: unset; box-sizing: border-box; width: 100%; cursor: pointer; padding: 8px 10px; border-radius: 10px;
			display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 6px 12px; align-items: baseline;
			transition: background .15s;
		}
		.einv-cust-bar:hover { background: var(--einv-soft); }
		.einv-cust-bar:focus-visible { outline: 2px solid var(--primary, #2490EF); outline-offset: 0; }
		.einv-cust-bar__name { font-size: var(--text-sm); color: var(--text-color); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
		.einv-cust-bar__count { font-size: var(--text-sm); font-weight: 600; color: #D92D20; font-variant-numeric: tabular-nums; }
		.einv-cust-bar__track { grid-column: 1 / -1; height: 4px; border-radius: 2px; background: var(--einv-soft); overflow: hidden; }
		.einv-cust-bar__fill { display: block; height: 100%; border-radius: 2px; background: linear-gradient(90deg, #F97066, #D92D20); }

		/* help dialog */
		.einv-help h5 { margin: 20px 0 8px; font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.08em; color: var(--text-muted); }
		.einv-help h5:first-of-type { margin-top: 14px; }
		.einv-help__intro { color: var(--text-muted); margin-bottom: 8px; max-width: 72ch; }
		.einv-help__item { display: grid; grid-template-columns: 170px minmax(0, 1fr); gap: 12px; padding: 7px 0; border-top: 1px solid var(--border-color); font-size: var(--text-sm); }
		.einv-help__tip { margin: 8px 0 0; font-size: var(--text-sm); color: var(--text-muted); }
		.einv-help__term { font-weight: 600; color: var(--heading-color, var(--text-color)); }
		.einv-help__text { color: var(--text-color); max-width: 72ch; }
		.einv-att-dialog { --einv-att-band: var(--subtle-accent, #f8f8f8); --einv-att-hover: var(--subtle-fg, #f4f5f7); --einv-att-line: var(--border-color, #e7e9ec); --einv-att-soft: var(--subtle-fg, #f4f5f7); --einv-soft: var(--einv-att-soft); --einv-att-ink: var(--heading-color, var(--text-color)); }
		.einv-att-dialog .modal-header .title-section { flex-direction: column; align-items: flex-start; gap: 2px; }
		.einv-att-dialog .modal-title { font-size: var(--text-lg); font-weight: 600; color: var(--einv-att-ink); }
		.einv-att__sub { font-size: var(--text-sm); color: var(--text-muted); }
		.einv-att-dialog .modal-body { padding-top: 0; }
		.einv-att-dialog .modal-footer { align-items: center; gap: 12px; }
		.einv-att-dialog .custom-actions { flex: 1 1 auto; min-width: 0; }
		.einv-att__foot { margin: 0; font-size: var(--text-sm); color: var(--text-muted); }
		.einv-att__report { display: inline-flex; align-items: center; gap: 8px; }
		.einv-att__report-arrow { display: inline-block; transition: transform .18s ease; }
		.einv-att__report:hover .einv-att__report-arrow, .einv-att__report:focus-visible .einv-att__report-arrow { transform: translateX(3px); }
		.einv-att { display: flex; flex-direction: column; gap: 14px; }
		.einv-att__summary { display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between; gap: 12px 32px; padding: 14px 0 16px; border-bottom: 1px solid var(--einv-att-line); }
		.einv-att__stats { display: flex; gap: 32px; margin: 0; }
		.einv-att__stats dt { font-size: 11px; font-weight: 500; text-transform: uppercase; letter-spacing: 0.07em; color: var(--text-muted); margin-bottom: 2px; }
		.einv-att__stats dd { margin: 0; font-size: 22px; line-height: 1.2; font-weight: 600; color: var(--einv-att-ink); font-variant-numeric: tabular-nums; }
		.einv-att__count-text { color: #B42318 !important; }
		.einv-att__split { display: flex; flex-direction: column; gap: 8px; min-width: 200px; flex: 0 1 280px; }
		.einv-att__bar { display: flex; gap: 2px; height: 6px; border-radius: 3px; overflow: hidden; background: var(--einv-att-soft); }
		.einv-att__bar span { display: block; height: 100%; }
		.einv-att__stages { display: flex; flex-wrap: wrap; gap: 4px 14px; justify-content: flex-end; font-size: var(--text-xs); color: var(--text-muted); }
		.einv-att__chip { display: inline-flex; align-items: center; gap: 6px; }
		.einv-att__chip i { width: 8px; height: 8px; border-radius: 2px; }
		.einv-att__chip b { color: var(--einv-att-ink); font-weight: 600; font-variant-numeric: tabular-nums; }
		.einv-att__tools { display: flex; align-items: center; gap: 12px; }
		.einv-att__search-wrap { position: relative; flex: 1 1 auto; margin: 0; }
		.einv-att__search-icon { position: absolute; left: 11px; top: 50%; width: 14px; height: 14px; transform: translateY(-50%); color: var(--text-muted); pointer-events: none; }
		.einv-att__search { width: 100%; height: 34px; padding: 0 12px 0 32px; border: 1px solid var(--einv-att-line); border-radius: 8px; background: var(--control-bg, var(--einv-att-soft)); color: var(--text-color); font-size: var(--text-sm); }
		.einv-att__search:focus { outline: none; border-color: var(--gray-500, #98a2b3); box-shadow: 0 0 0 3px var(--einv-att-soft); background: var(--card-bg, #fff); }
		.einv-att__groups-count { flex: none; font-size: var(--text-sm); color: var(--text-muted); }
		.einv-att__scroll { max-height: min(52vh, 480px); overflow-y: auto; overscroll-behavior: contain; margin: 0 -20px; padding: 0 20px; border-top: 1px solid var(--einv-att-line); border-bottom: 1px solid var(--einv-att-line); }
		.einv-att__scroll:focus-visible { outline: 2px solid var(--gray-500, #98a2b3); outline-offset: -2px; }
		.einv-att__group + .einv-att__group { border-top: 1px solid var(--einv-att-line); }
		.einv-att__group-head { position: sticky; top: 0; z-index: 1; margin: 0 -20px; padding: 10px 20px 9px; background: var(--einv-att-band, var(--einv-att-soft)); border-bottom: 1px solid var(--einv-att-line); }
		.einv-att__group-title { display: flex; align-items: baseline; gap: 10px; }
		.einv-att__reason-label { margin: 0; font-size: var(--text-md); font-weight: 600; color: var(--einv-att-ink); }
		.einv-att__group-count { font-size: var(--text-sm); color: var(--text-muted); font-variant-numeric: tabular-nums; }
		.einv-att__hint { display: flex; gap: 8px; margin: 4px 0 0; font-size: var(--text-sm); color: var(--text-color); max-width: 72ch; }
		.einv-att__fix { flex: none; align-self: flex-start; margin-top: 1px; padding: 0 6px; border-radius: 4px; font-size: 10px; line-height: 18px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.08em; color: #B54708; background: rgba(247, 144, 9, 0.12); }
		.einv-att__row { display: grid; grid-template-columns: minmax(150px, auto) minmax(0, 1fr) 86px 96px minmax(110px, auto); align-items: center; gap: 16px; margin: 0 -20px; padding: 11px 20px; font-size: var(--text-sm); transition: background-color .12s ease; }
		.einv-att__row + .einv-att__row { border-top: 1px solid var(--einv-att-line); }
		.einv-att__row:hover { background: var(--einv-att-hover, var(--einv-att-soft)); }
		.einv-att__row.is-placeholder { display: block; padding: 16px 20px; }
		.einv-att__inv { display: flex; align-items: center; gap: 6px; min-width: 0; }
		.einv-att__id { font-weight: 600; color: var(--einv-att-ink); font-variant-numeric: tabular-nums; white-space: nowrap; }
		.einv-att__id:hover, .einv-att__id:focus-visible { color: var(--einv-att-ink); text-decoration: underline; text-underline-offset: 3px; }
		.einv-att__tag { font-size: 10px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.05em; padding: 0 5px; line-height: 16px; border-radius: 4px; color: var(--text-muted); border: 1px solid var(--einv-att-line); white-space: nowrap; }
		.einv-att__customer { min-width: 0; color: var(--text-color); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
		.einv-att__cust-id { margin-left: 8px; color: var(--text-muted); font-variant-numeric: tabular-nums; }
		.einv-att__date { color: var(--text-muted); font-variant-numeric: tabular-nums; white-space: nowrap; }
		.einv-att__stage { display: inline-flex; align-items: center; gap: 6px; color: var(--text-color); white-space: nowrap; }
		.einv-att__stage::before { content: ""; flex: none; width: 7px; height: 7px; border-radius: 50%; background: var(--einv-stage); }
		.einv-att__amount { text-align: right; font-weight: 500; color: var(--einv-att-ink); font-variant-numeric: tabular-nums; white-space: nowrap; }
		.einv-att__empty, .einv-att__none { display: flex; flex-direction: column; gap: 4px; align-items: center; padding: 36px 16px; text-align: center; color: var(--text-muted); }
		.einv-att__empty b { color: var(--einv-att-ink); }
		[data-theme="dark"] .einv-att__count-text { color: #FDA29B !important; }
		[data-theme="dark"] .einv-att__fix { color: #FEC84B; background: rgba(247, 144, 9, 0.16); }
		@media (max-width: 767px) {
			.einv-att__row { grid-template-columns: minmax(0, 1fr) auto; gap: 2px 12px; padding: 10px 20px; }
			.einv-att__inv { grid-column: 1; }
			.einv-att__amount { grid-column: 2; grid-row: 1; }
			.einv-att__customer { grid-column: 1 / -1; }
			.einv-att__date { grid-column: 1; }
			.einv-att__stage { grid-column: 2; justify-self: end; }
			.einv-att__stats { gap: 20px; }
			.einv-att__stats dd { font-size: 18px; }
			.einv-att__split { flex-basis: 100%; }
			.einv-att__stages { justify-content: flex-start; }
		}
		@media (prefers-reduced-motion: reduce) {
			.einv-att__row, .einv-att__report-arrow { transition: none; }
			.einv-att__report:hover .einv-att__report-arrow { transform: none; }
		}

		/* filters */
		.einv-filters { display: grid; gap: 8px; grid-template-columns: repeat(4, minmax(0, 1fr)); margin-bottom: 14px; }
		.einv-filter--search { grid-column: span 2; }
		.einv-filter--actions { grid-column: -2 / -1; display: flex; justify-content: flex-end; align-items: center; }
		.einv-filter .frappe-control, .einv-filter .form-group { margin-bottom: 0; }
		.einv-filter--search input { padding-left: 30px; background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='14' height='14' fill='none' stroke='%238D99A6' stroke-width='2' viewBox='0 0 24 24'%3E%3Ccircle cx='11' cy='11' r='7'/%3E%3Cpath d='m20 20-3.5-3.5'/%3E%3C/svg%3E"); background-repeat: no-repeat; background-position: 10px center; }

		/* table */
		.einv-table-wrap { overflow-x: auto; border: 1px solid var(--einv-line); border-radius: 10px; }
		.einv-dash__list.is-loading .einv-table { opacity: .55; transition: opacity .15s; }
		.einv-table { width: 100%; border-collapse: collapse; font-size: var(--text-md); }
		.einv-table th {
			position: sticky; top: 0; z-index: 1; background: var(--subtle-accent, #f8f9fa);
			border-bottom: 1px solid var(--einv-line); padding: 0; text-align: left; white-space: nowrap;
		}
		.einv-sort {
			all: unset; box-sizing: border-box; width: 100%; cursor: pointer; padding: 10px 12px;
			font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.05em; color: var(--text-muted);
			display: inline-flex; gap: 6px; align-items: center;
		}
		.einv-sort:hover, .einv-sort.is-active { color: var(--text-color); }
		.einv-sort:focus-visible { outline: 2px solid var(--primary, #2490EF); outline-offset: -2px; }
		.einv-sort__icon { font-size: 11px; color: var(--primary, #2490EF); }
		th.is-num .einv-sort { justify-content: flex-end; }
		.einv-table td { padding: 10px 12px; border-bottom: 1px solid var(--einv-line); vertical-align: middle; }
		.einv-table tbody tr:last-child td { border-bottom: 0; }
		.einv-table tbody tr[data-name] { cursor: pointer; }
		.einv-table tbody tr[data-name]:hover td { background: var(--einv-soft); }
		.einv-table .is-num { text-align: right; font-variant-numeric: tabular-nums; }
		.einv-nowrap { white-space: nowrap; }
		.einv-inv { font-weight: 600; color: var(--text-color); }
		.einv-cust { max-width: 320px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
		.einv-cust__code { font-size: var(--text-xs); color: var(--text-muted); }
		.einv-tag {
			margin-left: 6px; font-size: 11px; padding: 1px 6px; border-radius: 4px; white-space: nowrap;
			background: var(--bg-blue, #eef6ff); color: var(--text-on-blue, #1b6cc1);
		}
		.einv-tag--muted { background: var(--einv-soft); color: var(--text-muted); }
		.einv-state td { text-align: center; color: var(--text-muted); padding: 36px 12px; cursor: default; }

		/* pager */
		.einv-pager { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin-top: 14px; }
		.einv-pager__info { font-size: var(--text-sm); color: var(--text-muted); font-variant-numeric: tabular-nums; }
		.einv-pager__controls { display: flex; gap: 6px; align-items: center; }
		.einv-pager__size { width: auto; height: 26px; padding-block: 0; }

		@media (max-width: 1199px) {
			.einv-section__grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
			.einv-dash__charts { grid-template-columns: repeat(2, minmax(0, 1fr)); }
			.einv-dash__charts > .einv-chart, .einv-dash__charts > .einv-chart--half { grid-column: span 1; }
			.einv-dash__charts > .einv-chart--trend { grid-column: 1 / -1; }
		}
		@media (max-width: 991px) {
			.einv-filters { grid-template-columns: repeat(2, minmax(0, 1fr)); }
		}
		@media (max-width: 767px) {
			.einv-dash__charts { grid-template-columns: minmax(0, 1fr); }
			.einv-help__item { grid-template-columns: minmax(0, 1fr); gap: 2px; }
			#page-e-invoice-dashboard .page-form .frappe-control[data-fieldname="einv_company"] { flex-basis: 100%; }
		}
		@media (max-width: 480px) {
			.einv-section__grid, .einv-filters { grid-template-columns: minmax(0, 1fr); }
			.einv-filter--search, .einv-filter--actions { grid-column: auto; }
		}
		@media (prefers-reduced-motion: reduce) {
			.einv-group, .einv-alert, .einv-alert__cta, .einv-alert__arrow, .einv-cust-bar, .einv-dash__list.is-loading .einv-table { transition: none; }
			a.einv-group:hover, .einv-alert:hover, .einv-alert:focus-visible, .einv-alert:hover .einv-alert__arrow { transform: none; }
			.einv-alert.is-in, .einv-alert__dot::after { animation: none; }
			.einv-skel { animation: none; }
		}
	</style>`).appendTo(document.head);
}

function einv_dash_ids_label(r) {
	const n = (r.items || []).length;
	if (r.subject === "customer") return n === 1 ? __("1 customer") : __("{0} customers", [n]);
	return n === 1 ? __("1 invoice") : __("{0} invoices", [n]);
}

// ---------------------------------------------------------------- reason drawer
// Right-side drawer listing the IDs behind one failure reason: customers when
// the fix is on the customer record, else the invoices. Shared by the E-Invoice
// Dashboard and the E-Invoice Sales Register (each file carries a copy; the
// first one loaded wins).
//   opts: { title, hint, detail, subject: "customer" | "invoice", items,
//           customer_action(id) -> { href } | { click }, footer: { label, href } }
//   items: customers [{ id, name, count }] / invoices [{ id, customer_name, posting_date }]
window.einv_open_reason_drawer =
	window.einv_open_reason_drawer ||
	function (opts) {
		einv_reason_drawer_styles();
		$(".einv-drawer-root").remove();
		const esc = frappe.utils.escape_html;
		const items = opts.items || [];
		const is_customer = opts.subject === "customer";
		const plural = (n, one, many) => (n === 1 ? __(one) : __(many, [format_number(n, null, 0)]));
		const eyebrow = is_customer
			? plural(items.length, "1 customer to fix", "{0} customers to fix")
			: plural(items.length, "1 invoice to fix", "{0} invoices to fix");
		const row_html = (item, i) => {
			if (is_customer) {
				const act = opts.customer_action ? opts.customer_action(item.id) : null;
				const label = plural(item.count || 0, "1 invoice", "{0} invoices");
				const action = !act
					? `<span class="einv-drawer__meta">${label}</span>`
					: act.href
					? `<a class="einv-drawer__open" href="${act.href}">${label} &rarr;</a>`
					: `<button type="button" class="einv-drawer__open" data-idx="${i}">${label} &rarr;</button>`;
				return `<li class="einv-drawer__row" data-search="${esc(`${item.id} ${item.name || ""}`.toLowerCase())}">
					<div class="einv-drawer__main">
						<a class="einv-drawer__id" href="/app/customer/${encodeURIComponent(item.id)}">${esc(item.id)}</a>
						<span class="einv-drawer__name">${esc(item.name || "")}</span>
					</div>
					${action}
				</li>`;
			}
			const date = item.posting_date ? frappe.datetime.str_to_user(item.posting_date) : "";
			return `<li class="einv-drawer__row" data-search="${esc(`${item.id} ${item.customer_name || ""} ${item.customer || ""}`.toLowerCase())}">
				<div class="einv-drawer__main">
					<a class="einv-drawer__id" href="/app/sales-invoice/${encodeURIComponent(item.id)}">${esc(item.id)}</a>
					<span class="einv-drawer__name">${esc(item.customer_name || item.customer || "")}</span>
				</div>
				<span class="einv-drawer__meta">${esc(date)}</span>
			</li>`;
		};
		const $root = $(`
			<div class="einv-drawer-root">
				<div class="einv-drawer__backdrop"></div>
				<aside class="einv-drawer" role="dialog" aria-modal="true" aria-labelledby="einv-drawer-title">
					<header class="einv-drawer__head">
						<div class="einv-drawer__heading">
							<div class="einv-drawer__eyebrow">${eyebrow}</div>
							<h3 class="einv-drawer__title" id="einv-drawer-title">${esc(opts.title || "")}</h3>
							${opts.hint ? `<p class="einv-drawer__hint">${esc(opts.hint)}</p>` : ""}
						</div>
						<button type="button" class="einv-drawer__close" aria-label="${__("Close")}">${frappe.utils.icon("close", "sm")}</button>
					</header>
					<div class="einv-drawer__tools">
						${items.length > 6 ? `<input type="search" class="form-control einv-drawer__search" placeholder="${__("Search ID or name")}" aria-label="${__("Search ID or name")}">` : `<span></span>`}
						<button type="button" class="btn btn-default btn-xs einv-drawer__copy">${is_customer ? __("Copy customer IDs") : __("Copy invoice IDs")}</button>
					</div>
					<ul class="einv-drawer__list">${items.map(row_html).join("")}</ul>
					<div class="einv-drawer__nomatch hide">${__("No ID matches the search.")}</div>
					${
						opts.detail || opts.footer
							? `<footer class="einv-drawer__foot">
						${opts.detail ? `<details class="einv-drawer__detail"><summary>${__("Full message")}</summary><p>${esc(opts.detail)}</p></details>` : ""}
						${opts.footer ? `<a class="einv-drawer__footlink" href="${opts.footer.href}">${esc(opts.footer.label)} &rarr;</a>` : ""}
					</footer>`
							: ""
					}
				</aside>
			</div>`);
		const opener = document.activeElement;
		const reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
		const close = () => {
			if (!$root.parent().length) return;
			$(document).off("keydown.einvdrawer");
			$root.removeClass("is-open");
			setTimeout(() => $root.remove(), reduce ? 0 : 220);
			if (opener && document.body.contains(opener)) opener.focus();
		};
		$root.on("click", ".einv-drawer__backdrop, .einv-drawer__close", close);
		// Opening a link leaves the page, so the drawer goes with it.
		$root.on("click", "a[href]", () => close());
		$root.on("click", "button.einv-drawer__open", function () {
			const act = opts.customer_action(items[+this.dataset.idx].id);
			close();
			act.click && act.click();
		});
		$root.on("click", ".einv-drawer__copy", () => {
			frappe.utils.copy_to_clipboard(items.map((i) => i.id).join("\n"));
		});
		$root.on("input", ".einv-drawer__search", function () {
			const q = this.value.trim().toLowerCase();
			let shown = 0;
			$root.find(".einv-drawer__row").each(function () {
				const hit = !q || this.dataset.search.includes(q);
				this.classList.toggle("hide", !hit);
				shown += hit ? 1 : 0;
			});
			$root.find(".einv-drawer__nomatch").toggleClass("hide", shown > 0);
		});
		$(document).on("keydown.einvdrawer", (e) => {
			if (e.key === "Escape") {
				e.stopPropagation();
				close();
			}
		});
		if (frappe.router && frappe.router.once) frappe.router.once("change", close);
		$root.appendTo(document.body);
		$root[0].offsetWidth; // start the slide-in from the closed state
		$root.addClass("is-open");
		$root.find(".einv-drawer__close").trigger("focus");
		return { close };
	};

function einv_reason_drawer_styles() {
	$("#einv-drawer-styles").remove(); // replace a copy left by an earlier version
	$(`<style id="einv-drawer-styles">
		.einv-drawer-root { position: fixed; inset: 0; z-index: 1060; }
		.einv-drawer__backdrop { position: absolute; inset: 0; background: rgba(15, 23, 42, 0.32); opacity: 0; transition: opacity 0.2s ease; }
		.einv-drawer {
			position: absolute; top: 0; right: 0; bottom: 0; width: min(440px, 100%);
			display: flex; flex-direction: column; background: var(--card-bg, #fff); color: var(--text-color);
			border-left: 1px solid var(--border-color); box-shadow: -12px 0 32px rgba(15, 23, 42, 0.16);
			transform: translateX(100%); transition: transform 0.22s ease;
		}
		.einv-drawer-root.is-open .einv-drawer__backdrop { opacity: 1; }
		.einv-drawer-root.is-open .einv-drawer { transform: none; }
		.einv-drawer__head { display: flex; gap: 12px; align-items: flex-start; justify-content: space-between; padding: 20px 20px 14px; border-bottom: 1px solid var(--border-color); }
		.einv-drawer__heading { min-width: 0; }
		.einv-drawer__eyebrow { font-size: var(--text-xs); font-weight: 600; letter-spacing: 0.04em; text-transform: uppercase; color: var(--text-muted); }
		.einv-drawer__title { margin: 4px 0 0; font-size: var(--text-lg); font-weight: 600; line-height: 1.35; color: var(--heading-color, var(--text-color)); text-wrap: balance; }
		.einv-drawer__hint { margin: 6px 0 0; font-size: var(--text-sm); line-height: 1.45; color: var(--text-muted); }
		.einv-drawer__close {
			flex: none; display: inline-flex; align-items: center; justify-content: center; width: 30px; height: 30px;
			border: 0; border-radius: 8px; background: var(--control-bg, #f3f3f3); color: var(--text-color); cursor: pointer;
		}
		.einv-drawer__close:hover { background: var(--border-color); }
		.einv-drawer__close:focus-visible, .einv-drawer__open:focus-visible { outline: 2px solid var(--primary, #2490ef); outline-offset: 2px; }
		.einv-drawer__tools { display: flex; gap: 8px; align-items: center; justify-content: space-between; padding: 12px 20px; }
		.einv-drawer__search { flex: 1; min-width: 0; height: 28px; font-size: var(--text-sm); }
		.einv-drawer__copy { flex: none; }
		.einv-drawer__list { list-style: none; margin: 0; padding: 0 12px 12px; overflow-y: auto; flex: 1; }
		.einv-drawer__row { display: flex; gap: 12px; align-items: center; justify-content: space-between; padding: 9px 8px; border-top: 1px solid var(--border-color); }
		.einv-drawer__row:first-child { border-top: 0; }
		.einv-drawer__main { display: grid; min-width: 0; gap: 1px; }
		.einv-drawer__id { font-size: var(--text-sm); font-weight: 600; color: var(--text-color); font-variant-numeric: tabular-nums; }
		.einv-drawer__id:hover { text-decoration: underline; text-underline-offset: 2px; }
		.einv-drawer__name { font-size: var(--text-xs); color: var(--text-muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
		.einv-drawer__meta { flex: none; font-size: var(--text-xs); color: var(--text-muted); font-variant-numeric: tabular-nums; }
		.einv-drawer__open {
			flex: none; border: 0; background: none; padding: 2px 0; cursor: pointer;
			font-size: var(--text-xs); font-weight: 600; color: var(--text-muted); white-space: nowrap;
		}
		.einv-drawer__open:hover { color: var(--text-color); text-decoration: none; }
		.einv-drawer__nomatch { padding: 8px 20px 16px; font-size: var(--text-sm); color: var(--text-muted); }
		.einv-drawer__foot { display: grid; gap: 10px; padding: 14px 20px 18px; border-top: 1px solid var(--border-color); }
		.einv-drawer__detail summary { cursor: pointer; font-size: var(--text-xs); font-weight: 600; color: var(--text-muted); }
		.einv-drawer__detail p { margin: 6px 0 0; font-size: var(--text-xs); line-height: 1.5; color: var(--text-muted); }
		.einv-drawer__footlink { font-size: var(--text-sm); font-weight: 600; color: var(--text-muted); }
		.einv-drawer__footlink:hover { color: var(--text-color); text-decoration: none; }
		[data-theme="dark"] .einv-drawer__backdrop { background: rgba(0, 0, 0, 0.5); }
		@media (prefers-reduced-motion: reduce) { .einv-drawer, .einv-drawer__backdrop { transition: none; } }
	</style>`).appendTo(document.head);
}

// E-Invoice Daily Reconciliation: status colours per column, and a right-side
// drawer listing the Sales Invoices behind any number (Newcom, 18 Dec 2026).

const EINV_RECON_METHOD =
	"einvoice_erpgulf.e_invoice.report.e_invoice_daily_reconciliation.e_invoice_daily_reconciliation.get_invoices";

// One colour per status column. "alert" columns are problems when above 0.
const EINV_RECON_COLUMNS = {
	submitted: { color: "--text-color", alert: false },
	sent: { color: "--blue-600", alert: false },
	reported: { color: "--green-600", alert: false },
	waiting: { color: "--yellow-600", alert: false },
	not_sent: { color: "--orange-600", alert: true },
	queued: { color: "--purple-600", alert: true },
	rejected: { color: "--red-600", alert: true },
	not_tried: { color: "--text-muted", alert: false },
	not_reported: { color: "--red-600", alert: true },
};

frappe.query_reports["E-Invoice Daily Reconciliation"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			reqd: 1,
			default: frappe.defaults.get_user_default("Company"),
		},
		{
			fieldname: "from_date",
			label: __("From Date"),
			fieldtype: "Date",
			reqd: 1,
			default: frappe.datetime.add_days(frappe.datetime.get_today(), -6),
		},
		{
			fieldname: "to_date",
			label: __("To Date"),
			fieldtype: "Date",
			reqd: 1,
			default: frappe.datetime.get_today(),
		},
		{
			fieldname: "only_gaps",
			label: __("Only Days with Gaps"),
			fieldtype: "Check",
		},
	],

	onload() {
		einv_recon_add_styles();
		// One delegated handler for every number link (also the Total row).
		$(document)
			.off("click.einv_recon")
			.on("click.einv_recon", ".einv-recon-link", function (e) {
				e.preventDefault();
				e.stopPropagation();
				const el = this.dataset;
				einv_recon_open_drawer({
					trigger: this,
					bucket: el.bucket,
					posting_date: el.date || "",
					is_return: el.return === undefined ? "" : el.return,
				});
			});
	},

	formatter(value, row, column, data, default_formatter) {
		const formatted = default_formatter(value, row, column, data);
		const conf = EINV_RECON_COLUMNS[column.fieldname];
		if (!conf || !data) return formatted;

		const count = cint(data[column.fieldname]);
		if (!count) {
			return `<span class="einv-recon-zero">${formatted}</span>`;
		}
		const is_total = !data.document_type;
		const attrs = is_total
			? ""
			: `data-date="${data.posting_date}" data-return="${cint(data.is_return)}"`;
		const cls = conf.alert ? "einv-recon-link einv-recon-alert" : "einv-recon-link";
		return `<a href="#" class="${cls}" style="color: var(${conf.color});"
			data-bucket="${column.fieldname}" ${attrs}
			title="${__("Show these invoices")}">${count}</a>`;
	},

	after_datatable_render(datatable) {
		// Colour the header and tint the column of every status count.
		const rules = [];
		(datatable.getColumns() || []).forEach((col) => {
			const fieldname = (col.docfield && col.docfield.fieldname) || col.id;
			const conf = EINV_RECON_COLUMNS[fieldname];
			if (!conf) return;
			const sel = `.einv-recon-report .dt-cell--col-${col.colIndex}`;
			rules.push(
				`${sel} { background-color: color-mix(in srgb, var(${conf.color}) 6%, transparent); }`,
				`${sel}.dt-cell--header { box-shadow: inset 0 3px 0 var(${conf.color}); }`,
				`${sel}.dt-cell--header .dt-cell__content { color: var(${conf.color}); font-weight: 600; }`,
				// Total row: same colour. Not clickable on purpose: it follows the
				// "Only Days with Gaps" filter and the table's own column filters.
				`.einv-recon-report .dt-footer .dt-cell--col-${col.colIndex} .dt-cell__content { color: var(${conf.color}); }`
			);
		});
		$(datatable.wrapper).closest(".report-wrapper").addClass("einv-recon-report");
		$("#einv-recon-columns").remove();
		$(`<style id="einv-recon-columns">${rules.join("\n")}</style>`).appendTo(document.head);
	},
};

// ---------------------------------------------------------------- drawer
const EINV_STATUS_PILL = {
	Success: ["blue", __("Sent")],
	Rejected: ["red", __("Rejected")],
	"Not Submitted": ["orange", __("Not Sent")],
	Queued: ["purple", __("Queued")],
	"": ["gray", __("Never Sent")],
};
const EINV_REPORTING_PILL = {
	reported: ["green", __("Reported to FTA")],
	rejected: ["red", __("Rejected")],
	failed: ["red", __("Failed")],
	pending: ["yellow", __("Waiting for FTA")],
};

function einv_recon_pill(color, text) {
	return `<span class="einv-pill einv-pill--${color}">${frappe.utils.escape_html(text)}</span>`;
}

function einv_recon_close_drawer() {
	const $d = $(".einv-drawer");
	if (!$d.length) return;
	$d.removeClass("is-open");
	$(".einv-drawer-backdrop").removeClass("is-open");
	$(document).off("keydown.einv_drawer");
	// Remove after the slide-out, then give focus back to the number that opened
	// the drawer. Done here, after the other Escape handlers, which blur focus.
	setTimeout(() => {
		$(".einv-drawer, .einv-drawer-backdrop").remove();
		const last = window.einv_recon_last_focus;
		window.einv_recon_last_focus = null;
		if (last && document.body.contains(last)) last.focus({ preventScroll: true });
	}, 200);
}

function einv_recon_open_drawer(args) {
	const filters = frappe.query_report.get_filter_values();
	window.einv_recon_last_focus = args.trigger || document.activeElement;
	$(".einv-drawer, .einv-drawer-backdrop").remove();

	const scope = args.posting_date
		? `${frappe.datetime.str_to_user(args.posting_date)} · ${
				cint(args.is_return) ? __("Credit Note") : __("Invoice")
		  }`
		: `${frappe.datetime.str_to_user(filters.from_date)} - ${frappe.datetime.str_to_user(
				filters.to_date
		  )} · ${__("All documents")}`;

	const $backdrop = $(`<div class="einv-drawer-backdrop"></div>`).appendTo(document.body);
	const $drawer = $(`
		<aside class="einv-drawer" role="dialog" aria-modal="true" aria-labelledby="einv-drawer-title">
			<header class="einv-drawer__head">
				<div>
					<h4 id="einv-drawer-title" class="einv-drawer__title">${__("Loading...")}</h4>
					<div class="einv-drawer__scope">${frappe.utils.escape_html(scope)}</div>
				</div>
				<button class="btn btn-default btn-sm einv-drawer__close" aria-label="${__("Close")}">
					${frappe.utils.icon("close", "sm")}
				</button>
			</header>
			<div class="einv-drawer__body"><div class="einv-drawer__state">${__("Loading invoices...")}</div></div>
			<footer class="einv-drawer__foot"></footer>
		</aside>`).appendTo(document.body);

	requestAnimationFrame(() => {
		$backdrop.addClass("is-open");
		$drawer.addClass("is-open");
		$drawer.find(".einv-drawer__close").trigger("focus");
	});
	$backdrop.on("click", einv_recon_close_drawer);
	$drawer.find(".einv-drawer__close").on("click", einv_recon_close_drawer);
	$(document)
		.off("keydown.einv_drawer")
		.on("keydown.einv_drawer", (e) => {
			if (e.key === "Escape") einv_recon_close_drawer();
		});

	frappe.call({
		method: EINV_RECON_METHOD,
		args: {
			company: filters.company,
			from_date: filters.from_date,
			to_date: filters.to_date,
			bucket: args.bucket,
			posting_date: args.posting_date,
			is_return: args.is_return,
		},
		callback(r) {
			einv_recon_render_drawer($drawer, r.message || {});
		},
		error() {
			$drawer.find(".einv-drawer__title").text(__("Could not load"));
			$drawer
				.find(".einv-drawer__body")
				.html(`<div class="einv-drawer__state">${__("The invoices could not be loaded. Close and try again.")}</div>`);
		},
	});
}

function einv_recon_render_drawer($drawer, res) {
	const invoices = res.invoices || [];
	$drawer
		.find(".einv-drawer__title")
		.text(`${res.label || ""} · ${res.total || 0} ${__("invoice(s)")}`);

	if (!invoices.length) {
		$drawer.find(".einv-drawer__body").html(`<div class="einv-drawer__state">${__("No invoices.")}</div>`);
		return;
	}

	const esc = frappe.utils.escape_html;
	const items = invoices.map((inv) => {
		const status = EINV_STATUS_PILL[inv.einvoice_status] || ["gray", inv.einvoice_status];
		const reporting = inv.reporting_status
			? EINV_REPORTING_PILL[inv.reporting_status] || ["yellow", inv.reporting_status]
			: null;
		const details = [];
		if (inv.return_against) details.push(`${__("Against")} ${esc(inv.return_against)}`);
		if (inv.attempts) details.push(`${__("Attempts")}: ${inv.attempts}`);
		if (inv.next_retry) details.push(`${__("Next retry")}: ${frappe.datetime.str_to_user(inv.next_retry)}`);
		if (inv.document_id) details.push(`${__("Document ID")}: ${esc(inv.document_id)}`);
		return `
			<li class="einv-inv">
				<div class="einv-inv__top">
					<a href="/app/sales-invoice/${encodeURIComponent(inv.name)}" target="_blank" rel="noopener"
						class="einv-inv__name">${esc(inv.name)}</a>
					<span class="einv-inv__type">${esc(inv.document_type)}</span>
					<span class="einv-inv__amount">${format_currency(inv.grand_total, inv.currency)}</span>
				</div>
				<div class="einv-inv__customer">${esc(inv.customer_name || inv.customer)}
					<span class="einv-inv__muted">· ${esc(inv.customer)} · ${frappe.datetime.str_to_user(inv.posting_date)}</span>
				</div>
				<div class="einv-inv__pills">
					${einv_recon_pill(status[0], status[1])}
					${reporting ? einv_recon_pill(reporting[0], reporting[1]) : ""}
				</div>
				${details.length ? `<div class="einv-inv__muted">${details.join(" · ")}</div>` : ""}
				${inv.note ? `<div class="einv-inv__note">${esc(inv.note)}</div>` : ""}
			</li>`;
	});
	let more = "";
	if (res.total > res.shown) {
		more = `<div class="einv-drawer__state">${__("Showing the latest {0} of {1}.", [res.shown, res.total])}</div>`;
	}
	$drawer.find(".einv-drawer__body").html(`<ul class="einv-inv-list">${items.join("")}</ul>${more}`);

	const names = invoices.map((i) => i.name);
	const $open = $(`<button class="btn btn-default btn-sm">${__("Open as Sales Invoice list")}</button>`);
	$open.on("click", () => {
		einv_recon_close_drawer();
		frappe.route_options = { name: ["in", names] };
		frappe.set_route("List", "Sales Invoice");
	});
	$drawer.find(".einv-drawer__foot").empty().append($open);
}

function einv_recon_add_styles() {
	if (document.getElementById("einv-recon-style")) return;
	$(`<style id="einv-recon-style">
		.einv-recon-link { font-weight: 600; text-decoration: none; cursor: pointer; }
		.einv-recon-link:hover, .einv-recon-link:focus-visible { text-decoration: underline; }
		.einv-recon-zero { color: var(--text-muted); }
		.einv-drawer-backdrop { position: fixed; inset: 0; background: rgba(0,0,0,.25); opacity: 0;
			transition: opacity .2s ease; z-index: 1040; }
		.einv-drawer-backdrop.is-open { opacity: 1; }
		.einv-drawer { position: fixed; top: 0; right: 0; height: 100%; width: min(620px, 100vw);
			background: var(--card-bg, var(--bg-color)); color: var(--text-color);
			box-shadow: -8px 0 24px rgba(0,0,0,.15); z-index: 1041; display: flex; flex-direction: column;
			transform: translateX(100%); transition: transform .2s ease; }
		.einv-drawer.is-open { transform: translateX(0); }
		.einv-drawer__head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px;
			padding: 16px 20px; border-bottom: 1px solid var(--border-color); }
		.einv-drawer__title { margin: 0; font-size: var(--text-lg); font-weight: 600; }
		.einv-drawer__scope { color: var(--text-muted); font-size: var(--text-sm); margin-top: 2px; }
		.einv-drawer__body { flex: 1; overflow-y: auto; padding: 4px 20px 16px; }
		.einv-drawer__foot { padding: 12px 20px; border-top: 1px solid var(--border-color); display: flex; justify-content: flex-end; }
		.einv-drawer__foot:empty { display: none; }
		.einv-drawer__state { color: var(--text-muted); padding: 24px 0; text-align: center; }
		.einv-inv-list { list-style: none; margin: 0; padding: 0; }
		.einv-inv { padding: 12px 0; border-bottom: 1px solid var(--border-color); display: grid; gap: 4px; }
		.einv-inv__top { display: flex; align-items: baseline; gap: 8px; }
		.einv-inv__name { font-weight: 600; }
		.einv-inv__type { color: var(--text-muted); font-size: var(--text-sm); }
		.einv-inv__amount { margin-left: auto; font-variant-numeric: tabular-nums; font-weight: 600; }
		.einv-inv__customer { font-size: var(--text-md); }
		.einv-inv__muted { color: var(--text-muted); font-size: var(--text-sm); }
		.einv-inv__pills { display: flex; gap: 6px; flex-wrap: wrap; }
		.einv-inv__note { font-size: var(--text-sm); background: var(--subtle-fg, var(--control-bg));
			border-radius: var(--border-radius-sm, 4px); padding: 6px 8px; }
		.einv-pill { display: inline-block; font-size: var(--text-xs); font-weight: 600; padding: 2px 8px; border-radius: 999px; }
		.einv-pill--blue { color: var(--blue-700); background: var(--blue-100); }
		.einv-pill--green { color: var(--green-700); background: var(--green-100); }
		.einv-pill--orange { color: var(--orange-700); background: var(--orange-100); }
		.einv-pill--purple { color: var(--purple-700); background: var(--purple-100); }
		.einv-pill--red { color: var(--red-700); background: var(--red-100); }
		.einv-pill--yellow { color: var(--yellow-700); background: var(--yellow-100); }
		.einv-pill--gray { color: var(--text-muted); background: var(--subtle-fg); }
		@media (prefers-reduced-motion: reduce) { .einv-drawer, .einv-drawer-backdrop { transition: none; } }
	</style>`).appendTo(document.head);
}

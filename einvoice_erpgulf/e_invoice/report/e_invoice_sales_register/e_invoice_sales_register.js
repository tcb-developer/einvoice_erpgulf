// E-Invoice Sales Register: one row per Sales Invoice with its e-invoice stage,
// provider and FTA status, amounts and the reason when it was not accepted.
// The E-Invoice Dashboard cards open this report with their Company, dates and status.

const EINV_REGISTER_STAGE_COLOR = {
	Reported: "green",
	"Waiting for FTA": "blue",
	Rejected: "red",
	Failed: "red",
	Queued: "purple",
	"Not Submitted": "orange",
	Cancelled: "gray",
	Draft: "gray",
};

frappe.query_reports["E-Invoice Sales Register"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
		},
		{
			fieldname: "from_date",
			label: __("From Date"),
			fieldtype: "Date",
			default: frappe.datetime.add_days(frappe.datetime.get_today(), -29),
		},
		{
			fieldname: "to_date",
			label: __("To Date"),
			fieldtype: "Date",
			default: frappe.datetime.get_today(),
		},
		{
			fieldname: "status",
			label: __("Status"),
			fieldtype: "Select",
			options: [
				{ value: "", label: __("All Documents") },
				{ value: "submitted", label: __("All Submitted") },
				{ value: "reported", label: __("Reported") },
				{ value: "success", label: __("Success From ASP") },
				{ value: "waiting", label: __("Waiting for FTA") },
				{ value: "rejected", label: __("Rejected") },
				{ value: "failed", label: __("Failed") },
				{ value: "queued", label: __("Queued") },
				{ value: "not_submitted", label: __("Not Submitted") },
				{ value: "needs_attention", label: __("Needs Attention") },
				{ value: "cancelled", label: __("Cancelled") },
				{ value: "draft", label: __("Draft") },
			],
			default: "submitted",
		},
		{
			fieldname: "document_type",
			label: __("Document Type"),
			fieldtype: "Select",
			options: [
				{ value: "", label: __("Invoices and Credit Notes") },
				{ value: "Invoice", label: __("Invoice") },
				{ value: "Credit Note", label: __("Credit Note") },
			],
		},
		{
			fieldname: "customer",
			label: __("Customer"),
			fieldtype: "Link",
			options: "Customer",
		},
		{
			fieldname: "transaction_type_code",
			label: __("Transaction Type Code"),
			fieldtype: "Data",
		},
		{
			fieldname: "only_attention",
			label: __("Only Needs Attention"),
			fieldtype: "Check",
		},
		{
			fieldname: "from_start_date",
			label: __("From E-Invoice Starting Date"),
			fieldtype: "Check",
			description: __("Invoices from the E-Invoice Starting Date, plus older invoices sent for e-invoicing"),
		},
		{
			fieldname: "group_by_customer",
			label: __("Group by Customer"),
			fieldtype: "Check",
			default: 1,
		},
	],

	// Group by Customer: customer rows start collapsed; expand one to see its invoices.
	initial_depth: 0,

	formatter(value, row, column, data, default_formatter) {
		if (data && data.is_group) return einv_register_group_cell(value, column, data, default_formatter, row);
		const formatted = default_formatter(value, row, column, data);
		if (!data) return formatted;
		if (column.fieldname === "stage" && value) {
			const color = EINV_REGISTER_STAGE_COLOR[value] || "gray";
			return `<span class="indicator-pill ${color}">${frappe.utils.escape_html(__(value))}</span>`;
		}
		if (column.fieldname === "reason" && value) {
			const text = frappe.utils.escape_html(value);
			return `<span class="text-danger" title="${text}">${text}</span>`;
		}
		return formatted;
	},

	onload(report) {
		report.page.add_inner_button(__("E-Invoice Dashboard"), () => frappe.set_route("e-invoice-dashboard"));
		einv_register_add_styles();
		report.page.wrapper.addClass("einv-register-page");
		// Drop the panels when the report reloads; they are drawn again from the new rows.
		// The desk replaces the chart on each reload without stopping the old
		// one, whose resize watcher then fails on the emptied box. Stop it, and
		// draw each chart in its own inner box: a replaced chart's box is then
		// detached, and the chart library skips redrawing a detached box.
		const drop_chart = () => {
			if (report.chart && report.chart.destroy) report.chart.destroy();
			report.chart = null;
		};
		const refresh = report.refresh.bind(report);
		report.refresh = (...args) => {
			report.page.main.find(".einv-reg-insights").remove();
			drop_chart();
			return refresh(...args);
		};
		report.render_chart = (options) => {
			drop_chart();
			report.$chart.empty().show();
			report.chart = new frappe.Chart($("<div>").appendTo(report.$chart)[0], options);
		};
		report.page.main.on("click", ".einv-reg-cust", (e) => {
			const customer = $(e.currentTarget).attr("data-customer");
			report.set_filter_value({ customer, only_attention: 1 });
		});
	},

	after_datatable_render() {
		einv_register_render_insights(frappe.query_report);
	},
};

// Top Failing Customers and Top Failure Reasons, counted from the rows already
// loaded (rows that need attention carry a reason), so no extra server call.
function einv_register_render_insights(report) {
	report.page.main.find(".einv-reg-insights").remove();
	const rows = (report.data || []).filter((row) => row && row.reason);
	if (!rows.length) return;
	const esc = frappe.utils.escape_html;
	const top = (key_of, limit) => {
		const totals = {};
		rows.forEach((row) => {
			const key = key_of(row);
			totals[key] = totals[key] || { key, row, count: 0 };
			totals[key].count += 1;
		});
		return Object.values(totals).sort((a, b) => b.count - a.count || String(a.key).localeCompare(String(b.key))).slice(0, limit);
	};
	const customers = top((row) => row.customer, 6);
	const reasons = einv_register_reason_groups(rows).slice(0, 6);
	const max = Math.max(...customers.map((c) => c.count));
	const $panel = $(`
		<div class="einv-reg-insights">
			<section class="einv-reg-panel">
				<div class="einv-reg-panel__title">${__("Top Failing Customers")}</div>
				<div class="einv-reg-panel__sub">${__("Click a customer to see only their problem invoices")}</div>
				<ul class="einv-reg-list">${customers.map((c) => `
					<li><button type="button" class="einv-reg-cust" data-customer="${esc(c.key || "")}">
						<span class="einv-reg-cust__name">${esc(c.row.customer_name || c.key)}</span>
						<span class="einv-reg-count">${format_number(c.count, null, 0)}</span>
						<span class="einv-reg-track"><span class="einv-reg-fill" style="width: ${Math.max(4, (c.count * 100) / max)}%"></span></span>
					</button></li>`).join("")}</ul>
			</section>
			<section class="einv-reg-panel">
				<div class="einv-reg-panel__title">${__("Top Failure Reasons")}</div>
				<div class="einv-reg-panel__sub">${__("{0} invoices need attention in this result", [format_number(rows.length, null, 0)])}</div>
				<ul class="einv-reg-list">${reasons.map((r, i) => `
					<li class="einv-reg-reason">
						<span class="einv-reg-count einv-reg-count--chip">${format_number(r.count, null, 0)}</span>
						<span class="einv-reg-reason__body">
							<span class="einv-reg-reason__text">${esc(r.title)}</span>
							${r.hint ? `<span class="einv-reg-reason__hint">${esc(r.hint)}</span>` : ""}
						</span>
						<button type="button" class="btn btn-default btn-xs einv-ids-btn einv-reg-ids" data-idx="${i}" aria-haspopup="dialog">${esc(einv_register_ids_label(r))}${frappe.utils.icon("right", "xs")}</button>
					</li>`).join("")}</ul>
			</section>
		</div>`);
	$panel.on("click", ".einv-reg-ids", function () {
		const r = reasons[+this.dataset.idx];
		einv_open_reason_drawer({
			title: r.title,
			hint: r.hint,
			detail: r.detail,
			subject: r.subject,
			items: r.items,
			customer_action: (customer) => ({
				click: () => report.set_filter_value({ customer, only_attention: 1 }),
			}),
		});
	});
	const $chart = report.$chart;
	if ($chart && $chart.length) $panel.insertBefore($chart);
	else $panel.insertBefore(report.$report);
}

// Rows needing attention grouped by reason, largest first, with the IDs the
// reason drawer lists: customers when the fix is on the customer record, else
// the invoices.
function einv_register_reason_groups(rows) {
	const groups = {};
	rows.forEach((row) => {
		const title = row.reason_type || row.reason;
		const g = (groups[title] = groups[title] || {
			title,
			hint: row.reason_hint || "",
			subject: row.reason_for === "customer" ? "customer" : "invoice",
			detail: row.reason,
			count: 0,
			invoices: [],
			customers: {},
		});
		g.count += 1;
		g.invoices.push({ id: row.name, customer: row.customer, customer_name: row.customer_name, posting_date: row.posting_date });
		const c = (g.customers[row.customer] = g.customers[row.customer] || { id: row.customer, name: row.customer_name, count: 0 });
		c.count += 1;
	});
	return Object.values(groups)
		.map((g) => {
			const customers = Object.values(g.customers).sort((a, b) => b.count - a.count || String(a.name || "").localeCompare(String(b.name || "")));
			return { ...g, items: g.subject === "customer" ? customers : g.invoices };
		})
		.sort((a, b) => b.count - a.count || a.title.localeCompare(b.title));
}

function einv_register_ids_label(r) {
	const n = r.items.length;
	if (r.subject === "customer") return n === 1 ? __("1 customer") : __("{0} customers", [n]);
	return n === 1 ? __("1 invoice") : __("{0} invoices", [n]);
}

// Cells of a customer row (Group by Customer): the name in bold, the invoice
// count in the Invoice column, how many need attention in the Stage column.
function einv_register_group_cell(value, column, data, default_formatter, row) {
	const esc = frappe.utils.escape_html;
	const n = (v) => format_number(v || 0, null, 0);
	switch (column.fieldname) {
		case "customer_name":
			return `<span class="einv-reg-group">${esc(value || "")}</span>`;
		case "name":
			return `<span class="text-muted">${data.invoice_count === 1 ? __("1 invoice") : __("{0} invoices", [n(data.invoice_count)])}</span>`;
		case "stage":
			return data.attention_count
				? `<span class="indicator-pill red">${__("{0} need attention", [n(data.attention_count)])}</span>`
				: "";
		case "customer":
		case "tax_id":
		case "company":
		case "net_total":
		case "vat_amount":
		case "grand_total":
		case "base_grand_total":
			return value === null || value === undefined ? "" : `<b>${default_formatter(value, row, column, data)}</b>`;
		default:
			return "";
	}
}

function einv_register_add_styles() {
	$("#einv-register-styles").remove(); // replace a copy left by an earlier version
	$(`<style id="einv-register-styles">
		.einv-reg-insights { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; margin: 0 1rem 1rem; }
		.einv-reg-group { font-weight: 600; color: var(--heading-color, var(--text-color)); }
		.einv-register-page .chart-wrapper { margin: 0 1rem 1rem; padding: 16px 12px 4px; border: 1px solid var(--border-color); border-radius: 12px; background: var(--card-bg, #fff); }
		.einv-reg-panel { min-width: 0; padding: 16px 18px; border: 1px solid var(--border-color); border-radius: 12px; background: var(--card-bg, #fff); }
		.einv-reg-panel__title { font-weight: 600; color: var(--heading-color, var(--text-color)); }
		.einv-reg-panel__sub { font-size: var(--text-xs); color: var(--text-muted); margin: 2px 0 10px; }
		.einv-reg-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 2px; }
		.einv-reg-cust {
			all: unset; box-sizing: border-box; width: 100%; cursor: pointer; padding: 7px 8px; border-radius: 8px;
			display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 5px 12px; align-items: baseline;
		}
		.einv-reg-cust:hover { background: var(--subtle-fg, #f4f5f7); }
		.einv-reg-cust:focus-visible { outline: 2px solid var(--primary, #2490EF); }
		.einv-reg-cust__name { font-size: var(--text-sm); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
		.einv-reg-count { font-size: var(--text-sm); font-weight: 600; color: #D92D20; font-variant-numeric: tabular-nums; }
		.einv-reg-count--chip { display: inline-flex; justify-content: center; min-width: 32px; padding: 2px 6px; border-radius: 8px; background: rgba(226, 76, 76, 0.1); color: #B42318; }
		.einv-reg-track { grid-column: 1 / -1; height: 4px; border-radius: 2px; background: var(--subtle-fg, #f4f5f7); overflow: hidden; }
		.einv-reg-fill { display: block; height: 100%; border-radius: 2px; background: linear-gradient(90deg, #F97066, #D92D20); }
		.einv-reg-reason { display: grid; grid-template-columns: 40px minmax(0, 1fr) auto; gap: 12px; align-items: center; padding: 9px 2px; border-top: 1px solid var(--border-color); }
		.einv-reg-reason:first-child { border-top: 0; }
		.einv-reg-reason__body { display: grid; gap: 2px; min-width: 0; }
		.einv-reg-reason__text { font-size: var(--text-sm); font-weight: 500; line-height: 1.35; }
		.einv-reg-reason__hint { font-size: var(--text-xs); line-height: 1.4; color: var(--text-muted); }
		.einv-ids-btn { display: inline-flex; align-items: center; gap: 4px; padding-inline: 10px 6px; font-weight: 500; white-space: nowrap; }
		.einv-ids-btn .icon { margin: 0; stroke: currentColor; }
		[data-theme="dark"] .einv-reg-count--chip { color: #FDA29B; }
		@media (max-width: 767px) { .einv-reg-insights { grid-template-columns: minmax(0, 1fr); } }
	</style>`).appendTo(document.head);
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

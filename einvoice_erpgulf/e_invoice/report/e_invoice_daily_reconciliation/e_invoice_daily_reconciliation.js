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
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		const alert = ["not_sent", "queued", "rejected", "not_reported"];
		if (data && alert.includes(column.fieldname) && data[column.fieldname] > 0) {
			value = `<span style="color:var(--red-600);font-weight:600;">${value}</span>`;
		}
		return value;
	},
};

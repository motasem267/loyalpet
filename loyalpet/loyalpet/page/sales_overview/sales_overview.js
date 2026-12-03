frappe.pages["sales-overview"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("تقرير المبيعات"),
		single_column: true,
	});

	new loyalpet.SalesOverview(page);
};

frappe.provide("loyalpet");

loyalpet.SalesOverview = class SalesOverview {
	constructor(page) {
		this.page = page;
		this.page.main.css("direction", "rtl");
		this.make();
		this.refresh();
	}

	make() {
		const today = frappe.datetime.get_today();
		const month_start = today.slice(0, 8) + "01";

		this.from_date_field = this.page.add_field({
			fieldtype: "Date",
			fieldname: "from_date",
			label: __("من تاريخ"),
			default: month_start,
			change: () => this.refresh(),
		});

		this.to_date_field = this.page.add_field({
			fieldtype: "Date",
			fieldname: "to_date",
			label: __("الى تاريخ"),
			default: frappe.datetime.get_today(),
			change: () => this.refresh(),
		});

		this.body = $('<div style="margin-top: 20px;"></div>').appendTo(this.page.main);
	}

	refresh() {
		const from_date = this.from_date_field.get_value();
		const to_date = this.to_date_field.get_value();
		if (!from_date || !to_date) return;

		frappe.call({
			method: "loyalpet.api.sales_overview.get_sales_overview",
			args: { from_date, to_date },
			freeze: true,
			callback: (r) => {
				if (r.message) this.render(r.message);
			},
		});
	}

	render(data) {
		const { invoices, totals } = data;
		const money = (v) => format_currency(v);
		const pct = (v) => `${flt(v, 1)}%`;

		const summary_html = `
			<div class="row" style="margin-bottom: 20px;">
				${this.summary_card(__("إجمالي المبيعات"), money(totals.total_sales), "blue")}
				${this.summary_card(__("رأس المال"), money(totals.total_cost), "orange")}
				${this.summary_card(__("المكسب"), money(totals.total_profit), "green")}
				${this.summary_card(__("نسبة المكسب"), pct(totals.total_profit_percent), "green")}
			</div>
		`;

		const rows_html = invoices.length
			? invoices
					.map(
						(inv) => `
				<tr>
					<td><a href="/app/sales-invoice/${inv.name}">${inv.name}</a></td>
					<td>${inv.customer || ""}</td>
					<td>${frappe.datetime.str_to_user(inv.posting_date)}</td>
					<td>${money(inv.grand_total)}</td>
					<td>${money(inv.cost_amount)}</td>
					<td style="color: ${inv.profit >= 0 ? "green" : "red"};">${money(inv.profit)}</td>
					<td>${pct(inv.profit_percent)}</td>
				</tr>
			`
					)
					.join("")
			: `<tr><td colspan="7" class="text-muted text-center">${__("مافيش فواتير مبيعات في هذه الفترة")}</td></tr>`;

		this.body.html(`
			${summary_html}
			<table class="table table-bordered">
				<thead>
					<tr>
						<th>${__("رقم الفاتورة")}</th>
						<th>${__("العميل")}</th>
						<th>${__("التاريخ")}</th>
						<th>${__("المبيعات")}</th>
						<th>${__("رأس المال")}</th>
						<th>${__("المكسب")}</th>
						<th>${__("نسبة المكسب")}</th>
					</tr>
				</thead>
				<tbody>${rows_html}</tbody>
			</table>
		`);
	}

	summary_card(label, value, color) {
		return `
			<div class="col-sm-3">
				<div class="widget-box" style="border: 1px solid var(--border-color); border-radius: 8px; padding: 15px; text-align: center;">
					<div class="text-muted small">${label}</div>
					<div style="font-size: 18px; font-weight: 600; color: var(--${color}-600, inherit);">${value}</div>
				</div>
			</div>
		`;
	}
};

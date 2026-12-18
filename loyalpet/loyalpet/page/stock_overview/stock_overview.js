frappe.pages["stock-overview"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("تقرير المخزون"),
		single_column: true,
	});

	new loyalpet.StockOverview(page);
};

frappe.provide("loyalpet");

loyalpet.StockOverview = class StockOverview {
	constructor(page) {
		this.page = page;
		this.page.main.css("direction", "rtl");
		this.make();
		this.refresh();
	}

	make() {
		this.search_field = this.page.add_field({
			fieldtype: "Data",
			fieldname: "search",
			label: __("بحث"),
			change: () => this.apply_search(),
		});

		this.page.set_secondary_action(__("تحديث"), () => this.refresh(), "refresh");

		this.body = $('<div style="margin-top: 20px;"></div>').appendTo(this.page.main);
		this.body.html(`<div class="text-muted text-center" style="padding: 40px;">${__("جاري التحميل...")}</div>`);
	}

	refresh() {
		frappe.call({
			method: "loyalpet.api.stock_overview.get_stock_overview",
			freeze: true,
			callback: (r) => {
				this.rows = r.message || [];
				this.render();
			},
		});
	}

	apply_search() {
		const term = (this.search_field.get_value() || "").toLowerCase();
		this.body.find("tbody tr").each(function () {
			const text = $(this).text().toLowerCase();
			$(this).toggle(text.indexOf(term) !== -1);
		});
	}

	render() {
		const rows_html = this.rows.length
			? this.rows
					.map((row) => {
						const remaining_color = row.remaining_qty < 0 ? "red" : "inherit";
						return `
				<tr>
					<td>${row.item_name} <span class="text-muted small">(${row.item_code})</span></td>
					<td>${row.purchased_qty} ${row.stock_uom}</td>
					<td>${row.sold_qty} ${row.stock_uom}</td>
					<td>${row.adjusted_qty} ${row.stock_uom}</td>
					<td style="color: ${remaining_color}; font-weight: 600;">${row.remaining_qty} ${row.stock_uom}</td>
				</tr>
			`;
					})
					.join("")
			: `<tr><td colspan="5" class="text-muted text-center">${__("مافيش أصناف مخزنية")}</td></tr>`;

		this.body.html(`
			<table class="table table-bordered">
				<thead>
					<tr>
						<th>${__("المنتج")}</th>
						<th>${__("كمية الشراء")}</th>
						<th>${__("كمية البيع")}</th>
						<th>${__("رصيد افتتاحي وتعديلات")}</th>
						<th>${__("المتبقي")}</th>
					</tr>
				</thead>
				<tbody>${rows_html}</tbody>
			</table>
		`);
	}
};

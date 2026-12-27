frappe.pages["stock-overview"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("تقرير المخزون"),
		single_column: true,
	});

	new loyalpet.StockOverview(page);
};

frappe.provide("loyalpet");

const SO_EPS = 1e-9;

const SO_COLUMNS = [
	{ key: "item_name", label: "المنتج", text: true },
	{ key: "purchased_qty", label: "كمية الشراء" },
	{ key: "sold_qty", label: "كمية البيع" },
	{ key: "adjusted_qty", label: "رصيد افتتاحي وتعديلات" },
	{ key: "remaining_qty", label: "المتبقي" },
];

const SO_STATES = {
	negative: { label: "بالسالب", color: "red" },
	zero: { label: "خلصت", color: "gray" },
	low: { label: "قارب على النفاد", color: "orange" },
	dead: { label: "راكد", color: "blue" },
	ok: { label: "متوفر", color: "green" },
};

const SO_STYLE = `
<style>
	.so-wrap { direction: rtl; margin-top: 16px; }
	.so-card { background: var(--card-bg); border: 1px solid var(--border-color); border-radius: 12px; padding: 16px 18px; }
	.so-bar { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 12px; }
	.so-filters { display: flex; gap: 6px; flex-wrap: wrap; }
	.so-filters .btn { border-radius: 999px; }
	.so-filters .so-count { opacity: .7; margin-inline-start: 4px; }
	.so-hint { color: var(--text-muted); font-size: 12px; }
	.so-table-wrap { overflow-x: auto; }
	.so-table { width: 100%; margin: 0; }
	.so-table th { color: var(--text-muted); font-weight: 600; font-size: 12px; white-space: nowrap; cursor: pointer; user-select: none; }
	.so-table th:hover { color: var(--text-color); }
	.so-table th .so-arrow { margin-inline-start: 4px; font-size: 10px; }
	.so-table td, .so-table th { padding: 10px 8px !important; vertical-align: middle !important; border-color: var(--border-color) !important; }
	.so-table .so-num { text-align: left; white-space: nowrap; font-variant-numeric: tabular-nums; }
	.so-table .so-code { color: var(--text-muted); font-size: 12px; }
	.so-red { color: var(--red-600); font-weight: 700; }
	.so-empty { color: var(--text-muted); text-align: center; padding: 28px 0 !important; }
</style>`;

loyalpet.StockOverview = class StockOverview {
	constructor(page) {
		this.page = page;
		this.rows = [];
		this.filter = "all";
		this.uom = "all";
		this.sort = { key: "item_name", dir: "asc" };
		this.make();
		this.refresh();
	}

	make() {
		this.search_field = this.page.add_field({
			fieldtype: "Data",
			fieldname: "search",
			label: __("بحث"),
			change: () => this.render(),
		});
		this.threshold_field = this.page.add_field({
			fieldtype: "Float",
			fieldname: "threshold",
			label: __("حد النفاد"),
			default: 5,
			description: __("للمنتجات اللي ما عندهاش حد إعادة طلب"),
			change: () => this.render(),
		});
		this.page.set_secondary_action(__("تحديث"), () => this.refresh(), "refresh");

		$(SO_STYLE).appendTo(this.page.main);
		this.body = $('<div class="so-wrap"></div>').appendTo(this.page.main);
		this.body.html(`<div class="so-card so-empty">${__("جاري التحميل...")}</div>`);

		this.body.on("click", ".so-filters .btn[data-filter]", (e) => {
			this.filter = $(e.currentTarget).attr("data-filter");
			this.render();
		});
		this.body.on("click", ".so-filters .btn[data-uom]", (e) => {
			this.uom = $(e.currentTarget).attr("data-uom");
			this.render();
		});
		this.body.on("click", ".so-table th[data-sort]", (e) => {
			const key = $(e.currentTarget).attr("data-sort");
			this.sort = {
				key,
				dir: this.sort.key === key && this.sort.dir === "asc" ? "desc" : "asc",
			};
			this.render();
		});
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

	state_of(row) {
		const qty = flt(row.remaining_qty);
		if (qty < -SO_EPS) return "negative";
		if (Math.abs(qty) <= SO_EPS) return "zero";
		const limit = flt(row.reorder_level) > 0 ? flt(row.reorder_level) : flt(this.threshold_field.get_value());
		if (qty <= limit + SO_EPS) return "low";
		if (flt(row.sold_qty) <= SO_EPS) return "dead";
		return "ok";
	}

	filters() {
		return [
			{ key: "all", label: "الكل", match: () => true },
			{ key: "available", label: "متوفر", match: (r) => flt(r.remaining_qty) > SO_EPS },
			{ key: "low", label: "قارب على النفاد", match: (r) => r.state === "low" },
			// راكد: عندك منه وما تباعش منه حتى حبة (حتى لو كميته قليلة)
			{ key: "dead", label: "راكد", match: (r) => flt(r.remaining_qty) > SO_EPS && flt(r.sold_qty) <= SO_EPS },
			{ key: "zero", label: "بصفر", match: (r) => r.state === "zero" },
			{ key: "negative", label: "بالسالب", match: (r) => r.state === "negative" },
		];
	}

	render() {
		const esc = frappe.utils.escape_html;
		const term = (this.search_field.get_value() || "").trim().toLowerCase();
		const searched = this.rows
			.map((r) => Object.assign(r, { state: this.state_of(r) }))
			.filter((r) => !term || `${r.item_name} ${r.item_code}`.toLowerCase().includes(term));

		// الوحدات من المنتجات نفسها (Kg، Nos، ...)، وأعدادها قبل فلتر الحالة
		const uoms = [...new Set(this.rows.map((r) => r.stock_uom).filter(Boolean))].sort();
		if (this.uom !== "all" && !uoms.includes(this.uom)) this.uom = "all";
		const by_uom = searched.filter((r) => this.uom === "all" || r.stock_uom === this.uom);

		const filters = this.filters();
		const active = filters.find((f) => f.key === this.filter) || filters[0];
		const shown = by_uom.filter(active.match).sort((a, b) => this.compare(a, b));

		const chip = (attr, value, label, n, on) =>
			`<button class="btn btn-xs ${on ? "btn-primary" : "btn-default"}" ${attr}="${esc(value)}">${label}<span class="so-count">${n}</span></button>`;
		const status_chips = filters
			.map((f) => chip("data-filter", f.key, __(f.label), by_uom.filter(f.match).length, f.key === active.key))
			.join("");
		const uom_chips = [chip("data-uom", "all", __("كل الوحدات"), searched.length, this.uom === "all")]
			.concat(uoms.map((u) => chip("data-uom", u, esc(__(u)), searched.filter((r) => r.stock_uom === u).length, this.uom === u)))
			.join("");

		this.body.html(`
			<div class="so-card">
				<div class="so-bar">
					<div class="so-filters">${status_chips}</div>
					<div class="so-hint">${__("{0} منتج — اضغط على عنوان أي عمود للترتيب", [shown.length])}</div>
				</div>
				${uoms.length > 1 ? `<div class="so-bar"><div class="so-filters"><span class="so-hint">${__("الوحدة:")}</span>${uom_chips}</div></div>` : ""}
				<div class="so-table-wrap">${this.table_html(shown)}</div>
			</div>`);
	}

	compare(a, b) {
		const { key, dir } = this.sort;
		const sign = dir === "asc" ? 1 : -1;
		const col = SO_COLUMNS.find((c) => c.key === key);
		const res = col && col.text
			? String(a[key] || "").localeCompare(String(b[key] || ""), "ar")
			: flt(a[key]) - flt(b[key]);
		return res * sign || String(a.item_name).localeCompare(String(b.item_name), "ar");
	}

	table_html(rows) {
		const esc = frappe.utils.escape_html;
		const qty = (v, uom) => `${frappe.format(v, { fieldtype: "Float" }, { inline: true })} ${esc(uom ? __(uom) : "")}`;
		const head = SO_COLUMNS.map((c) => {
			const arrow = this.sort.key === c.key ? `<span class="so-arrow">${this.sort.dir === "asc" ? "▲" : "▼"}</span>` : "";
			return `<th data-sort="${c.key}" class="${c.text ? "" : "so-num"}">${__(c.label)}${arrow}</th>`;
		}).join("");

		const body = rows.length
			? rows.map((r) => {
					const st = SO_STATES[r.state];
					return `<tr>
						<td><a href="/app/item/${encodeURIComponent(r.item_code)}">${esc(r.item_name)}</a>
							<div class="so-code">${esc(r.item_code)}</div></td>
						<td class="so-num">${qty(r.purchased_qty, r.stock_uom)}</td>
						<td class="so-num">${qty(r.sold_qty, r.stock_uom)}</td>
						<td class="so-num">${qty(r.adjusted_qty, r.stock_uom)}</td>
						<td class="so-num ${r.state === "negative" ? "so-red" : ""}"><b>${qty(r.remaining_qty, r.stock_uom)}</b></td>
						<td><span class="indicator-pill ${st.color}">${__(st.label)}</span></td>
					</tr>`;
			  }).join("")
			: `<tr><td colspan="6" class="so-empty">${__("مافيش منتجات هنا")}</td></tr>`;

		return `<table class="table table-bordered so-table">
			<thead><tr>${head}<th>${__("الحالة")}</th></tr></thead>
			<tbody>${body}</tbody>
		</table>`;
	}
};

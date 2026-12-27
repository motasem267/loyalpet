frappe.pages["supplier-ledger"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("حساب المورد"),
		single_column: true,
	});

	new loyalpet.SupplierLedger(page);
};

frappe.provide("loyalpet");

const SL_STATES = {
	paid: { label: "خالصة", color: "green" },
	partly: { label: "مدفوعة جزئياً", color: "orange" },
	unpaid: { label: "غير مدفوعة", color: "red" },
	overdue: { label: "متأخرة", color: "red" },
	return: { label: "مرتجع", color: "gray" },
};

const SL_FILTERS = [
	{ key: "all", label: "الكل", match: () => true },
	{ key: "open", label: "غير خالصة", match: (s) => ["unpaid", "partly", "overdue"].includes(s) },
	{ key: "overdue", label: "متأخرة", match: (s) => s === "overdue" },
	{ key: "paid", label: "خالصة", match: (s) => s === "paid" },
	{ key: "return", label: "مرتجعات", match: (s) => s === "return" },
];

const SL_STYLE = `
<style>
	.sl-wrap { direction: rtl; margin-top: 16px; }
	.sl-card { background: var(--card-bg); border: 1px solid var(--border-color); border-radius: 12px; padding: 18px 20px; }
	.sl-head { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 16px; }
	.sl-head h3 { margin: 0 0 4px; font-size: 20px; font-weight: 700; }
	.sl-head .sl-meta { color: var(--text-muted); font-size: 13px; }
	.sl-head .sl-actions { display: flex; gap: 8px; }
	.sl-kpis { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-bottom: 16px; }
	@media (max-width: 991px) { .sl-kpis { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
	.sl-kpi .sl-kpi-label { color: var(--text-muted); font-size: 13px; margin-bottom: 6px; }
	.sl-kpi .sl-kpi-value { font-size: 22px; font-weight: 700; line-height: 1.2; }
	.sl-kpi .sl-kpi-sub { color: var(--text-muted); font-size: 12px; margin-top: 6px; }
	.sl-kpi.sl-balance { border-width: 2px; }
	.sl-red { color: var(--red-600); } .sl-green { color: var(--green-600); } .sl-blue { color: var(--blue-600); }
	.sl-note { background: var(--bg-orange, #fff7ed); color: var(--orange-700, #9a3412); border-radius: 10px; padding: 10px 14px; margin-bottom: 16px; font-size: 13px; }
	.sl-section { margin-bottom: 16px; }
	.sl-section-head { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 12px; }
	.sl-section-head h4 { margin: 0; font-size: 16px; font-weight: 700; }
	.sl-filters { display: flex; gap: 6px; flex-wrap: wrap; }
	.sl-filters .btn { border-radius: 999px; }
	.sl-filters .sl-count { opacity: .7; margin-inline-start: 4px; }
	.sl-table-wrap { overflow-x: auto; }
	.sl-table { width: 100%; margin: 0; }
	.sl-table th { color: var(--text-muted); font-weight: 600; font-size: 12px; white-space: nowrap; background: var(--subtle-fg, transparent); }
	.sl-table td, .sl-table th { padding: 10px 8px !important; vertical-align: middle !important; border-color: var(--border-color) !important; }
	.sl-table td.sl-num, .sl-table th.sl-num { text-align: left; white-space: nowrap; font-variant-numeric: tabular-nums; }
	.sl-table tfoot td { font-weight: 700; border-top: 2px solid var(--border-color) !important; }
	.sl-empty { color: var(--text-muted); text-align: center; padding: 28px 0 !important; }
	.sl-placeholder { text-align: center; color: var(--text-muted); padding: 80px 0; }
	.sl-placeholder .sl-ph-title { font-size: 16px; font-weight: 600; color: var(--text-color); margin-bottom: 6px; }
</style>`;

loyalpet.SupplierLedger = class SupplierLedger {
	constructor(page) {
		this.page = page;
		this.filter = "all";
		this.make();
	}

	make() {
		this.supplier_field = this.page.add_field({
			fieldtype: "Link",
			fieldname: "supplier",
			label: __("المورد"),
			options: "Supplier",
			change: () => this.refresh(),
		});
		$(SL_STYLE).appendTo(this.page.main);
		this.body = $('<div class="sl-wrap"></div>').appendTo(this.page.main);
		this.render_placeholder();
	}

	render_placeholder() {
		this.body.html(`
			<div class="sl-card sl-placeholder">
				<div class="sl-ph-title">${__("اختار مورد")}</div>
				<div>${__("تطلعلك كل فواتيره والأقساط المدفوعة والرصيد المتبقي")}</div>
			</div>`);
	}

	refresh() {
		const supplier = this.supplier_field.get_value();
		if (!supplier) {
			this.render_placeholder();
			return;
		}
		frappe.call({
			method: "loyalpet.api.supplier_ledger.get_supplier_ledger",
			args: { supplier },
			freeze: true,
			callback: (r) => {
				if (r.message) {
					this.supplier = supplier;
					this.data = r.message;
					this.render();
				}
			},
		});
	}

	render() {
		const { supplier, totals } = this.data;
		const esc = frappe.utils.escape_html;
		const meta = [supplier.supplier_group, supplier.mobile_no].filter(Boolean).map(esc).join(" · ");
		const open_count = totals.counts.unpaid + totals.counts.partly + totals.counts.overdue;

		this.body.html(`
			<div class="sl-card sl-head">
				<div>
					<h3>${esc(supplier.supplier_name || this.supplier)}</h3>
					<div class="sl-meta">${meta || "&nbsp;"}</div>
				</div>
				<div class="sl-actions">
					<a class="btn btn-default btn-sm" href="/app/supplier/${encodeURIComponent(this.supplier)}">${__("ملف المورد")}</a>
					<button class="btn btn-primary btn-sm sl-pay" ${open_count ? "" : "disabled"}>${__("دفع قسط")}</button>
				</div>
			</div>
			${this.kpis_html()}
			${totals.unallocated_total > 0.005 ? `<div class="sl-note">${__(
				"فيه دفعات للمورد قيمتها {0} مش موزعة على أي فاتورة، ومحسوبة في الرصيد المتبقي.",
				[format_currency(totals.unallocated_total)]
			)}</div>` : ""}
			<div class="sl-card sl-section">
				<div class="sl-section-head">
					<h4>${__("الفواتير")}</h4>
					<div class="sl-filters">${this.filters_html()}</div>
				</div>
				<div class="sl-table-wrap sl-invoices"></div>
			</div>
			<div class="sl-card sl-section">
				<div class="sl-section-head"><h4>${__("الأقساط والدفعات")}</h4></div>
				<div class="sl-table-wrap">${this.payments_html()}</div>
			</div>
		`);

		this.render_invoices();
		this.body.find(".sl-pay").on("click", () => this.show_pay_dialog());
		this.body.off("click.slfilter").on("click.slfilter", ".sl-filters .btn", (e) => {
			this.filter = $(e.currentTarget).attr("data-filter");
			this.body.find(".sl-filters").html(this.filters_html());
			this.render_invoices();
		});
	}

	kpis_html() {
		const t = this.data.totals;
		const money = (v) => format_currency(v);
		let balance_class = "sl-green";
		let balance_sub = __("الحساب خالص");
		if (t.balance > 0.005) {
			balance_class = "sl-red";
			balance_sub = __("مستحق للمورد");
		} else if (t.balance < -0.005) {
			balance_class = "sl-blue";
			balance_sub = __("رصيد لصالحك عند المورد");
		}
		const card = (label, value, sub, extra = "", value_class = "") => `
			<div class="sl-card sl-kpi ${extra}">
				<div class="sl-kpi-label">${label}</div>
				<div class="sl-kpi-value ${value_class}">${value}</div>
				<div class="sl-kpi-sub">${sub}</div>
			</div>`;
		return `<div class="sl-kpis">
			${card(__("إجمالي الفواتير"), money(t.invoices_total), __("{0} فاتورة", [t.invoices_count]))}
			${card(__("إجمالي المدفوع"), money(t.paid_total), __("{0} دفعة", [t.payments_count]), "", "sl-green")}
			${card(__("المرتجعات"), money(t.returns_total), __("{0} مرتجع", [t.counts.return]))}
			${card(__("الرصيد المتبقي"), money(Math.abs(t.balance)), balance_sub, "sl-balance", balance_class)}
		</div>`;
	}

	filters_html() {
		const states = this.data.invoices.map((i) => i.state);
		return SL_FILTERS.map((f) => {
			const n = states.filter(f.match).length;
			const active = this.filter === f.key ? "btn-primary" : "btn-default";
			return `<button class="btn btn-xs ${active}" data-filter="${f.key}">${__(f.label)}<span class="sl-count">${n}</span></button>`;
		}).join("");
	}

	render_invoices() {
		const esc = frappe.utils.escape_html;
		const money = (v) => format_currency(v);
		const match = SL_FILTERS.find((f) => f.key === this.filter).match;
		const rows = this.data.invoices.filter((i) => match(i.state));
		const sum = (k) => rows.reduce((s, r) => s + flt(r[k]), 0);

		const body = rows.length
			? rows.map((inv) => {
					const st = SL_STATES[inv.state];
					const pay = flt(inv.outstanding_amount) > 0.005 && !inv.is_return
						? `<button class="btn btn-xs btn-default sl-pay-row" data-invoice="${esc(inv.name)}">${__("دفع")}</button>`
						: "";
					return `<tr>
						<td><a href="/app/purchase-invoice/${encodeURIComponent(inv.name)}">${esc(inv.name)}</a></td>
						<td>${esc(inv.bill_no || "")}</td>
						<td>${frappe.datetime.str_to_user(inv.posting_date)}</td>
						<td>${inv.due_date ? frappe.datetime.str_to_user(inv.due_date) : ""}</td>
						<td class="sl-num">${money(inv.grand_total)}</td>
						<td class="sl-num">${money(inv.paid_amount)}</td>
						<td class="sl-num"><b>${money(inv.outstanding_amount)}</b></td>
						<td><span class="indicator-pill ${st.color}">${__(st.label)}</span></td>
						<td>${pay}</td>
					</tr>`;
			  }).join("")
			: `<tr><td colspan="9" class="sl-empty">${__("مافيش فواتير هنا")}</td></tr>`;

		this.body.find(".sl-invoices").html(`
			<table class="table table-bordered sl-table">
				<thead><tr>
					<th>${__("رقم الفاتورة")}</th>
					<th>${__("رقم فاتورة المورد")}</th>
					<th>${__("التاريخ")}</th>
					<th>${__("الاستحقاق")}</th>
					<th class="sl-num">${__("الإجمالي")}</th>
					<th class="sl-num">${__("المدفوع")}</th>
					<th class="sl-num">${__("المتبقي")}</th>
					<th>${__("الحالة")}</th>
					<th></th>
				</tr></thead>
				<tbody>${body}</tbody>
				${rows.length ? `<tfoot><tr>
					<td colspan="4">${__("المجموع ({0})", [rows.length])}</td>
					<td class="sl-num">${money(sum("grand_total"))}</td>
					<td class="sl-num">${money(sum("paid_amount"))}</td>
					<td class="sl-num">${money(sum("outstanding_amount"))}</td>
					<td colspan="2"></td>
				</tr></tfoot>` : ""}
			</table>`);

		this.body.find(".sl-pay-row").on("click", (e) => this.show_pay_dialog($(e.currentTarget).attr("data-invoice")));
	}

	payments_html() {
		const esc = frappe.utils.escape_html;
		const money = (v) => format_currency(v);
		const payments = this.data.payments;
		if (!payments.length) {
			return `<table class="table table-bordered sl-table"><tbody><tr><td class="sl-empty">${__("مافيش أقساط مدفوعة لسه")}</td></tr></tbody></table>`;
		}
		const amount = (p) => (p.payment_type === "Pay" ? flt(p.paid_amount) : -flt(p.received_amount));
		const rows = payments.map((p) => `<tr>
			<td><a href="/app/payment-entry/${encodeURIComponent(p.name)}">${esc(p.name)}</a></td>
			<td>${frappe.datetime.str_to_user(p.posting_date)}</td>
			<td>${p.payment_type === "Pay" ? __("دفع للمورد") : __("استرجاع من المورد")}</td>
			<td>${esc(p.mode_of_payment || "")}</td>
			<td>${esc(p.reference_no || "")}</td>
			<td>${esc(p.against_invoices || "")}</td>
			<td class="sl-num">${flt(p.unallocated_amount) > 0.005 ? money(p.unallocated_amount) : ""}</td>
			<td class="sl-num"><b>${money(amount(p))}</b></td>
		</tr>`).join("");
		const total = payments.reduce((s, p) => s + amount(p), 0);
		return `<table class="table table-bordered sl-table">
			<thead><tr>
				<th>${__("رقم السند")}</th>
				<th>${__("التاريخ")}</th>
				<th>${__("النوع")}</th>
				<th>${__("طريقة الدفع")}</th>
				<th>${__("رقم المرجع")}</th>
				<th>${__("مقابل الفواتير")}</th>
				<th class="sl-num">${__("غير موزع")}</th>
				<th class="sl-num">${__("المبلغ")}</th>
			</tr></thead>
			<tbody>${rows}</tbody>
			<tfoot><tr>
				<td colspan="7">${__("المجموع ({0})", [payments.length])}</td>
				<td class="sl-num">${money(total)}</td>
			</tr></tfoot>
		</table>`;
	}

	show_pay_dialog(preselected_invoice) {
		const supplier = this.supplier;
		const invoices = this.data.invoices.filter((i) => !i.is_return && flt(i.outstanding_amount) > 0.005);
		if (!invoices.length) {
			frappe.msgprint(__("مافيش فواتير غير خالصة لهذا المورد"));
			return;
		}

		const dialog = new frappe.ui.Dialog({
			title: __("دفع قسط"),
			fields: [
				{
					fieldtype: "Link",
					fieldname: "invoice",
					label: __("الفاتورة"),
					options: "Purchase Invoice",
					reqd: 1,
					default: preselected_invoice || invoices[invoices.length - 1].name,
					get_query: () => ({
						filters: { supplier: supplier, docstatus: 1, outstanding_amount: [">", 0] },
					}),
					onchange: () => this.update_outstanding_hint(dialog, invoices),
				},
				{ fieldtype: "Currency", fieldname: "amount", label: __("المبلغ"), reqd: 1 },
				{ fieldtype: "Column Break" },
				{ fieldtype: "Link", fieldname: "mode_of_payment", label: __("طريقة الدفع"), options: "Mode of Payment" },
				{ fieldtype: "Date", fieldname: "posting_date", label: __("التاريخ"), default: frappe.datetime.get_today() },
				{ fieldtype: "Data", fieldname: "reference_no", label: __("رقم المرجع (اختياري)") },
			],
			primary_action_label: __("دفع"),
			primary_action: (values) => {
				const inv = invoices.find((i) => i.name === values.invoice);
				if (inv && flt(values.amount) > flt(inv.outstanding_amount) + 0.005) {
					frappe.msgprint({ message: __("المبلغ أكبر من الدين المتبقي على الفاتورة"), indicator: "red" });
					return;
				}
				frappe.call({
					method: "loyalpet.api.supplier_ledger.pay_installment",
					args: { supplier, ...values },
					freeze: true,
					freeze_message: __("جاري الدفع..."),
					callback: (r) => {
						if (r.message) {
							dialog.hide();
							frappe.show_alert({ message: __("تم الدفع بنجاح"), indicator: "green" });
							this.refresh();
						}
					},
				});
			},
		});

		dialog.show();
		this.update_outstanding_hint(dialog, invoices);
	}

	update_outstanding_hint(dialog, invoices) {
		const inv = invoices.find((i) => i.name === dialog.get_value("invoice"));
		if (inv) {
			dialog.set_df_property(
				"amount",
				"description",
				__("المتبقي على الفاتورة: {0}", [format_currency(inv.outstanding_amount)])
			);
			dialog.set_value("amount", inv.outstanding_amount);
		}
	}
};

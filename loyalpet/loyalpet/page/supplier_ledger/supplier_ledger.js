frappe.pages["supplier-ledger"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("حساب المورد"),
		single_column: true,
	});

	new loyalpet.SupplierLedger(page);
};

frappe.provide("loyalpet");

loyalpet.SupplierLedger = class SupplierLedger {
	constructor(page) {
		this.page = page;
		this.page.main.css("direction", "rtl");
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

		this.pay_btn = this.page.add_button(
			__("دفع قسط"),
			() => this.show_pay_dialog(),
			{ icon: "credit-card" }
		);
		this.pay_btn.toggle(false);

		this.body = $('<div class="supplier-ledger-body" style="margin-top: 20px;"></div>').appendTo(
			this.page.main
		);
		this.render_empty();
	}

	render_empty() {
		this.pay_btn.toggle(false);
		this.body.html(
			`<div class="text-muted text-center" style="padding: 60px 0;">${__("اختار مورد الأول")}</div>`
		);
	}

	refresh() {
		const supplier = this.supplier_field.get_value();
		if (!supplier) {
			this.render_empty();
			return;
		}
		frappe.call({
			method: "loyalpet.api.supplier_ledger.get_supplier_ledger",
			args: { supplier },
			freeze: true,
			callback: (r) => {
				if (r.message) this.render(supplier, r.message);
			},
		});
	}

	render(supplier, data) {
		this.last_data = data;
		this.last_supplier = supplier;
		this.pay_btn.toggle(true);

		const { invoices, payments, totals } = data;
		const money = (v) => format_currency(v);

		const summary_html = `
			<div class="row" style="margin-bottom: 20px;">
				${this.summary_card(__("إجمالي الفواتير"), money(totals.total_invoices), "blue")}
				${this.summary_card(__("إجمالي الأقساط المدفوعة"), money(totals.total_paid), "green")}
				${this.summary_card(__("المتبقي"), money(totals.total_remaining), "red")}
			</div>
		`;

		const invoices_rows = invoices.length
			? invoices
					.map(
						(inv) => `
				<tr>
					<td><a href="/app/purchase-invoice/${inv.name}">${inv.name}</a></td>
					<td>${frappe.datetime.str_to_user(inv.posting_date)}</td>
					<td>${money(inv.grand_total)}</td>
					<td>${money(inv.paid_amount)}</td>
					<td><b>${money(inv.outstanding_amount)}</b></td>
					<td>
						<button class="btn btn-xs btn-default pay-row-btn" data-invoice="${inv.name}">
							${__("دفع")}
						</button>
					</td>
				</tr>
			`
					)
					.join("")
			: `<tr><td colspan="6" class="text-muted text-center">${__("مافيش فواتير غير مدفوعة")}</td></tr>`;

		const payments_rows = payments.length
			? payments
					.map(
						(p) => `
				<tr>
					<td>${frappe.datetime.str_to_user(p.posting_date)}</td>
					<td>${money(p.paid_amount)}</td>
					<td>${p.mode_of_payment || ""}</td>
					<td>${p.reference_no || ""}</td>
					<td>${p.against_invoices || ""}</td>
				</tr>
			`
					)
					.join("")
			: `<tr><td colspan="5" class="text-muted text-center">${__("مافيش أقساط مدفوعة لسه")}</td></tr>`;

		this.body.html(`
			${summary_html}
			<h5>${__("الفواتير غير المدفوعة")}</h5>
			<table class="table table-bordered">
				<thead>
					<tr>
						<th>${__("رقم الفاتورة")}</th>
						<th>${__("التاريخ")}</th>
						<th>${__("الإجمالي")}</th>
						<th>${__("المدفوع")}</th>
						<th>${__("المتبقي")}</th>
						<th></th>
					</tr>
				</thead>
				<tbody>${invoices_rows}</tbody>
			</table>

			<h5 style="margin-top: 25px;">${__("الأقساط المدفوعة")}</h5>
			<table class="table table-bordered">
				<thead>
					<tr>
						<th>${__("التاريخ")}</th>
						<th>${__("المبلغ")}</th>
						<th>${__("طريقة الدفع")}</th>
						<th>${__("رقم المرجع")}</th>
						<th>${__("مقابل فاتورة")}</th>
					</tr>
				</thead>
				<tbody>${payments_rows}</tbody>
			</table>
		`);

		this.body.find(".pay-row-btn").on("click", (e) => {
			const invoice = $(e.currentTarget).attr("data-invoice");
			this.show_pay_dialog(invoice);
		});
	}

	summary_card(label, value, color) {
		return `
			<div class="col-sm-4">
				<div class="widget-box" style="border: 1px solid var(--border-color); border-radius: 8px; padding: 15px; text-align: center;">
					<div class="text-muted small">${label}</div>
					<div style="font-size: 20px; font-weight: 600; color: var(--${color}-600, inherit);">${value}</div>
				</div>
			</div>
		`;
	}

	show_pay_dialog(preselected_invoice) {
		const supplier = this.last_supplier;
		const invoices = (this.last_data && this.last_data.invoices) || [];
		if (!invoices.length) {
			frappe.msgprint(__("مافيش فواتير غير مدفوعة لهذا المورد"));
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
					default: preselected_invoice || invoices[0].name,
					get_query: () => ({
						filters: {
							supplier: supplier,
							docstatus: 1,
							outstanding_amount: [">", 0],
						},
					}),
					onchange: () => this.update_outstanding_hint(dialog, invoices),
				},
				{
					fieldtype: "Currency",
					fieldname: "amount",
					label: __("المبلغ"),
					reqd: 1,
				},
				{ fieldtype: "Column Break" },
				{
					fieldtype: "Link",
					fieldname: "mode_of_payment",
					label: __("طريقة الدفع"),
					options: "Mode of Payment",
				},
				{
					fieldtype: "Date",
					fieldname: "posting_date",
					label: __("التاريخ"),
					default: frappe.datetime.get_today(),
				},
				{
					fieldtype: "Data",
					fieldname: "reference_no",
					label: __("رقم المرجع (اختياري)"),
				},
			],
			primary_action_label: __("دفع"),
			primary_action: (values) => {
				const inv = invoices.find((i) => i.name === values.invoice);
				if (inv && flt(values.amount) > flt(inv.outstanding_amount) + 0.005) {
					frappe.msgprint({
						message: __("المبلغ أكبر من الدين المتبقي على الفاتورة"),
						indicator: "red",
					});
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

import frappe
from frappe import _
from frappe.utils import flt

ALLOWED_ROLES = ("System Manager", "Accounts Manager", "Accounts User", "Sales Manager")


def _check_permission():
	if not set(ALLOWED_ROLES) & set(frappe.get_roles()):
		frappe.throw(_("مالكش صلاحية تشوف تقرير المبيعات"), frappe.PermissionError)


@frappe.whitelist()
def get_sales_overview(from_date, to_date):
	_check_permission()
	if not from_date or not to_date:
		frappe.throw(_("حدد تاريخ من وتاريخ الى"))

	invoices = frappe.db.sql(
		"""
		select
			si.name,
			si.customer,
			si.posting_date,
			si.grand_total,
			coalesce(cost.amount, 0) as cost_amount
		from `tabSales Invoice` si
		left join (
			select voucher_no, sum(-stock_value_difference) as amount
			from `tabStock Ledger Entry`
			where voucher_type = 'Sales Invoice' and is_cancelled = 0
			group by voucher_no
		) cost on cost.voucher_no = si.name
		where si.docstatus = 1 and si.posting_date between %(from_date)s and %(to_date)s
		order by si.posting_date asc, si.creation asc
		""",
		{"from_date": from_date, "to_date": to_date},
		as_dict=True,
	)

	for inv in invoices:
		inv["profit"] = flt(inv["grand_total"]) - flt(inv["cost_amount"])
		inv["profit_percent"] = (inv["profit"] / inv["grand_total"] * 100) if inv["grand_total"] else 0

	total_sales = sum(flt(i["grand_total"]) for i in invoices)
	total_cost = sum(flt(i["cost_amount"]) for i in invoices)
	total_profit = total_sales - total_cost
	total_profit_percent = (total_profit / total_sales * 100) if total_sales else 0

	return {
		"invoices": invoices,
		"totals": {
			"total_sales": total_sales,
			"total_cost": total_cost,
			"total_profit": total_profit,
			"total_profit_percent": total_profit_percent,
		},
	}

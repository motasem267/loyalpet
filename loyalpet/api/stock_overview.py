import frappe
from frappe import _

ALLOWED_ROLES = ("System Manager", "Stock Manager", "Stock User", "Purchase Manager", "Sales Manager")


def _check_permission():
	if not set(ALLOWED_ROLES) & set(frappe.get_roles()):
		frappe.throw(_("مالكش صلاحية تشوف المخزون"), frappe.PermissionError)


@frappe.whitelist()
def get_stock_overview():
	_check_permission()

	rows = frappe.db.sql(
		"""
		select
			item.item_code,
			item.item_name,
			item.stock_uom,
			coalesce(purchased.qty, 0) as purchased_qty,
			coalesce(sold.qty, 0) as sold_qty,
			coalesce(remaining.qty, 0) as remaining_qty
		from `tabItem` item
		left join (
			select item_code, sum(actual_qty) as qty
			from `tabStock Ledger Entry`
			where is_cancelled = 0
				and voucher_type in ('Purchase Invoice', 'Purchase Receipt')
				and actual_qty > 0
			group by item_code
		) purchased on purchased.item_code = item.item_code
		left join (
			select item_code, sum(abs(actual_qty)) as qty
			from `tabStock Ledger Entry`
			where is_cancelled = 0
				and voucher_type in ('Sales Invoice', 'Delivery Note')
				and actual_qty < 0
			group by item_code
		) sold on sold.item_code = item.item_code
		left join (
			select item_code, sum(actual_qty) as qty
			from `tabBin`
			group by item_code
		) remaining on remaining.item_code = item.item_code
		where item.disabled = 0 and item.is_stock_item = 1
		order by item.item_name
		""",
		as_dict=True,
	)
	return rows

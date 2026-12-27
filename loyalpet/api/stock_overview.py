import frappe
from frappe import _
from frappe.utils import flt

ALLOWED_ROLES = ("System Manager", "Stock Manager", "Stock User", "Purchase Manager", "Sales Manager")


def _check_permission():
	if not set(ALLOWED_ROLES) & set(frappe.get_roles()):
		frappe.throw(_("مالكش صلاحية تشوف المخزون"), frappe.PermissionError)


@frappe.whitelist()
def get_stock_overview():
	_check_permission()

	# الشراء والبيع صافيين (المرتجعات بالسالب). القالب (has_variants) ما بيشيلش
	# مخزون أصلاً — الكمية على الأنواع، فبيتشال من الجدول.
	rows = frappe.db.sql(
		"""
		select
			item.item_code,
			item.item_name,
			item.stock_uom,
			coalesce(mv.purchased, 0) as purchased_qty,
			coalesce(mv.sold, 0) as sold_qty,
			coalesce(remaining.qty, 0) as remaining_qty,
			coalesce(reorder.level, 0) as reorder_level
		from `tabItem` item
		left join (
			select
				item_code,
				sum(case when voucher_type in ('Purchase Invoice', 'Purchase Receipt')
					then actual_qty else 0 end) as purchased,
				-sum(case when voucher_type in ('Sales Invoice', 'Delivery Note', 'POS Invoice')
					then actual_qty else 0 end) as sold
			from `tabStock Ledger Entry`
			where is_cancelled = 0
			group by item_code
		) mv on mv.item_code = item.item_code
		left join (
			select item_code, sum(actual_qty) as qty
			from `tabBin`
			group by item_code
		) remaining on remaining.item_code = item.item_code
		left join (
			select parent, max(warehouse_reorder_level) as level
			from `tabItem Reorder`
			group by parent
		) reorder on reorder.parent = item.item_code
		where item.disabled = 0 and item.is_stock_item = 1 and item.has_variants = 0
		order by item.item_name
		""",
		as_dict=True,
	)
	# الجرد (Stock Reconciliation) بيسجّل الرصيد الجديد مش الفرق، فالتعديلات بتتحسب
	# كالفرق بين الرصيد الفعلي وصافي الشراء والبيع: رصيد افتتاحي، جرد، حركات مخزن.
	for row in rows:
		row["adjusted_qty"] = flt(row.remaining_qty - row.purchased_qty + row.sold_qty, 6)
	return rows

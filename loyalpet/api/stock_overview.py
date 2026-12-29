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

	# الشراء والبيع من الفواتير نفسها (المرتجعات بالسالب، والأوزان بمكوّناتها) مش من
	# Stock Ledger: السايب اللي كان Maintain Stock مطفي عليه اتشرى واتباع من غير
	# قيود مخزن. القالب (has_variants) ما بيشيلش مخزون — الكمية على الأنواع، فبيتشال.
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
			select item_code, sum(purchased) as purchased, sum(sold) as sold from (
				select pii.item_code, pii.stock_qty as purchased, 0 as sold
				from `tabPurchase Invoice Item` pii join `tabPurchase Invoice` pi on pi.name = pii.parent
				where pi.docstatus = 1 and ifnull(pii.purchase_receipt, '') = ''
				union all
				select pri.item_code, pri.stock_qty, 0
				from `tabPurchase Receipt Item` pri join `tabPurchase Receipt` pr on pr.name = pri.parent
				where pr.docstatus = 1
				union all
				select sii.item_code, 0, sii.stock_qty
				from `tabSales Invoice Item` sii join `tabSales Invoice` si on si.name = sii.parent
				where si.docstatus = 1 and ifnull(sii.delivery_note, '') = ''
				union all
				select pk.item_code, 0, pk.qty
				from `tabPacked Item` pk join `tabSales Invoice` si on si.name = pk.parent
				where pk.parenttype = 'Sales Invoice' and si.docstatus = 1 and si.update_stock = 1
				union all
				select dni.item_code, 0, dni.stock_qty
				from `tabDelivery Note Item` dni join `tabDelivery Note` dn on dn.name = dni.parent
				where dn.docstatus = 1
				union all
				select pk.item_code, 0, pk.qty
				from `tabPacked Item` pk join `tabDelivery Note` dn on dn.name = pk.parent
				where pk.parenttype = 'Delivery Note' and dn.docstatus = 1
			) moves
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

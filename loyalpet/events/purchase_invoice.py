import frappe
from frappe import _


def before_submit(doc, method):
	"""قواعد الشراء: بضاعة الكيلو والشوال تنشرى على السايب (-STK) مش على الوزن،
	وأي صنف مخزني لازم يدخل المخزن (Update Stock) — وإلا رصيده يفضل صفر أو سالب
	والتطبيق يخفيه. في before_submit مش validate عشان مسودة التعديل
	(loyalpet.api.invoice_edit) تتحفظ الأول وتتصلّح."""
	bundles = [
		r.item_code for r in doc.items
		if frappe.db.exists("Product Bundle", {"new_item_code": r.item_code})
	]
	if bundles:
		frappe.throw(
			_("الأصناف دي أوزان/باقات وما تنشراش — اشتري السايب (-STK) بدالها: {0}").format(", ".join(bundles)),
			title=_("الشراء على السايب"),
		)

	if doc.update_stock:
		return
	missing = [
		r.item_code for r in doc.items
		if not r.purchase_receipt and frappe.get_cached_value("Item", r.item_code, "is_stock_item")
	]
	if missing:
		frappe.throw(
			_("فعّل \"تحديث المخزن\" (Update Stock): الأصناف دي مخزنية وكمياتها لازم تدخل المخزن: {0}").format(
				", ".join(missing)
			),
			title=_("تحديث المخزن"),
		)
